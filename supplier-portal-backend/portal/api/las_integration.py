"""The API Loans-Against-Securities (LAS) uses to review the applications customers submit on this portal.

A submitted application waits for the LAS maker, who checks it and submits it for approval (or returns it to the customer, or
rejects it); the LAS checker then approves it (or returns it to the customer or to the maker, or rejects it). Each action moves
vendor.status, so the customer's portal shows where the application stands:

    Pending   --maker submit-->   01   --checker approve-->   approved   (then LAS Central's agreement: agreement_sent ->
                                                                         agreement_signed, see las_events.py / agreements.py)
    Pending / 01   --return-->   returned  (with the reasons; the customer corrects and resubmits, back to Pending)
    01   --checker return to maker-->   Pending
    Pending / 01   --reject-->   Rejected

Called server to server: every request carries the shared key from LAS_INTEGRATION_KEY in the X-LAS-Key header.

    GET  /las/applications?queue=maker|checker|all      submitted portal applications (summaries, no documents' bytes)
    GET  /las/applications/<id>                          one application: every detail, demat included, its documents and its
                                                         history (each round's submission, the returns with their reasons, the
                                                         audit trail: application_history.las_history). Each document carries its
                                                         file: {id, type, doc_type, original_name, size, content_base64}
                                                         (documents.documents_for_las). There is no blob storage and no separate
                                                         route for a file: the application is the one place LAS reads them.
    GET  /las/return-reasons                             the reasons a field can be returned for
    POST /las/applications/<id>/actions                  {"role", "action", "by", "remark", "items", "to"}

Every action writes an audit_log row in the same transaction as the status change (application_history.py), with the role as the
actor and the LAS user in after_value. A resubmitted application is the same vendor_id, back in the maker's queue with its round
raised; a checker's return to the maker keeps the round.
"""
import hmac
import logging
import os
from datetime import date, datetime
from decimal import Decimal

from flask import Blueprint, jsonify, request
from mysql.connector import Error as MySQLError

from portal.services import application_history
from portal.core import auth
from portal.services import demat, vendors
from portal.services.vendors import REQUIRED_FIELDS
from portal.core.db import error_response, get_connection

bp = Blueprint("las_integration", __name__, url_prefix="/las")
log = logging.getLogger(__name__)
deps = {}

SOURCE = "self_service"
QUEUES = {"maker": ("pending",), "checker": ("01",)}
NEXT_STATUS = {  # (role, action) -> new vendor.status
    ("maker", "submit"): "01",
    ("checker", "approve"): "approved",  # waits for LAS Central's agreement (las_events.py), not active yet
    ("maker", "reject"): "Rejected",
    ("checker", "reject"): "Rejected",
}
# (role, action, to) -> the audit_log action recorded for it (application_history.py).
AUDIT_ACTIONS = {
    ("maker", "submit"): "approval_recorded",
    ("checker", "approve"): "approval_recorded",
    ("maker", "reject"): "rejected",
    ("checker", "reject"): "rejected",
    ("maker", "return"): "returned_for_correction",
    ("checker", "return"): "returned_for_correction",
}
DEMAT_LABELS = {"demat_id": "Demat ID", "dp_id": "DP ID", "bo_id": "BO ID", "depository": "Depository"}


def configure(**kwargs):
    """profile_fields() -> the vendor columns to return; documents(vendor_id) -> the documents LAS reads (with content_base64);
    release_documents(vendor_id) -> deletes the application's held files after the checker's approval; editable_fields() -> the form's fields the maker may
    edit; normalise_values(data) -> (values, demat_values), cleaned as the customer's own save cleans them; demat_columns() ->
    whether the vendor table has the demat columns; save_demat_fallback(cursor, vendor_id, values) -> keeps demat values in
    audit_log while it does not (onboarding.py)."""
    deps.update(kwargs)


def _norm(value):
    return "" if value is None else str(value).strip()


@bp.before_request
def _require_key():
    expected = os.getenv("LAS_INTEGRATION_KEY", "")
    if not expected:
        return jsonify({"error": "The LAS integration is not set up: LAS_INTEGRATION_KEY is missing."}), 503
    if not hmac.compare_digest(request.headers.get("X-LAS-Key", ""), expected):
        return jsonify({"error": "Invalid or missing X-LAS-Key."}), 401
    return None


def _plain(value):
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, Decimal):
        return str(value)
    return value


def _query(sql, params=(), one=False):
    conn = get_connection()
    try:
        cursor = conn.cursor(dictionary=True)
        cursor.execute(sql, params)
        rows = cursor.fetchall()
        return rows[0] if one and rows else (None if one else rows)
    finally:
        conn.close()


def _queue_of(status):
    return {auth.STAGE_MAKER_REVIEW: "maker", auth.STAGE_CHECKER_REVIEW: "checker"}.get(auth.stage_for(status))


def _summary(row):
    return {
        "id": row["vendor_id"],
        "legal_name": row["vendor_legal_name"],
        "email": row["email"],
        "pan": row["pan"],
        "gstin": row["gstin"],
        "status": row["status"],
        "stage": auth.stage_for(row["status"], row["submission_round"]),
        "queue": _queue_of(row["status"]),
        "submission_round": row["submission_round"],
        "submitted_at": _plain(row["submitted_at"]),
    }


def _application(vendor_id):
    return _query(
        f"SELECT {', '.join(deps['profile_fields']())} FROM vendor WHERE vendor_id = %s AND source = %s AND is_draft = 0",
        (vendor_id, SOURCE), one=True,
    )


@bp.get("/applications")
def list_applications():
    queue = (request.args.get("queue") or "maker").lower()
    if queue not in (*QUEUES, "all"):
        return jsonify({"error": "queue must be maker, checker or all"}), 400
    rows = _query(
        "SELECT vendor_id, vendor_legal_name, email, pan, gstin, status, submission_round, submitted_at FROM vendor "
        "WHERE source = %s AND is_draft = 0 AND LOWER(status) <> 'registered' ORDER BY submitted_at DESC, vendor_id DESC",
        (SOURCE,),
    )
    if queue != "all":
        rows = [row for row in rows if _queue_of(row["status"]) == queue]
    return jsonify([_summary(row) for row in rows]), 200


@bp.get("/applications/<int:vendor_id>")
def get_application(vendor_id):
    row = _application(vendor_id)
    if row is None:
        return jsonify({"error": "Application not found."}), 404
    try:
        documents = deps["documents"](vendor_id)
    except Exception:  # noqa: BLE001
        # LAS copies these files into SAP when its checker approves: an application served without them (or with some missing) would be
        # approved with no documents in SAP, and the bytes are deleted after approval. So it is not served at all until they can be read.
        log.exception("Could not read the documents of application %s for LAS", vendor_id)
        return jsonify({"error": "The application's documents can't be read right now. Please try again."}), 503
    details = {key: _plain(value) for key, value in row.items() if key not in ("password", "correction_fields")}
    # Details kept outside the vendor row (app.demat_fallback: the demat values while the table has no demat columns).
    for key, value in (deps.get("extra_details", lambda _id: {})(vendor_id) or {}).items():
        details.setdefault(key, value)
    try:
        history = application_history.las_history(vendor_id, row["submission_round"])
    except MySQLError as err:  # the application itself still shows; the history says why it is missing
        history = {"error": str(err)}
    return jsonify({**_summary(row), "details": details, "documents": documents, "history": history}), 200


@bp.get("/return-reasons")
def return_reasons():
    rows = _query(
        "SELECT reason_code, section, field_key, field_label, reason_label FROM rejection_reason "
        "WHERE is_active = 1 ORDER BY sort_order, reason_id"
    )
    return jsonify(rows), 200


def _return_items(items):
    """The flagged items of a return as rows for vendor_rejection_item, or an error message.

    An item is {"reason_code": "<code from /las/return-reasons>", "remark"?} or, for a field the reason list does not cover
    (the demat fields), {"field_key": "<column>", "remark": "<what to correct>"}.
    """
    if not isinstance(items, list):
        return None, "items must be a list"
    reasons = {row["reason_code"]: row for row in _query("SELECT reason_code, field_key, field_label, reason_label FROM rejection_reason WHERE is_active = 1")}
    labels = {row["field_key"]: row["field_label"] for row in reasons.values() if row["field_key"]}
    labels.update(DEMAT_LABELS)
    rows = []
    for item in items:
        if not isinstance(item, dict):
            return None, "each item must be an object"
        remark = str(item.get("remark") or "").strip() or None
        if item.get("reason_code"):
            reason = reasons.get(item["reason_code"])
            if reason is None:
                return None, f"Unknown reason_code {item['reason_code']!r}"
            rows.append((reason["reason_code"], reason["field_key"], reason["field_label"], reason["reason_label"], remark))
        elif item.get("field_key") in labels:
            if not remark:
                return None, f"A remark is needed for {item['field_key']} (no reason_code given)"
            rows.append(("OTHER", item["field_key"], labels[item["field_key"]], "Needs correction", remark))
        else:
            return None, f"Unknown field_key {item.get('field_key')!r}"
    return rows, None


@bp.post("/applications/<int:vendor_id>/actions")
def act(vendor_id):
    """{"role": "maker" | "checker", "action": "submit" | "approve" | "return" | "reject", "by": "<LAS user>",
    "remark": "...", "items": [...] (return only), "to": "customer" | "maker" (checker return; default customer)}"""
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify({"error": "Request body must be JSON"}), 400
    role, action = str(data.get("role") or "").lower(), str(data.get("action") or "").lower()
    by = str(data.get("by") or "").strip() or f"LAS {role}"
    remark = str(data.get("remark") or "").strip() or None
    to = str(data.get("to") or "customer").lower()
    allowed = {("maker", "submit"), ("maker", "return"), ("maker", "reject"), ("checker", "approve"), ("checker", "return"), ("checker", "reject")}
    if (role, action) not in allowed:
        return jsonify({"error": "Allowed: maker submit / return / reject, checker approve / return / reject"}), 400
    if action == "reject" and not remark:
        return jsonify({"error": "A remark is required to reject."}), 400

    row = _application(vendor_id)
    if row is None:
        return jsonify({"error": "Application not found."}), 404
    if _queue_of(row["status"]) != role:
        return jsonify({"error": f"The application is not with the {role} (status {row['status']}).", "status": row["status"]}), 409
    if (role, action) in (("maker", "submit"), ("checker", "approve")):
        missing = _missing_maker_details(_saved_details(vendor_id, row))
        if missing:
            step = "submitting it for approval" if role == "maker" else "approving it"
            return jsonify({
                "error": f"Complete the Demat and Bank details before {step}: " + ", ".join(MAKER_REQUIRED_LABELS[f] for f in missing),
                "fields": missing,
            }), 400

    items = []
    if action == "return":
        if role == "checker" and to == "maker":
            new_status = "Pending"
        elif to == "customer":
            items, error = _return_items(data.get("items") or [])
            if error:
                return jsonify({"error": error}), 400
            if not items and not remark:
                return jsonify({"error": "Give a remark or at least one item to return the application."}), 400
            new_status = "returned"
        else:
            return jsonify({"error": "to must be customer (or maker, for the checker)"}), 400
    else:
        new_status = NEXT_STATUS[(role, action)]

    conn = get_connection()
    try:
        cursor = conn.cursor()
        # Only from the status it was read in, so two people acting at once cannot both move it.
        returned_at = ", returned_at = NOW()" if new_status == "returned" else ""
        cursor.execute(f"UPDATE vendor SET status = %s{returned_at} WHERE vendor_id = %s AND status = %s", (new_status, vendor_id, row["status"]))
        if cursor.rowcount != 1:
            conn.rollback()
            return jsonify({"error": "The application changed meanwhile; reload it."}), 409
        rejection_id = None
        if new_status == "returned":
            cursor.execute(
                "INSERT INTO vendor_rejection (vendor_id, round_no, rejected_by_role, rejected_by, overall_remark, rejected_at) "
                "VALUES (%s, %s, %s, %s, %s, NOW())",
                (vendor_id, row["submission_round"] or 1, role, by, remark),
            )
            rejection_id = cursor.lastrowid
            for reason_code, field_key, field_label, reason_label, item_remark in items:
                cursor.execute(
                    "INSERT INTO vendor_rejection_item (rejection_id, reason_code, field_key, field_label, reason_label, remark) "
                    "VALUES (%s, %s, %s, %s, %s, %s)",
                    (rejection_id, reason_code, field_key, field_label, reason_label, item_remark),
                )
        audit_action = "returned_to_maker" if new_status == "Pending" else AUDIT_ACTIONS[(role, action)]
        application_history.audit(cursor, vendor_id, audit_action, role, {"status": row["status"]}, {
            "status": new_status, "round": row["submission_round"] or 1, "by": by, "remark": remark,
            **({"to": to} if action == "return" else {}),
            **({"rejection_id": rejection_id, "items": len(items)} if rejection_id else {}),
        })
        conn.commit()
    except MySQLError as err:
        conn.rollback()
        return error_response(err)
    finally:
        conn.close()
    if (role, action) == ("checker", "approve"):
        # LAS read the files with the application before this approval and has copied them into SAP: the portal need not keep them.
        # A failure here never undoes the approval; the files stay until a later release (logged).
        try:
            if deps.get("release_documents"):
                log.info("APPLICATION_DOCUMENTS_RELEASED application=%s files=%s", vendor_id, deps["release_documents"](vendor_id))
        except Exception:  # noqa: BLE001
            log.exception("Could not delete the documents of approved application %s", vendor_id)
    return jsonify(_summary({**row, "status": new_status})), 200


# The maker's edit of an application still with the maker (LAS, 2026-11-18). The maker only fills in what is empty: a field the
# customer entered, and a verified one, can never be changed here. Those are EDIT_LOCKED, and any field with a value is refused.
# The email is the login name and is never edited here. Only the empty fields the maker fills are validated, and written to the same
# vendor row, with audit_log before and after, so the checker sees exactly what the maker saved. The application stays with the maker.
EDIT_EXCLUDED = ("email",)
# Verified (GSTIN / PAN / Aadhaar / MSME, the registration numbers) or the customer's identity (name, type, year established).
EDIT_LOCKED = (
    "vendor_legal_name", "vendor_type", "year_established", "pan", "gstin", "msme_status", "cin", "udyam_number",
    "registration_number", "aadhaar_no",
)
# The Demat and Bank details the LAS maker must complete before the application goes to the checker, and the checker
# approves it (2026-11-18). A submit or an approval is refused while any is empty. LAS's portal-application-rules.mjs holds the same list.
MAKER_REQUIRED = (
    "demat_id", "dp_id", "bo_id", "depository",
    "account_holder_name", "bank_name", "branch_name", "bank_account_no", "ifsc_code",
)
MAKER_REQUIRED_LABELS = {
    "demat_id": "Demat ID", "dp_id": "DP ID", "bo_id": "BO ID", "depository": "Depository",
    "account_holder_name": "Account Holder", "bank_name": "Bank", "branch_name": "Branch",
    "bank_account_no": "Account No", "ifsc_code": "IFSC",
}


def _saved_details(vendor_id, row):
    """The application's details as saved: the vendor row, with the demat values kept outside it where the table lacks them."""
    return {**(deps.get("extra_details", lambda _id: {})(vendor_id) or {}), **{k: _plain(v) for k, v in row.items()}}


def _missing_maker_details(details):
    return [field for field in MAKER_REQUIRED if not _norm(details.get(field))]


@bp.post("/applications/<int:vendor_id>/edit")
def edit(vendor_id):
    """{"by": "<LAS user>", "values": {"<field>": "<value>", ...}}: fills in the empty fields the maker sends; anything else is refused."""
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify({"error": "Request body must be JSON"}), 400
    by = str(data.get("by") or "").strip()
    if not by:
        return jsonify({"error": "by (the LAS user) is required."}), 400
    sent = data.get("values")
    if not isinstance(sent, dict) or not sent:
        return jsonify({"error": "values: the form fields to save."}), 400
    editable = [field for field in deps["editable_fields"]() if field not in EDIT_EXCLUDED]
    refused = [field for field in sent if field not in editable]
    if refused:
        return jsonify({"error": f"These fields cannot be edited here: {', '.join(refused)}"}), 400

    row = _application(vendor_id)
    if row is None:
        return jsonify({"error": "Application not found."}), 404
    if _queue_of(row["status"]) != "maker":
        return jsonify({"error": f"The application is not with the maker (status {row['status']}).", "status": row["status"]}), 409
    saved = _saved_details(vendor_id, row)

    locked = [field for field in sent if field in EDIT_LOCKED]
    if locked:
        return jsonify({"error": f"These fields are verified or entered by the customer and cannot be changed: {', '.join(locked)}", "fields": locked}), 400
    filled = [field for field in sent if _norm(saved.get(field))]
    if filled:
        return jsonify({"error": f"These fields already have a value entered by the customer: {', '.join(filled)}", "fields": filled}), 400

    values, demat_values = deps["normalise_values"]({field: sent[field] for field in sent})
    new = {**values, **demat_values}
    new = {field: value for field, value in new.items() if _norm(value)}
    if not new:
        return jsonify({"error": "No changes to save."}), 400
    changed = new

    error = vendors._validate_vendor_values({k: v for k, v in new.items() if k not in demat.FIELDS}, existing=saved)
    if not error:
        error = demat.validation_error({f: new[f] for f in demat.FIELDS if f in new})
    if error:
        return jsonify({"error": error}), 400

    vendor_changes = {f: v for f, v in changed.items() if f in values}
    demat_changes = {f: v for f, v in changed.items() if f in demat_values}
    conn = get_connection()
    try:
        cursor = conn.cursor()
        if vendor_changes:
            assignments = ", ".join(f"{field} = %s" for field in vendor_changes)
            params = list(vendor_changes.values())
            if "vendor_legal_name" in vendor_changes:  # `name` mirrors the legal name, as the customer's save keeps it
                assignments += ", name = %s"
                params.append(vendor_changes["vendor_legal_name"])
            # Only from the status it was read in, so the checker's or the customer's move at the same moment is not overwritten.
            cursor.execute(f"UPDATE vendor SET {assignments} WHERE vendor_id = %s AND status = %s", (*params, vendor_id, row["status"]))
            if cursor.rowcount != 1:
                conn.rollback()
                return jsonify({"error": "The application changed meanwhile; reload it."}), 409
        else:
            cursor.execute("SELECT status FROM vendor WHERE vendor_id = %s AND status = %s FOR UPDATE", (vendor_id, row["status"]))
            if cursor.fetchone() is None:
                conn.rollback()
                return jsonify({"error": "The application changed meanwhile; reload it."}), 409
        if demat_changes and not deps["demat_columns"]():
            # Without the demat columns the values are kept as audit rows, as the customer's save keeps them.
            deps["save_demat_fallback"](cursor, vendor_id, demat_values)
        application_history.audit(
            cursor, vendor_id, "maker_edited", "maker",
            {field: _plain(saved.get(field)) for field in changed},
            {**{field: _plain(value) for field, value in changed.items()}, "by": by},
        )
        conn.commit()
    except MySQLError as err:
        conn.rollback()
        return error_response(err)
    finally:
        conn.close()
    return jsonify({**_summary(row), "changed": sorted(changed)}), 200
