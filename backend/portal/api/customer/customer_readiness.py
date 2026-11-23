"""Whether LAS holds the details the signed-in customer needs before they apply (2026-11-21), and how they send them:

    GET  /vendors/me/readiness        { demat: {ready, missing: [{key, label}], request}, bank: {...}, unavailable }  (active customers)
    POST /vendors/me/details-requests { kind: "demat" | "bank", values: {key: value} } -> 201 {request}; LAS's 400 / 409 words
                                        pass through with their status; LAS unreachable -> 503
    POST /vendors/me/readiness/verify-demat { value } -> the onboarding form's Demat ID check (demat.verify_for_form): the same body
                                        and status, {verified, message, fill: {dp_id, bo_id, depository}}; an active customer cannot call
                                        /vendors/verify/demat, which is for the draft and returned stages

LAS is the record (services/customer_readiness.py). Demat details are needed before a loan application (a sanction), Bank details
before a drawdown. A customer whose record lacks them sends LAS a request to update it; LAS's maker applies it, and the screens'
Apply buttons open once LAS's readiness says ready. When LAS cannot say, the answer is 200 with unavailable true and both kinds
ready: nothing is blocked on a guess, and LAS still refuses what is missing (las_refusals.py).

LAS is called server to server (customer_journey._las / _las_post): GET {LAS}/api/customer-portal/readiness?portalId= and
POST {LAS}/api/customer-portal/details-update-requests. portalId is always the signed-in customer's vendor id, never the body's.
The values (a bank account number) are shape-checked with the onboarding form's own rules, passed to LAS and never logged, audited
or returned.
"""
import logging
import re

from flask import Blueprint, g, jsonify, request

from portal.api.customer import customer_journey
from portal.api.customer.customer_journey import LasUnavailable
from portal.core import auth
from portal.core.db import get_connection
from portal.integrations import verification
from portal.services import agreement_hold, application_history, customer_readiness, demat

log = logging.getLogger(__name__)

bp = Blueprint("customer_readiness", __name__)

ENTITY = "details_update_request"  # audit_log.entity_type only (entity_id = LAS's id); the portal keeps no such table
POST_PATH = "/details-update-requests"
SEND_FAILED = "Your details could not be sent right now. Please try again in a little while."
# Used only when LAS refuses without words of its own.
REFUSED = {
    400: "These details could not be accepted. Please check them and try again.",
    409: "Your details can't be updated right now.",
}
KEYS = {
    "demat": ("demat_id", "dp_id", "bo_id", "depository"),
    "bank": ("account_holder_name", "bank_name", "branch_name", "bank_account_no", "ifsc_code"),
}
MAX_LENGTHS = {"account_holder_name": 100, "bank_name": 100, "branch_name": 100, "bank_account_no": 17, "ifsc_code": 11,
               "demat_id": 16, "dp_id": 8, "bo_id": 16, "depository": 4}
MAX_RAW = 200
_SPACES = re.compile(r"\s+")
_CONTROL = re.compile(r"[\x00-\x1f\x7f]")
_ACCOUNT = re.compile(r"\d{6,17}")
_IFSC = re.compile(r"[A-Z]{4}0[A-Z0-9]{6}")


class Invalid(ValueError):
    """A customer value that cannot be accepted; the message is shown to the customer."""


def _clean(kind, key, raw):
    if kind == "demat":
        return demat.normalise(raw)
    if key == "bank_account_no":
        return _SPACES.sub("", raw)
    if key == "ifsc_code":
        return _SPACES.sub("", raw).upper()
    return _SPACES.sub(" ", _CONTROL.sub("", raw)).strip()


def validate(data):
    """(kind, values) to send LAS, or Invalid. Only the kind's own keys; empty ones are left out; at least one is needed."""
    if not isinstance(data, dict):
        raise Invalid("Request body must be JSON.")
    kind = data.get("kind")
    if kind not in customer_readiness.KINDS:
        raise Invalid("Choose Demat or Bank details to update.")
    given = data.get("values")
    if not isinstance(given, dict):
        raise Invalid("Enter the details to send.")
    if any(key not in KEYS[kind] for key in given):
        raise Invalid(f"Some of these details do not belong to {'Demat' if kind == 'demat' else 'Bank'} details.")
    values = {}
    for key in KEYS[kind]:
        raw = given.get(key)
        if raw is None:
            continue
        if not isinstance(raw, str):
            raise Invalid("Every detail must be text.")
        if len(raw) > MAX_RAW:
            raise Invalid("A detail you entered is too long.")
        value = _clean(kind, key, raw)
        if value:
            values[key] = value
    if not values:
        raise Invalid("Enter at least one detail to send.")
    if kind == "demat":
        if "depository" in values and values["depository"] not in demat.DEPOSITORIES:
            raise Invalid("Depository must be CDSL or NSDL.")
        for key, (pattern, message) in demat.RULES.items():
            if key in values and not pattern.match(values[key]):
                raise Invalid(message + ".")
    else:
        if "bank_account_no" in values and not _ACCOUNT.fullmatch(values["bank_account_no"]):
            raise Invalid("Enter a valid Account No: 6 to 17 digits, digits only.")
        if "ifsc_code" in values and not _IFSC.fullmatch(values["ifsc_code"]):
            raise Invalid("Enter a valid IFSC, e.g. HDFC0001234.")
    # The format rules above bound the IDs, account number and IFSC; the names are bounded here (as the vendor columns hold them).
    if any(len(value) > MAX_LENGTHS[key] for key, value in values.items()):
        raise Invalid("A detail you entered is too long.")
    return kind, values


def _body(response):
    try:
        return response.json()
    except ValueError:
        return None


def _audit(vendor_id, kind, row, keys):
    """Best effort: an audit_log row naming LAS's id, the kind and which fields (never their values). The request already exists in
    LAS, so a failure is only logged."""
    try:
        conn = get_connection()
        try:
            cursor = conn.cursor()
            application_history.audit(cursor, str(row.get("id") or ""), "submitted_to_las", "customer", None, {
                "portal_id": vendor_id, "las_id": row.get("id"), "status": row.get("status"), "kind": kind, "fields": sorted(keys),
                "by": g.vendor.get("email"),
            }, entity_type=ENTITY)
            conn.commit()
            cursor.close()
        finally:
            conn.close()
    except Exception as err:  # noqa: BLE001 - see the docstring
        log.warning("DETAILS_REQUEST_AUDIT_FAILED vendor=%s las_id=%s: %s", vendor_id, row.get("id"), err)


@bp.get("/vendors/me/readiness")
@auth.vendor_required(auth.STAGE_ACTIVE)
def my_readiness():
    state = customer_readiness.readiness(g.vendor["vendor_id"])
    if state is None:
        return jsonify({"demat": {"ready": True, "missing": [], "request": None}, "bank": {"ready": True, "missing": [], "request": None},
                        "unavailable": True}), 200
    return jsonify({**state, "unavailable": False}), 200


@bp.post("/vendors/me/readiness/verify-demat")
@auth.vendor_required(auth.STAGE_ACTIVE)
def verify_demat():
    """The Demat ID's Verify button of the Update Your Demat Details dialog: the same lookup as the onboarding form's
    (demat.verify_for_form: 200 {verified, message, fill}, 400 for a bad ID, 503 when the service is down). The service's raw
    response is never returned, and the ID is not logged."""
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify({"error": "Request body must be JSON"}), 400
    body, status = demat.verify_for_form(data.get("value"))
    return jsonify(body), status


def vendor_pan(vendor_id):
    """The signed-in customer's own PAN from their record ("" when it cannot be read): what a bank account is tied to the customer by."""
    conn = cursor = None
    try:
        conn = get_connection()
        cursor = conn.cursor(dictionary=True)
        cursor.execute("SELECT pan FROM vendor WHERE vendor_id = %s", (vendor_id,))
        row = cursor.fetchone()
        return str((row or {}).get("pan") or "").strip().upper()
    except Exception as err:  # noqa: BLE001 - no PAN means nothing is filled in and the holder PAN is not compared
        log.warning("VENDOR_PAN_UNREADABLE vendor=%s: %s", vendor_id, err)
        return ""
    finally:
        if cursor is not None:
            cursor.close()
        if conn is not None:
            conn.close()


def check_bank_account(kind, values, pan=None):
    """(message, status) when the bank account being sent is not a live account of this holder, else None. Checked when the account number,
    IFSC and holder name are all sent (a part of the details cannot be judged on its own: LAS holds the rest) and the bank verification
    is configured; fails closed when it is down."""
    if kind != "bank" or not all(values.get(key) for key in ("bank_account_no", "ifsc_code", "account_holder_name")):
        return None
    if not verification.configured("BANK"):
        return None
    body, status = verification.verify_for_form("BANK", values["bank_account_no"], pan=pan, ifsc=values["ifsc_code"], holder_name=values["account_holder_name"])
    if status != 200:
        return body.get("message") or body.get("error") or verification.UNAVAILABLE_MESSAGE, status
    if not body.get("verified"):
        return body.get("message") or "This bank account could not be verified.", 422
    return None


@bp.post("/vendors/me/readiness/verify-bank")
@auth.vendor_required(auth.STAGE_ACTIVE)
def verify_bank():
    """The Verify beside the account number of the Update Your Bank Details dialog. With just the account number, its holder name, bank,
    branch and IFSC come back in "fill" when the bank's record carries the signed-in customer's own PAN (read here, not taken from the
    browser); with the IFSC and holder name as well, they are matched against the record. 200 {verified, message, fill?}, 400 for a bad
    number, 503 when the service is down. The service's raw response is never returned, and the number is not logged."""
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify({"error": "Request body must be JSON"}), 400
    body, status = verification.verify_for_form(
        "BANK", data.get("value"), pan=vendor_pan(g.vendor["vendor_id"]), ifsc=data.get("ifsc"), holder_name=data.get("holder_name"), lookup=True)
    return jsonify(body), status


@bp.post("/vendors/me/details-requests")
@auth.vendor_required(auth.STAGE_ACTIVE)
@agreement_hold.write_guard
def submit_details_request():
    vendor_id = g.vendor["vendor_id"]
    try:
        kind, values = validate(request.get_json(silent=True))
    except Invalid as err:
        return jsonify({"error": str(err)}), 400
    refused = check_bank_account(kind, values, vendor_pan(vendor_id) if kind == "bank" else None)
    if refused:
        return jsonify({"error": refused[0]}), refused[1]
    try:
        response = customer_journey._las_post(POST_PATH, json={"portalId": vendor_id, "kind": kind, "values": values})
    except LasUnavailable as err:
        log.warning("DETAILS_REQUEST_LAS_UNAVAILABLE vendor=%s kind=%s: %s", vendor_id, kind, err)
        return jsonify({"error": SEND_FAILED}), 503
    body = _body(response)
    if response.status_code in (200, 201):
        # Only what the contract names: whatever else LAS put in the row (an echo of the values) is not passed on.
        said = body["request"] if isinstance(body, dict) and isinstance(body.get("request"), dict) else {}
        row = {key: said[key] for key in ("id", "kind", "status", "requestedAt") if key in said}
        if not row:
            log.warning("DETAILS_REQUEST_LAS_ANSWER_UNREADABLE vendor=%s: HTTP %s without the request", vendor_id, response.status_code)
        customer_readiness.clear_cache(vendor_id)
        _audit(vendor_id, kind, row, values)
        log.info("DETAILS_REQUEST_SUBMITTED vendor=%s kind=%s las_id=%s", vendor_id, kind, row.get("id"))
        return jsonify({"request": row or None}), 201
    if response.status_code in REFUSED:
        said = body.get("error") if isinstance(body, dict) else None
        return jsonify({"error": said.strip() if isinstance(said, str) and said.strip() else REFUSED[response.status_code]}), response.status_code
    # No body in the log: LAS may echo the values.
    log.warning("DETAILS_REQUEST_LAS_FAILED vendor=%s kind=%s: LAS answered HTTP %s", vendor_id, kind, response.status_code)
    return jsonify({"error": SEND_FAILED}), 503
