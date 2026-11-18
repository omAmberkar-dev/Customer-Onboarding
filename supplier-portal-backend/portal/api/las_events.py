"""Events LAS Central pushes to the portal (docs/LAS-AGREEMENT-INTEGRATION.md, section 2).

    POST /integrations/las/events      X-LAS-Signature: sha256=<hex HMAC-SHA256(LAS_CALLBACK_SECRET, raw body)>

las.agreement.sent.v1 is a NOTICE with no document: the agreement itself stays in Central and is fetched on demand. Its
only effect is the customer's stage (vendor.status), which gates the portal while the onboarding agreement awaits signature:

    approved / agreement_sent                     ->  agreement_sent        (onboarding: the customer must sign the first one)
    any later stage (active ...)                  ->  unchanged, gated:false (a renewal is shown on /agreements, no gate)
    still in review / returned / rejected         ->  409 customer_not_ready (Central retries: it is only ordering)

Setting a status is idempotent, so no event ledger is kept; Central dedupes by event_id on its side.
"""
import hashlib
import hmac
import json
import logging
import os
import re

from flask import Blueprint, jsonify, request
from mysql.connector import Error as MySQLError

from portal.core import auth
from portal.core.db import error_response, get_connection

log = logging.getLogger(__name__)

bp = Blueprint("las_events", __name__, url_prefix="/integrations/las")

MAX_BODY_BYTES = 64 * 1024
EVENT_ID = re.compile(r"^[0-9a-fA-F-]{36}$")
AGREEMENT_ID = re.compile(r"^[A-Za-z0-9_-]{1,40}$")

# vendor.status values (lower case) a sent notice moves to agreement_sent; all of them are the onboarding agreement.
# Only a customer who has not signed yet is gated: once the first agreement is signed (status active), later ones just queue for the
# Agreements page.
GATE_FROM = {auth.STATUS_APPROVED, "02", auth.STATUS_AGREEMENT_SENT}
# Stages after onboarding: the notice is accepted but does not gate.
PAST_ONBOARDING = {auth.STAGE_ACTIVE, auth.STAGE_CHANGE_REQUESTED}


def _error(status, code, message):
    return jsonify({"code": code, "error": message}), status


def signature_ok(raw, header, secret):
    """Constant-time check of `sha256=<hex>` over the raw bytes (compared as bytes: a non-ASCII header is just wrong)."""
    if not secret or not header.startswith("sha256="):
        return False
    expected = hmac.new(secret.encode(), raw, hashlib.sha256).hexdigest().encode()
    return hmac.compare_digest(expected, header[7:].strip().encode("utf-8", "replace"))


def validate_sent(body):
    """The notice's fields, or raises ValueError naming the bad one."""
    if not isinstance(body, dict):
        raise ValueError("body")
    for field, expected in (("contract_version", "1.0"), ("source_system", "LAS-Central"), ("event_type", "las.agreement.sent.v1")):
        if body.get(field) != expected:
            raise ValueError(field)
    if not isinstance(body.get("event_id"), str) or not EVENT_ID.match(body["event_id"]):
        raise ValueError("event_id")
    customer_id = body.get("customer_id")
    if isinstance(customer_id, bool) or not isinstance(customer_id, int) or customer_id < 1:
        raise ValueError("customer_id")
    if not isinstance(body.get("agreement_id"), str) or not AGREEMENT_ID.match(body["agreement_id"]):
        raise ValueError("agreement_id")
    version = body.get("version")
    if isinstance(version, bool) or not isinstance(version, int) or version < 1:
        raise ValueError("version")
    return customer_id


@bp.post("/events")
def receive_event():
    raw = request.get_data(cache=True)  # the exact bytes Central signed, read before any JSON parsing
    secret = os.getenv("LAS_CALLBACK_SECRET", "")
    if not secret:
        return _error(503, "not_configured", "LAS_CALLBACK_SECRET is not set.")
    if not signature_ok(raw, request.headers.get("X-LAS-Signature", ""), secret):
        return _error(401, "invalid_signature", "Invalid or missing X-LAS-Signature.")
    if len(raw) > MAX_BODY_BYTES:
        return _error(413, "payload_too_large", "The event is too large.")
    try:
        body = json.loads(raw)
    except ValueError:
        return _error(422, "invalid_event", "The body is not JSON.")
    if not isinstance(body, dict) or body.get("event_type") != "las.agreement.sent.v1":
        return _error(422, "unsupported_event", "Unknown event_type.")
    try:
        customer_id = validate_sent(body)
    except ValueError as err:
        return jsonify({"code": "invalid_event", "error": "The event is not valid.", "field": str(err)}), 422
    return _agreement_sent(customer_id, body)


def _agreement_sent(customer_id, body):
    conn = cursor = None
    try:
        conn = get_connection()
        cursor = conn.cursor(dictionary=True)
        cursor.execute("SELECT vendor_id, status FROM vendor WHERE vendor_id = %s FOR UPDATE", (customer_id,))
        vendor = cursor.fetchone()
        if vendor is None:
            conn.rollback()
            return _error(404, "customer_not_found", "No customer with this id.")
        status = str(vendor["status"] or "").strip().lower()
        stage = auth.stage_for(vendor["status"])
        if status in GATE_FROM:
            if status != auth.STATUS_AGREEMENT_SENT:
                cursor.execute("UPDATE vendor SET status = %s WHERE vendor_id = %s", (auth.STATUS_AGREEMENT_SENT, customer_id))
            conn.commit()
            log.info("Agreement %s v%s issued to customer %s (event %s)", body["agreement_id"], body["version"], customer_id, body["event_id"])
            return jsonify({"accepted": True, "gated": True}), 200
        conn.rollback()
        if stage in PAST_ONBOARDING:
            return jsonify({"accepted": True, "gated": False}), 200
        return _error(409, "customer_not_ready", "The customer's onboarding is not approved yet.")
    except MySQLError as err:
        if conn is not None:
            conn.rollback()
        return error_response(err)
    finally:
        if cursor is not None:
            cursor.close()
        if conn is not None:
            conn.close()
