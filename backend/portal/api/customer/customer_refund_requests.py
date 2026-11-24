"""Refund requests a customer raises in the portal (2026-11-20).

The portal keeps no refund requests of its own (no table): LAS is the record. The request is shape-checked here and passed to
LAS, which recomputes the refundable excess itself, puts the request with its maker, who forwards it to the checker or declines
it. The checker's approval is pushed back and listed by customer_refunds.py (the Refunds page); this module does not touch that.

Customer routes (signed in, active):
    GET  /vendors/me/refund-options    {receipts, asOf, unavailable}   LAS unreachable -> 200, receipts [], unavailable true
    GET  /vendors/me/refund-requests   {requests, unavailable}         LAS unreachable -> 200, requests [], unavailable true
    POST /vendors/me/refund-requests   {lines: [{receiptId, amount}], note} -> 201 {request}; LAS's 400 / 409 words pass
                                       through with their status; LAS unreachable -> 503

LAS is called server to server (customer_journey._las / _las_post, X-Portal-Key):
    GET {LAS}/api/customer-portal/refund-options?portalId=   GET {LAS}/api/customer-portal/refund-requests?portalId=
    POST {LAS}/api/customer-portal/refund-requests
portalId is always the signed-in customer's vendor id, never taken from the request.
"""
import logging
import re
from decimal import Decimal, InvalidOperation

from flask import Blueprint, g, jsonify, request

from portal.api.customer import customer_journey
from portal.api.customer.customer_journey import LasUnavailable
from portal.core import auth
from portal.core.db import get_connection
from portal.services import agreement_hold
from portal.services import application_history

log = logging.getLogger(__name__)

bp = Blueprint("customer_refund_requests", __name__)

ENTITY = "refund_request"  # audit_log.entity_type only (entity_id = LAS's id); the portal has no refund request table
OPTIONS_PATH = "/refund-options"
REQUESTS_PATH = "/refund-requests"
MAX_LINES = 50
MAX_ID = 60
MAX_NOTE = 500
MAX_AMOUNT = Decimal("1000000000000")
SEND_FAILED = "Your refund request could not be sent right now. Please try again in a little while."
# Used only when LAS refuses without words of its own.
REFUSED = {
    400: "This refund request could not be accepted. Please check the details and try again.",
    409: "A refund can't be requested for these receipts right now.",
}
_CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")


class Invalid(ValueError):
    """A customer value that cannot be accepted; the message is shown to the customer."""


def validate(data):
    """The body LAS is sent (without portalId), or Invalid."""
    if not isinstance(data, dict):
        raise Invalid("Request body must be JSON.")
    lines = data.get("lines")
    if not isinstance(lines, list) or not lines:
        raise Invalid("Choose at least one receipt to refund.")
    if len(lines) > MAX_LINES:
        raise Invalid(f"You can request a refund for at most {MAX_LINES} receipts at a time.")
    out, seen = [], set()
    for line in lines:
        if not isinstance(line, dict):
            raise Invalid("Each receipt needs a receipt and an amount.")
        receipt = line.get("receiptId")
        if not isinstance(receipt, str) or not receipt.strip() or len(receipt.strip()) > MAX_ID:
            raise Invalid("A receipt in your request is not valid.")
        receipt = receipt.strip()
        if receipt in seen:
            raise Invalid("Each receipt can appear only once in a request.")
        seen.add(receipt)
        raw = line.get("amount")
        if isinstance(raw, bool) or not isinstance(raw, (int, float, str)):
            raise Invalid("Each refund amount must be a number.")
        try:
            amount = Decimal(str(raw).strip())
        except InvalidOperation:
            raise Invalid("Each refund amount must be a number.") from None
        if not amount.is_finite():
            raise Invalid("Each refund amount must be a number.")
        if amount <= 0:
            raise Invalid("Each refund amount must be more than 0.")
        if amount > MAX_AMOUNT:
            raise Invalid("A refund amount is too large.")
        if amount != amount.quantize(Decimal("0.01")):
            raise Invalid("Refund amounts can have at most 2 decimal places.")
        out.append({"receiptId": receipt, "amount": float(amount)})
    values = {"lines": out}
    note = data.get("note")
    if note is not None and not isinstance(note, str):
        raise Invalid("The note must be text.")
    note = re.sub(r"[ \t]+", " ", _CONTROL.sub("", note or "")).strip()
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


def _audit(vendor_id, row, values):
    """Best effort: an audit_log row naming LAS's id. The request already exists in LAS, so a failure is only logged."""
    try:
        conn = get_connection()
        try:
            cursor = conn.cursor()
            application_history.audit(cursor, str(row.get("id") or ""), "submitted_to_las", "customer", None, {
                "portal_id": vendor_id, "las_id": row.get("id"), "status": row.get("status"),
                "receipts": [line["receiptId"] for line in values["lines"]], "amount": sum(line["amount"] for line in values["lines"]),
                "by": g.vendor.get("email"),
            }, entity_type=ENTITY)
            conn.commit()
            cursor.close()
        finally:
            conn.close()
    except Exception as err:  # noqa: BLE001 - see the docstring
        log.warning("REFUND_REQUEST_AUDIT_FAILED vendor=%s las_id=%s: %s", vendor_id, row.get("id"), err)


@bp.get("/vendors/me/refund-options")
@auth.vendor_required(auth.STAGE_ACTIVE)
def refund_options():
    vendor_id = g.vendor["vendor_id"]
    try:
        body = _read(OPTIONS_PATH, "receipts", vendor_id)
    except LasUnavailable as err:
        log.warning("REFUND_OPTIONS_LAS_UNAVAILABLE vendor=%s: %s", vendor_id, err)
        return jsonify({"receipts": [], "asOf": None, "notAvailable": [], "unavailable": True}), 200
    receipts = [r for r in body["receipts"] if isinstance(r, dict)]
    return jsonify({"receipts": receipts, "asOf": body.get("asOf"), "notAvailable": _not_available(body.get("notAvailable")), "unavailable": False}), 200


def _not_available(rows):
    """The receipts LAS did not offer, each with its reason: only the fields the customer reads (an older LAS sends none)."""
    if not isinstance(rows, list):
        return []
    out = []
    for row in rows[:20]:
        if isinstance(row, dict) and isinstance(row.get("reason"), str) and row["reason"].strip():
            out.append({"receiptId": row.get("receiptId"), "srNo": row.get("srNo"), "date": row.get("date"),
                        "amount": row.get("amount"), "reason": row["reason"].strip()[:300]})
    return out


@bp.get("/vendors/me/refund-requests")
@auth.vendor_required(auth.STAGE_ACTIVE)
def my_refund_requests():
    vendor_id = g.vendor["vendor_id"]
    try:
        body = _read(REQUESTS_PATH, "requests", vendor_id)
    except LasUnavailable as err:
        log.warning("REFUND_REQUESTS_LAS_UNAVAILABLE vendor=%s: %s", vendor_id, err)
        return jsonify({"requests": [], "unavailable": True}), 200
    return jsonify({"requests": [r for r in body["requests"] if isinstance(r, dict)], "unavailable": False}), 200


@bp.post("/vendors/me/refund-requests")
@auth.vendor_required(auth.STAGE_ACTIVE)
@agreement_hold.write_guard
@agreement_hold.signed_guard
def submit_refund_request():
    vendor_id = g.vendor["vendor_id"]
    try:
        values = validate(request.get_json(silent=True))
    except Invalid as err:
        return jsonify({"error": str(err)}), 400
    try:
        response = customer_journey._las_post(REQUESTS_PATH, json={**values, "portalId": vendor_id})
    except LasUnavailable as err:
        log.warning("REFUND_REQUEST_LAS_UNAVAILABLE vendor=%s: %s", vendor_id, err)
        return jsonify({"error": SEND_FAILED}), 503
    body = _body(response)
    if response.status_code in (200, 201):
        row = body["request"] if isinstance(body, dict) and isinstance(body.get("request"), dict) else {}
        if not row:
            log.warning("REFUND_REQUEST_LAS_ANSWER_UNREADABLE vendor=%s: HTTP %s without the request", vendor_id, response.status_code)
        _audit(vendor_id, row, values)
        log.info("REFUND_REQUEST_SUBMITTED vendor=%s las_id=%s", vendor_id, row.get("id"))
        return jsonify({"request": row or None}), 201
    if response.status_code in REFUSED:
        said = body.get("error") if isinstance(body, dict) else None
        return jsonify({"error": said.strip() if isinstance(said, str) and said.strip() else REFUSED[response.status_code]}), response.status_code
    log.warning("REFUND_REQUEST_LAS_FAILED vendor=%s: LAS answered HTTP %s: %s", vendor_id, response.status_code, str(response.text)[:300])
    return jsonify({"error": SEND_FAILED}), 503
