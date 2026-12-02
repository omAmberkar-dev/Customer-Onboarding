"""Document change requests of an active customer: adding or replacing a document after approval (T046, SAP-SCHEMA-PLAN §5.6).

An active customer adds or replaces a document by staging the file here. The file goes to DMS at once and is registered in T017 as a staged row
(sap_documents.STAGED_STATE, no bytes in the request), and a T046 row records the request. LAS's maker forwards it (or returns / rejects it) and a
different LAS checker approves it, all in LAS Central, which writes SAP directly and applies the DMS change; the portal never calls LAS. The rules the
portal checks before it accepts a request are the ones it always had: the same file once, one open request per type, nothing changes once a drawdown is
disbursed (or when SAP cannot be read: fail closed), at most as many files of a type as it takes, and a replacement must name one of the customer's own
approved documents of that type.

    GET  /vendors/me/document-changes                 {"requests": [...], "allowed", "reason"}            (active)
    POST /vendors/me/document-changes                 multipart: doc_type, file, replaces?, note?          (active)
    GET  /vendors/me/document-changes/<id>/content    the staged file                                     (active)

Entity and field names are PROVISIONAL (the contract proposed to LASCC-Re-Architecture, 2026-11-26); they live in the constants below. Status words are
the legacy ones the screens know (update_requests.status_text).
"""
import hashlib
import logging
import re
from pathlib import Path

from flask import Blueprint, g, jsonify, request

from portal.api.customer.documents import _sha_of, file_response
from portal.core import auth
from portal.integrations import sap_client
from portal.services import agreement_hold, sap_doc_changes, sap_documents, update_requests
from portal.services.sap_documents import DOCUMENT_CONTENT_TYPES, DOCUMENT_MAX_BYTES, DOCUMENT_SIGNATURES, DOCUMENT_TYPES, LAS_TYPES, STAGED_STATE, StorageError

log = logging.getLogger(__name__)
bp = Blueprint("document_changes", __name__)

# ---- SAP names: T046 (services/sap_doc_changes.py) -------------------------------------------------------------------------------
SERVICE, BINDING, ENTITY_SET, P_DOC_CHANGE = sap_doc_changes.SERVICE, sap_doc_changes.BINDING, sap_doc_changes.ENTITY_SET, sap_doc_changes.P_DOC_CHANGE

# Domain values (not names)
OPEN = ("REQUESTED", "FORWARDED")
OPEN_OR_APPROVED = (*OPEN, "APPLIED")
KIND_ADD, KIND_REPLACE = "add", "replace"
_DOC_NUMBER = re.compile(r"^\d{1,25}$")


def _lit(value):
    return sap_client.odata_string(value)


def _label(doc_type):
    return DOCUMENT_TYPES.get(doc_type, (doc_type, 1))[0]


def _max_files(doc_type):
    return DOCUMENT_TYPES.get(doc_type, (doc_type, 1))[1]


def _for_customer(row):
    """A T046 row as the customer's screen has always seen a document change."""
    status = update_requests.status_text(row.get(P_DOC_CHANGE["status"]))
    return {
        "id": row.get(P_DOC_CHANGE["id"]), "kind": row.get(P_DOC_CHANGE["kind"]), "doc_type": row.get(P_DOC_CHANGE["doc_type_id"]),
        "type_label": _label(row.get(P_DOC_CHANGE["doc_type_id"])),
        "replaces": row.get(P_DOC_CHANGE["replaces_doc_number"]) or None, "original_name": row.get(P_DOC_CHANGE["original_name"]),
        "size": row.get(P_DOC_CHANGE["size_bytes"]), "status": status, "note": row.get(P_DOC_CHANGE["customer_note"]) or None,
        "requested_at": row.get(P_DOC_CHANGE["requested_at"]),
        "remark": row.get(P_DOC_CHANGE["customer_reason"]) if row.get(P_DOC_CHANGE["status"]) in ("RETURNED", "REJECTED") else None,
        "dms_doc_number": row.get(P_DOC_CHANGE["applied_doc_number"]) or None, "applied_at": row.get(P_DOC_CHANGE["applied_at"]) or None,
    }


def _requests_of(customer_id):
    rows, _ = sap_client.query(SERVICE, ENTITY_SET, binding=BINDING, filter=f"{P_DOC_CHANGE['customer_id']} eq {_lit(customer_id)}",
                               orderby=f"{P_DOC_CHANGE['id']} desc", top=200)
    return rows


def _file_problem(label, filename, content):
    extension = Path(filename).suffix.lower()
    if extension not in DOCUMENT_SIGNATURES:
        return f"{label}: only PDF, JPG or PNG files are accepted."
    if len(content) > DOCUMENT_MAX_BYTES:
        return f"{label}: each file must be 5 MB or smaller."
    if not content.startswith(DOCUMENT_SIGNATURES[extension]):
        return f"{label}: {filename} is not a valid {extension[1:].upper()} file."
    return None


def _failure(err):
    body, status = err.as_response() if isinstance(err, sap_client.SapError) else ({"error": "Unable to save the document. Please try again."}, 502)
    return jsonify(body), status


@bp.get("/vendors/me/document-changes")
@auth.vendor_required(auth.STAGE_ACTIVE)
def my_changes():
    vendor_id = g.vendor["vendor_id"]
    try:
        rows = _requests_of(vendor_id)
    except sap_client.SapError as err:
        return _failure(err)
    locked, reason = update_requests.disbursement_lock(vendor_id)
    return jsonify({"requests": [_for_customer(r) for r in rows], "allowed": not locked, "reason": reason}), 200


def handle_stage(vendor, form, files):
    """Stage one document change, apart from the HTTP plumbing: (body, status)."""
    vendor_id = vendor["vendor_id"]
    doc_type = str(form.get("doc_type") or "").strip()
    # Only the types SAP holds (LAS_TYPES): the onboarding checklist has more (a passport, a partnership deed...), which are not an active customer's to change here.
    if doc_type not in DOCUMENT_TYPES or doc_type not in LAS_TYPES:
        return {"error": "Choose a document type."}, 400
    label = _label(doc_type)
    item = files.get("file")
    if item is None or not item.filename:
        return {"error": "Attach the file."}, 400
    content = item.stream.read(DOCUMENT_MAX_BYTES + 1)
    problem = _file_problem(label, item.filename, content)
    if problem:
        return {"error": problem}, 400
    replaces = str(form.get("replaces") or "").strip().lstrip("0") or None
    if replaces and not _DOC_NUMBER.match(replaces):
        return {"error": "Choose the document to replace from your documents."}, 400
    note = re.sub(r"\s+", " ", str(form.get("note") or "")).strip()[:500] or None
    sha = hashlib.sha256(content).hexdigest()
    extension = Path(item.filename).suffix.lower()

    locked, reason = update_requests.disbursement_lock(vendor_id)
    if locked:
        return {"error": reason.replace("Your details", "Your documents").replace("your details", "your documents")}, 409
    try:
        changes = _requests_of(vendor_id)
        on_file = sap_documents.list_for_customer(vendor_id)
    except sap_client.SapError as err:
        body, status = err.as_response()
        return body, status
    except StorageError:
        log.exception("Listing documents for customer %s failed", vendor_id)
        return {"error": "Unable to check your documents right now. Please try again."}, 502
    if any(c.get(P_DOC_CHANGE["doc_type_id"]) == doc_type and c.get(P_DOC_CHANGE["status"]) in OPEN for c in changes):
        return {"error": f"You already have a {label} change with our team. Please wait for it to be reviewed."}, 409
    held = {_sha_of(d) for d in on_file} - {""} | {
        c.get(P_DOC_CHANGE["sha256"]) for c in changes if c.get(P_DOC_CHANGE["status"]) in OPEN_OR_APPROVED and c.get(P_DOC_CHANGE["sha256"])}
    if sha in held:
        return {"error": f"{item.filename} is already one of your documents. Attach a different file."}, 409

    approved = [d for d in on_file if d["state"] == "A" and d["type"] == doc_type]
    if replaces:
        if not any(d["blob_name"] == replaces for d in approved):
            return {"error": f"Choose the {label} to replace from your documents."}, 400
    else:
        # Everything on file of the type counts, approved or still waiting for approval: at most as many as the type takes.
        if sum(1 for d in on_file if d["type"] == doc_type) >= _max_files(doc_type):
            return {"error": f"You already have the most {label} files we keep. Replace one instead."}, 409

    staged = None
    try:
        staged = sap_documents.upload(vendor_id, doc_type, item.filename, DOCUMENT_CONTENT_TYPES[extension], content, state=STAGED_STATE)
        body, _ = sap_client.post(SERVICE, ENTITY_SET, binding=BINDING, json={
            P_DOC_CHANGE["customer_id"]: str(vendor_id), P_DOC_CHANGE["kind"]: KIND_REPLACE if replaces else KIND_ADD,
            P_DOC_CHANGE["doc_type_id"]: doc_type, P_DOC_CHANGE["doc_type_code"]: LAS_TYPES[doc_type],
            P_DOC_CHANGE["replaces_doc_number"]: replaces or "", P_DOC_CHANGE["staged_doc_number"]: staged,
            P_DOC_CHANGE["original_name"]: item.filename[:255], P_DOC_CHANGE["mime_type"]: DOCUMENT_CONTENT_TYPES[extension],
            P_DOC_CHANGE["size_bytes"]: len(content), P_DOC_CHANGE["sha256"]: sha, P_DOC_CHANGE["customer_note"]: note or ""})
    except (StorageError, sap_client.SapError) as err:
        log.exception("Staging a document change for customer %s failed", vendor_id)
        if staged:  # the request was not recorded: do not leave the staged file behind
            try:
                sap_documents.withdraw(vendor_id, staged)
            except (StorageError, sap_client.SapError):
                log.exception("Could not withdraw the staged file %s", staged)
        if isinstance(err, sap_client.SapError):
            return err.as_response()
        return {"error": "Unable to save the document. Please try again."}, 502
    log.info("DOCUMENT_CHANGE_REQUESTED request=%s customer=%s type=%s replaces=%s", body.get(P_DOC_CHANGE["id"]), vendor_id, doc_type, replaces)
    return _for_customer(body), 201


@bp.post("/vendors/me/document-changes")
@auth.vendor_required(auth.STAGE_ACTIVE)
@agreement_hold.write_guard
def stage_change():
    body, status = handle_stage(g.vendor, request.form, request.files)
    return jsonify(body), status


@bp.get("/vendors/me/document-changes/<request_id>/content")
@auth.vendor_required(auth.STAGE_ACTIVE)
def my_change_content(request_id):
    vendor_id = g.vendor["vendor_id"]
    try:
        row = next((r for r in _requests_of(vendor_id) if str(r.get(P_DOC_CHANGE["id"])) == str(request_id)), None)
        if row is None or not row.get(P_DOC_CHANGE["staged_doc_number"]):
            return jsonify({"error": "Document not found."}), 404
        content, mime_type, name = sap_documents.content(vendor_id, row[P_DOC_CHANGE["staged_doc_number"]])
    except LookupError:
        return jsonify({"error": "Document not found."}), 404
    except (StorageError, sap_client.SapError):
        log.exception("Reading the staged file of document change %s failed", request_id)
        return jsonify({"error": "Unable to load the document right now."}), 502
    return file_response(content, mime_type, row.get(P_DOC_CHANGE["original_name"]) or name)
