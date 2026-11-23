"""Loan Closure requests a customer raises in the portal (2026-11-23).

The portal keeps no closure request of its own (no table): LAS is the record. A request is shape-checked here and passed to LAS, which
applies its OWN Loan Closure rules to the facility (active, no dues, no principal owed, nothing ahead, no excess: services/closure.mjs),
keeps the request for its maker, and reads the status back from SAP's closure row as the maker and checker act on it. The customer sees
Pending with Maker, Pending with Checker, Approved or Rejected (with the reason). Once approved and done, the Loan Closure Letter and the
No Dues Certificate LAS emailed are the very PDFs pushed to the Notification Center (type closure, application_ref = the request's id);
this module lists them on the request, and they open through the Notification Center's own file route, so no PDF is kept twice.

Customer routes (signed in, active):
    GET  /vendors/me/loan-closure/options    {facilities, unavailable}   the customer's active loans, each `eligible` or with its `reason`
    GET  /vendors/me/loan-closure/requests   {requests, unavailable}     newest first, each with `documents` once approved
    POST /vendors/me/loan-closure/requests   {facilityId, note} -> 201 {request}; LAS's 400 / 409 words pass through with their status;
                                             LAS unreachable -> 503

LAS is called server to server (customer_journey._las / _las_post, X-Portal-Key):
    GET {LAS}/api/customer-portal/closure-options?portalId=   GET {LAS}/api/customer-portal/closure-requests?portalId=
    POST {LAS}/api/customer-portal/closure-requests
portalId is always the signed-in customer's vendor id, never taken from the request, so a customer can only ever see or ask for their own loans.
"""
import logging
import re

from flask import Blueprint, g, jsonify, request

from portal.api.customer import customer_home, customer_journey
from portal.api.customer.customer_journey import LasUnavailable
from portal.core import auth
from portal.core.db import get_connection
from portal.services import agreement_hold, application_history

log = logging.getLogger(__name__)

bp = Blueprint("customer_loan_closure", __name__)

ENTITY = "loan_closure_request"  # audit_log.entity_type only (entity_id = LAS's id); the portal has no closure request table
OPTIONS_PATH = "/closure-options"
REQUESTS_PATH = "/closure-requests"
MAX_NOTE = 200  # LAS's closure remark limit
SEND_FAILED = "Your loan closure request could not be sent right now. Please try again in a little while."
# Used only when LAS refuses without words of its own.
REFUSED = {
    400: "This loan closure request could not be accepted. Please check the details and try again.",
    409: "A closure can't be requested for this loan right now.",
}
_FACILITY = re.compile(r"^[\w-]{1,40}$")
_CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")


class Invalid(ValueError):
    """A customer value that cannot be accepted; the message is shown to the customer."""


def validate(data):
    """The body LAS is sent (without portalId), or Invalid."""
    if not isinstance(data, dict):
        raise Invalid("Request body must be JSON.")
    facility = data.get("facilityId")
    if not isinstance(facility, str) or not _FACILITY.match(facility.strip()):
        raise Invalid("Choose the loan you want to close.")
    values = {"facilityId": facility.strip()}
    note = data.get("note")
    if note is not None and not isinstance(note, str):
        raise Invalid("The note must be text.")
    note = re.sub(r"\s+", " ", _CONTROL.sub("", note or "")).strip()
    if len(note) > MAX_NOTE:
        raise Invalid(f"The note can be at most {MAX_NOTE} characters.")
    if note:
        values["note"] = note
    return values


def _body(response):
    try:
        return response.json()
    except ValueError:
        return None


def _read(path, key, vendor_id):
    """LAS's answer (a dict holding a list under `key`), or LasUnavailable."""
    response = customer_journey._las(path, params={"portalId": vendor_id})
    body = _body(response) if response.status_code == 200 else None
    if not isinstance(body, dict) or not isinstance(body.get(key), list):
        raise LasUnavailable(f"LAS answered HTTP {response.status_code} ({response.headers.get('Content-Type', '')}) for {path}")
    return body


def _documents_by_request(vendor_id):
    """{application_ref: [{index, fileName, size, notificationId}]}: the closure PDFs kept in this customer's Notification Center.
    {} when they can't be read: the list still loads, and the documents are in the Notification Center."""
    def reader(cursor):
        cursor.execute(
            "SELECT n.notification_id, n.application_ref, a.seq, a.file_name, a.size_bytes FROM customer_notification n "
            "JOIN customer_notification_attachment a ON a.notification_id = n.notification_id "
            "WHERE n.vendor_id = %s AND n.type = 'closure' ORDER BY n.notification_id, a.seq",
            (vendor_id,),
        )
        return cursor.fetchall()

    rows, ok = customer_home._read("loan closure documents", reader)
    found = {}
    for row in (rows or []) if ok else []:
        found.setdefault(row["application_ref"], []).append(
            {"index": row["seq"], "fileName": row["file_name"], "size": row["size_bytes"], "notificationId": f"comm-{row['notification_id']}"})
    return found


def _audit(vendor_id, row, values):
    """Best effort: an audit_log row naming LAS's id. The request already exists in LAS, so a failure is only logged."""
    try:
        conn = get_connection()
        try:
            cursor = conn.cursor()
            application_history.audit(cursor, str(row.get("id") or ""), "submitted_to_las", "customer", None, {
                "portal_id": vendor_id, "las_id": row.get("id"), "status": row.get("status"),
                "facility": values["facilityId"], "sanction_no": row.get("sanctionNo"), "by": g.vendor.get("email"),
            }, entity_type=ENTITY)
            conn.commit()
            cursor.close()
        finally:
            conn.close()
    except Exception as err:  # noqa: BLE001 - see the docstring
        log.warning("LOAN_CLOSURE_AUDIT_FAILED vendor=%s las_id=%s: %s", vendor_id, row.get("id"), err)


@bp.get("/vendors/me/loan-closure/options")
@auth.vendor_required(auth.STAGE_ACTIVE)
def closure_options():
    vendor_id = g.vendor["vendor_id"]
    try:
        body = _read(OPTIONS_PATH, "facilities", vendor_id)
    except LasUnavailable as err:
        log.warning("LOAN_CLOSURE_OPTIONS_LAS_UNAVAILABLE vendor=%s: %s", vendor_id, err)
        return jsonify({"facilities": [], "unavailable": True}), 200
    return jsonify({"facilities": [f for f in body["facilities"] if isinstance(f, dict)], "unavailable": False}), 200


@bp.get("/vendors/me/loan-closure/requests")
@auth.vendor_required(auth.STAGE_ACTIVE)
def my_closure_requests():
    vendor_id = g.vendor["vendor_id"]
    try:
        body = _read(REQUESTS_PATH, "requests", vendor_id)
    except LasUnavailable as err:
        log.warning("LOAN_CLOSURE_REQUESTS_LAS_UNAVAILABLE vendor=%s: %s", vendor_id, err)
        return jsonify({"requests": [], "unavailable": True}), 200
    rows = [r for r in body["requests"] if isinstance(r, dict)]
    documents = _documents_by_request(vendor_id) if any(r.get("status") == "Approved" for r in rows) else {}
    for row in rows:
        row["documents"] = documents.get(row.get("id"), []) if row.get("status") == "Approved" else []
    return jsonify({"requests": rows, "unavailable": False}), 200


@bp.post("/vendors/me/loan-closure/requests")
@auth.vendor_required(auth.STAGE_ACTIVE)
@agreement_hold.write_guard
@agreement_hold.signed_guard
def submit_closure_request():
    vendor_id = g.vendor["vendor_id"]
    try:
        values = validate(request.get_json(silent=True))
    except Invalid as err:
        return jsonify({"error": str(err)}), 400
    try:
        response = customer_journey._las_post(REQUESTS_PATH, json={**values, "portalId": vendor_id})
    except LasUnavailable as err:
        log.warning("LOAN_CLOSURE_REQUEST_LAS_UNAVAILABLE vendor=%s: %s", vendor_id, err)
        return jsonify({"error": SEND_FAILED}), 503
    body = _body(response)
    if response.status_code in (200, 201):
        row = body["request"] if isinstance(body, dict) and isinstance(body.get("request"), dict) else {}
        if not row:
            log.warning("LOAN_CLOSURE_LAS_ANSWER_UNREADABLE vendor=%s: HTTP %s without the request", vendor_id, response.status_code)
        _audit(vendor_id, row, values)
        log.info("LOAN_CLOSURE_REQUEST_SUBMITTED vendor=%s las_id=%s", vendor_id, row.get("id"))
        return jsonify({"request": {**row, "documents": []} if row else None}), 201
    if response.status_code in REFUSED:
        said = body.get("error") if isinstance(body, dict) else None
        return jsonify({"error": said.strip() if isinstance(said, str) and said.strip() else REFUSED[response.status_code]}), response.status_code
    log.warning("LOAN_CLOSURE_LAS_FAILED vendor=%s: LAS answered HTTP %s: %s", vendor_id, response.status_code, str(response.text)[:300])
    return jsonify({"error": SEND_FAILED}), 503
