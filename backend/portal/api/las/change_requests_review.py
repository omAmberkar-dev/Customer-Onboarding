"""LAS's maker and checker review the changes customers ask to make to their details (vendor_update_request, update_requests.py).

A customer's request never touches their `vendor` row: it holds the old and new values until LAS's checker approves it, and
only that approval copies the new values onto the vendor, in the same transaction as the status change and its audit_log
row. A return or rejection leaves the vendor exactly as it was.

    update requested  --maker forward-->  sent for approval  --checker approve-->  approved (values applied)
    update requested  --maker return-->   returned   (the customer may send a new request)
    update requested  --maker reject-->   rejected
    sent for approval --checker return--> update requested (back with the maker)
    sent for approval --checker reject--> rejected

Four eyes: the checker who approves cannot be the maker who forwarded it. Before disbursement only: once LAS shows any
drawdown disbursed (or settled), a request can neither be sent nor approved, and when LAS cannot be read the answer is
"not now" (the restriction fails closed). LAS has no authorised process for post-disbursement changes yet.

    GET  /las/change-requests?queue=maker|checker|all
    GET  /las/change-requests/<id>          the request, the customer's current values, disbursement status, history
    POST /las/change-requests/<id>/actions  {"role", "action": "forward|approve|return|reject", "by", "remark"}
    GET  /vendors/me/update-requests/eligibility   (customer) {"allowed", "reason"}
"""
import json
import logging
import re
from datetime import datetime

from flask import Blueprint, g, jsonify, request
from mysql.connector import Error as MySQLError

from portal.services import application_history
from portal.core import auth
from portal.api.las import las_integration
from portal.api.customer import notifications_feed
from portal.services import update_requests
from portal.core.db import error_response, get_connection

log = logging.getLogger(__name__)

bp = Blueprint("change_requests_customer", __name__)
las_bp = Blueprint("las_change_requests", __name__, url_prefix="/las")
las_bp.before_request(las_integration._require_key)
deps = {}

ENTITY = "vendor_update_request"
REQUESTED, SENT = update_requests.STATUS_REQUESTED, update_requests.STATUS_SENT
APPROVED, REJECTED, RETURNED = update_requests.STATUS_APPROVED, update_requests.STATUS_REJECTED, update_requests.STATUS_RETURNED
QUEUES = {"maker": REQUESTED, "checker": SENT}
DISBURSED = ("disbursed", "settled")
LOCKED_AFTER_DISBURSEMENT = "Your details can't be changed after your loan has been disbursed. Please contact support if something is wrong."
CANNOT_CHECK = "We can't confirm your loan status right now, so your details can't be changed at the moment. Please try again later."


def configure(**kwargs):
    """profile_fields: the vendor columns a request may change (app.PROFILE_FIELDS); validate(values, vendor) -> error or None."""
    deps.update(kwargs)


def _plain(value):
    if isinstance(value, datetime):
        return value.strftime("%Y-%m-%d %H:%M:%S")
    return value


def disbursement_lock(vendor_id):
    """(locked, reason): locked is True after disbursement and also when LAS cannot be read (fail closed)."""
    journey = notifications_feed._journey(vendor_id)
    if journey is None:
        return True, CANNOT_CHECK
    if any(isinstance(d, dict) and d.get("status") in DISBURSED for d in journey.get("drawdowns") or []):
        return True, LOCKED_AFTER_DISBURSEMENT
    return False, None


@bp.get("/vendors/me/update-requests/eligibility")
@auth.vendor_required(auth.STAGE_ACTIVE)
def eligibility():
    locked, reason = disbursement_lock(g.vendor["vendor_id"])
    return jsonify({"allowed": not locked, "reason": reason}), 200


# --- LAS --------------------------------------------------------------------------------------------------------------

class _Db:
    def __enter__(self):
        self.conn = get_connection()
        self.cursor = self.conn.cursor(dictionary=True)
        return self.conn, self.cursor

    def __exit__(self, *exc):
        try:
            self.cursor.close()
        finally:
            self.conn.close()


def _clean(row):
    return {key: _plain(value) for key, value in update_requests._clean(dict(row)).items()}


def _queue_of(status):
    return {REQUESTED: "maker", SENT: "checker"}.get(status)


def _summary(row):
    return {
        "id": row["request_id"], "portal_customer_id": row["vendor_id"], "customer_name": row.get("vendor_legal_name"),
        "customer_email": row.get("email"), "status": row["status"], "queue": _queue_of(row["status"]),
        "changed_fields": row["changed_fields"], "requested_at": row["requested_at"], "maker_actor": row.get("maker_actor"),
        "checker_actor": row.get("checker_actor"), "updated_at": row.get("updated_at"),
    }


def _read(cursor, request_id):
    cursor.execute(
        "SELECT r.*, v.vendor_legal_name, v.email FROM vendor_update_request r JOIN vendor v ON v.vendor_id = r.vendor_id "
        "WHERE r.request_id = %s",
        (request_id,),
    )
    row = cursor.fetchone()
    return _clean(row) if row else None


@las_bp.get("/change-requests")
def las_list():
    queue = (request.args.get("queue") or "maker").lower()
    if queue not in (*QUEUES, "all"):
        return jsonify({"error": "queue must be maker, checker or all"}), 400
    with _Db() as (_, cursor):
        cursor.execute(
            "SELECT r.*, v.vendor_legal_name, v.email FROM vendor_update_request r JOIN vendor v ON v.vendor_id = r.vendor_id "
            "ORDER BY r.requested_at DESC, r.request_id DESC"
        )
        rows = [_clean(row) for row in cursor.fetchall()]
    if queue != "all":
        rows = [row for row in rows if row["status"] == QUEUES[queue]]
    return jsonify([_summary(row) for row in rows]), 200


@las_bp.get("/change-requests/<int:request_id>")
def las_get(request_id):
    with _Db() as (_, cursor):
        row = _read(cursor, request_id)
        if row is None:
            return jsonify({"error": "Change request not found."}), 404
        fields = [f for f in row["changed_fields"] if f in deps["profile_fields"]()]
        current = {}
        if fields:
            cursor.execute(f"SELECT {', '.join(fields)} FROM vendor WHERE vendor_id = %s", (row["vendor_id"],))
            current = {key: _plain(value) for key, value in (cursor.fetchone() or {}).items()}
        cursor.execute(
            "SELECT action, actor, before_value, after_value, created_at FROM audit_log WHERE entity_type = %s AND entity_id = %s "
            "ORDER BY created_at, id",
            (ENTITY, str(request_id)),
        )
        history = [{**{k: _plain(v) for k, v in h.items()}, **{k: _json(h[k]) for k in ("before_value", "after_value")}} for h in cursor.fetchall()]
    disbursed, reason = (None, None)
    if row["status"] in (REQUESTED, SENT):
        disbursed, reason = disbursement_lock(row["vendor_id"])
    return jsonify({**_summary(row), "old_values": row["old_values"], "new_values": row["new_values"], "current_values": current,
                    "rejection_reason": row.get("rejection_reason"), "locked": disbursed, "locked_reason": reason,
                    "history": history}), 200


def _json(value):
    if isinstance(value, (str, bytes)):
        try:
            return json.loads(value)
        except ValueError:
            return value
    return value


ALLOWED = {("maker", "forward"), ("maker", "return"), ("maker", "reject"), ("checker", "approve"), ("checker", "return"), ("checker", "reject")}


def _norm(value):
    return "" if value is None else str(value).strip()


def _customer_reason(role, action, remark, row):
    """rejection_reason is shown to the customer: the reason for a return to them or a rejection. A checker's return to the
    maker is internal (kept in audit_log only), and an approval clears any earlier reason."""
    if action == "reject" or (role == "maker" and action == "return"):
        return remark
    if action == "approve":
        return None
    return row.get("rejection_reason")


@las_bp.post("/change-requests/<int:request_id>/actions")
def las_act(request_id):
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify({"error": "Request body must be JSON"}), 400
    role, action = str(data.get("role") or "").lower(), str(data.get("action") or "").lower()
    by = str(data.get("by") or "").strip()[:100]
    remark = re.sub(r"\s+", " ", str(data.get("remark") or "")).strip()[:500] or None
    if (role, action) not in ALLOWED:
        return jsonify({"error": "Allowed: maker forward / return / reject, checker approve / return / reject"}), 400
    if not by:
        return jsonify({"error": "by (the LAS user) is required."}), 400
    if action in ("return", "reject") and not remark:
        return jsonify({"error": f"A remark is required to {action} a change request."}), 400

    with _Db() as (conn, cursor):
        row = _read(cursor, request_id)
        if row is None:
            return jsonify({"error": "Change request not found."}), 404
        if _queue_of(row["status"]) != role:
            return jsonify({"error": f"The change request is not with the {role} (status {row['status']}).", "status": row["status"]}), 409
        if role == "checker" and action == "approve" and _norm(row.get("maker_actor")).lower() == by.lower():
            return jsonify({"error": "You forwarded this request as the maker, so another checker must approve it."}), 409

        if action == "forward" or (role == "checker" and action == "approve"):
            locked, reason = disbursement_lock(row["vendor_id"])
            if locked:
                return jsonify({"error": "Customer details can't be changed: " + (
                    "the customer's loan has been disbursed." if reason == LOCKED_AFTER_DISBURSEMENT else
                    "LAS could not confirm the loan is not yet disbursed. Try again.")}), 409

        stamp = ("maker_actor = %s, maker_actioned_at = NOW()" if role == "maker" else "checker_actor = %s, checker_actioned_at = NOW()")
        new_status = {("maker", "forward"): SENT, ("maker", "return"): RETURNED, ("maker", "reject"): REJECTED,
                      ("checker", "approve"): APPROVED, ("checker", "return"): REQUESTED, ("checker", "reject"): REJECTED}[(role, action)]
        applied = {}
        try:
            if new_status == APPROVED:
                allowed = set(deps["profile_fields"]())
                fields = [f for f in row["changed_fields"] if f in allowed]
                if fields != list(row["changed_fields"]) or not fields:
                    return jsonify({"error": "The request names fields that cannot be changed; reject it."}), 409
                cursor.execute("SELECT * FROM vendor WHERE vendor_id = %s", (row["vendor_id"],))
                current = cursor.fetchone() or {}
                stale = [f for f in fields if _norm(current.get(f)) != _norm(row["old_values"].get(f))]
                if stale:
                    return jsonify({"error": "The customer's details changed since this request was made (" + ", ".join(stale)
                                    + "). Reject it; the customer can send a new one."}), 409
                applied = {f: row["new_values"].get(f) for f in fields}
                error = deps["validate"](applied, current) if deps.get("validate") else None
                if error:
                    return jsonify({"error": f"The requested values are not valid: {error}"}), 409
            cursor.execute(
                f"UPDATE vendor_update_request SET status = %s, {stamp}, rejection_reason = %s"
                f"{', applied_at = NOW()' if new_status == APPROVED else ''} WHERE request_id = %s AND status = %s",
                (new_status, by, _customer_reason(role, action, remark, row), request_id, row["status"]),
            )
            if cursor.rowcount != 1:
                conn.rollback()
                return jsonify({"error": "The change request changed meanwhile; reload it."}), 409
            if applied:
                assignments = ", ".join(f"{f} = %s" for f in applied)
                cursor.execute(f"UPDATE vendor SET {assignments} WHERE vendor_id = %s", (*applied.values(), row["vendor_id"]))
                application_history.audit(cursor, row["vendor_id"], "details_updated", "checker",
                                          {f: row["old_values"].get(f) for f in applied}, {**applied, "request_id": request_id, "by": by})
            application_history.audit(cursor, request_id, f"{role}_{action}", role, {"status": row["status"]}, {
                "status": new_status, "by": by, **({"remark": remark} if remark else {}), "vendor_id": row["vendor_id"],
            }, entity_type=ENTITY)
            conn.commit()
        except MySQLError as err:
            conn.rollback()
            return error_response(err)
        row = _read(cursor, request_id)
    log.info("CHANGE_REQUEST_%s_%s request=%s by=%s", role.upper(), action.upper(), request_id, by)
    return jsonify(_summary(row)), 200
