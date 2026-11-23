"""Loans & Drawdown: drawdown requests a customer raises in the portal against an approved sanction (2026-11-16).

The portal keeps no drawdowns of its own (no table): LAS / SAP is the record. The customer's request is shape-checked here
and passed to LAS, which runs the same checks as its own Loans & Drawdown screen (drawdownRequest / drawdownTerms) and puts
the request with its maker, then its checker. LAS's statuses are used everywhere:

    01 Pending                   with LAS's maker ("maker") or checker ("checker")
    02 Approved                  transactionNo names SAP's deal
    03 Rejected                  decisionRemark may say why
    04 Returned for Correction   the maker sent it back with returnRemark; the customer corrects and resubmits THE SAME
                                 request (PUT), never a new one

Customer routes (signed in, active):
    GET /vendors/me/drawdowns/options   LAS's approved sanctions with what each may still draw, the form's fields, choices
                                        and defaults; LAS unreachable -> 200 with empty data and lasUnavailable true
    GET /vendors/me/drawdowns           all the customer's drawdowns (portal and LAS raised); LAS unreachable -> 200, empty
                                        list, lasUnavailable true
    POST /vendors/me/drawdowns          shape-checked against LAS's "fields", then sent to LAS -> 201 {"drawdown"}
    PUT /vendors/me/drawdowns/<id>      a returned request, corrected -> 200 {"drawdown"}
On a POST / PUT, LAS's 400 / 404 / 409 / 422 words are passed through with their status; LAS unreachable -> 503.

LAS is called server to server as customer_journey.py does (LAS_API_URL, X-Portal-Key = PORTAL_JOURNEY_KEY):
    GET  {LAS}/api/customer-portal/drawdowns/options?portalId=   GET {LAS}/api/customer-portal/drawdowns?portalId=
    POST {LAS}/api/customer-portal/drawdowns                     PUT {LAS}/api/customer-portal/drawdowns/<id>
portalId is always the signed-in customer's vendor id, never taken from the request.
"""
import logging
import re
from datetime import date
from decimal import Decimal, InvalidOperation

from flask import Blueprint, g, jsonify, request

from portal.services import agreement_hold
from portal.services import application_history
from portal.services import customer_readiness, las_refusals
from portal.core import auth
from portal.api.customer import customer_journey
from portal.api.customer.customer_journey import LasUnavailable
from portal.core.db import get_connection

log = logging.getLogger(__name__)

bp = Blueprint("drawdowns", __name__)

ENTITY = "drawdown_request"  # audit_log.entity_type only (entity_id = LAS's id); the portal has no drawdown table
LAS_PATH = "/drawdowns"
MAX_AMOUNT = Decimal("1000000000000")
MAX_TEXT = 1000
_ID = re.compile(r"^[\w.-]{1,64}$")
NUMBER_TYPES = {"amount", "number", "percent", "decimal", "money", "integer", "currency"}
STATUS_TEXT = {"01": "Pending", "02": "Approved", "03": "Rejected", "04": "Returned for Correction"}
EMPTY_OPTIONS = {"sanctions": [], "choices": {}, "defaults": {}, "fields": []}
SEND_FAILED = "Your drawdown request could not be sent to LAS right now. Please try again in a little while."
# Used only when LAS refuses without words of its own.
REFUSED = {
    400: "LAS could not accept this drawdown request. Please check the details and try again.",
    404: "We couldn't find that drawdown request.",
    409: "LAS can't take this drawdown request for this sanction right now.",
    422: "Your loan account is still being set up with LAS. Please try again later.",
}
REFUSED_PUT = {**REFUSED, 409: "This drawdown request is no longer returned for correction, so it can't be changed."}


class Invalid(ValueError):
    """A customer value that cannot be accepted; the message is shown to the customer."""


# --- values -----------------------------------------------------------------------------------------------------------

def _empty(value):
    return value is None or (isinstance(value, str) and not value.strip())


def _number(value, label, positive):
    if isinstance(value, bool):
        raise Invalid(f"{label} must be a number.")
    try:
        number = Decimal(str(value).replace(",", "").replace("%", "").strip())
    except (InvalidOperation, AttributeError):
        raise Invalid(f"{label} must be a number.") from None
    if not number.is_finite():
        raise Invalid(f"{label} must be a number.")
    if positive and number <= 0:
        raise Invalid(f"{label} must be more than 0.")
    if number < 0:
        raise Invalid(f"{label} cannot be negative.")
    if number > MAX_AMOUNT:
        raise Invalid(f"{label} is too large.")
    return float(number)


def _date(value, label):
    text = str(value).strip()
    try:
        if not re.match(r"^\d{4}-\d{2}-\d{2}$", text[:10]):
            raise ValueError
        return date.fromisoformat(text[:10])
    except ValueError:
        raise Invalid(f"Enter {label} as a date.") from None


MAKER_ONLY = ("rate", "interestCalc")


def validate(fields, data, new=True):
    """The values LAS is sent, checked for shape against LAS's own field list (types and required keys), or Invalid.
    LAS itself checks the limits, dates against the sanction and the product rules."""
    if not isinstance(data, dict):
        raise Invalid("Request body must be JSON.")
    values = {}
    if new:
        sanction = data.get("sanctionId")
        if _empty(sanction) or not isinstance(sanction, (str, int)) or isinstance(sanction, bool) or len(str(sanction)) > 64:
            raise Invalid("Choose the sanction to draw from.")
        values["sanctionId"] = sanction.strip() if isinstance(sanction, str) else sanction
    for field in fields:
        if not isinstance(field, dict) or not isinstance(field.get("key"), str) or not field["key"].strip():
            continue
        key = field["key"]
        # The interest rate and calculation method are the LAS maker's (2026-11-17): never required from, nor taken
        # from, the customer; LAS fills them in and the maker sets them at Verify & forward.
        if key in ("portalId", "sanctionId") or key in MAKER_ONLY:
            continue
        label = field.get("label") or key
        kind = str(field.get("type") or "text").lower()
        raw = data.get(key)
        if _empty(raw):
            if field.get("required"):
                raise Invalid(f"{label} is required.")
            continue
        if kind in NUMBER_TYPES:
            values[key] = _number(raw, label, positive=key == "amount" or kind == "amount")
        elif kind == "date":
            values[key] = _date(raw, label).isoformat()
        elif kind in ("boolean", "checkbox"):
            values[key] = bool(raw)
        else:
            if not isinstance(raw, (str, int, float)) or isinstance(raw, bool):
                raise Invalid(f"{label} is not valid.")
            text = re.sub(r"\s+", " ", str(raw)).strip()
            if len(text) > MAX_TEXT:
                raise Invalid(f"{label} can be at most {MAX_TEXT} characters.")
            values[key] = text
    if values.get("startDate") and values.get("endDate") and values["endDate"] < values["startDate"]:
        raise Invalid("The drawdown end date cannot be before its start date.")
    # Fees & Charges are the LAS maker's, never the customer's (2026-11-16): none is sent from here.
    return values


def _drawdown(item):
    """One LAS drawdown as the customer reads it: LAS's fields as they are, the status as LAS's two-digit code."""
    status = str(item.get("status") or "").strip()
    status = status.zfill(2) if status.isdigit() else status
    return {**item, "status": status, "statusText": STATUS_TEXT.get(status) or item.get("statusText") or ""}


def _body(response):
    try:
        return response.json()
    except ValueError:
        return None


def _options(vendor_id):
    """LAS's drawdown options for this customer, or LasUnavailable."""
    response = customer_journey._las(f"{LAS_PATH}/options", params={"portalId": vendor_id})
    body = _body(response) if response.status_code == 200 else None
    if not isinstance(body, dict) or not isinstance(body.get("sanctions"), list) or not isinstance(body.get("fields"), list):
        raise LasUnavailable(f"LAS answered HTTP {response.status_code} ({response.headers.get('Content-Type', '')}) for drawdown options")
    return {
        "sanctions": [s for s in body["sanctions"] if isinstance(s, dict)],
        "choices": body.get("choices") if isinstance(body.get("choices"), dict) else {},
        "defaults": body.get("defaults") if isinstance(body.get("defaults"), dict) else {},
        "fields": [f for f in body["fields"] if isinstance(f, dict)],
    }


def _audit(vendor_id, action, drawdown, values):
    """Best effort: an audit_log row naming LAS's id. The request already exists in LAS, so a failure here is only
    logged, never turned into a failed submit."""
    try:
        conn = get_connection()
        try:
            cursor = conn.cursor()
            application_history.audit(cursor, str(drawdown.get("id") or ""), action, "customer", None, {
                "portal_id": vendor_id, "las_id": drawdown.get("id"), "status": drawdown.get("status"),
                "sanction_id": values.get("sanctionId") or drawdown.get("sanctionId"), "amount": values.get("amount"),
                "by": g.vendor.get("email"),
            }, entity_type=ENTITY)
            conn.commit()
            cursor.close()
        finally:
            conn.close()
    except Exception as err:  # noqa: BLE001 - see the docstring
        log.warning("DRAWDOWN_AUDIT_FAILED vendor=%s las_id=%s: %s", vendor_id, drawdown.get("id"), err)


# --- customer routes --------------------------------------------------------------------------------------------------

@bp.get("/vendors/me/drawdowns/options")
@auth.vendor_required(auth.STAGE_ACTIVE)
def drawdown_options():
    vendor_id = g.vendor["vendor_id"]
    try:
        options = _options(vendor_id)
    except LasUnavailable as err:
        log.warning("DRAWDOWN_OPTIONS_LAS_UNAVAILABLE vendor=%s: %s", vendor_id, err)
        return jsonify({**EMPTY_OPTIONS, "lasUnavailable": True}), 200
    return jsonify({**options, "lasUnavailable": False}), 200


@bp.get("/vendors/me/drawdowns")
@auth.vendor_required(auth.STAGE_ACTIVE)
def my_drawdowns():
    vendor_id = g.vendor["vendor_id"]
    try:
        response = customer_journey._las(LAS_PATH, params={"portalId": vendor_id})
        body = _body(response) if response.status_code == 200 else None
        items = body.get("drawdowns") if isinstance(body, dict) else None
        if not isinstance(items, list):
            raise LasUnavailable(f"LAS answered HTTP {response.status_code} ({response.headers.get('Content-Type', '')}) for its drawdowns")
    except LasUnavailable as err:
        log.warning("DRAWDOWNS_LAS_UNAVAILABLE vendor=%s: %s", vendor_id, err)
        return jsonify({"drawdowns": [], "lasUnavailable": True}), 200
    return jsonify({"drawdowns": [_drawdown(d) for d in items if isinstance(d, dict)], "lasUnavailable": False}), 200


def _send(vendor_id, method, path, values, refused, action, ok_status):
    """Pass the checked values to LAS and answer the customer as LAS answered."""
    try:
        send = customer_journey._las_post if method == "post" else customer_journey._las_put
        response = send(path, json={**values, "portalId": vendor_id})
    except LasUnavailable as err:
        log.warning("DRAWDOWN_LAS_UNAVAILABLE vendor=%s: %s", vendor_id, err)
        return jsonify({"error": SEND_FAILED}), 503
    body = _body(response)
    if response.status_code in (200, 201):
        drawdown = _drawdown(body["drawdown"]) if isinstance(body, dict) and isinstance(body.get("drawdown"), dict) else {}
        if not drawdown:
            log.warning("DRAWDOWN_LAS_ANSWER_UNREADABLE vendor=%s: LAS answered HTTP %s without the drawdown", vendor_id, response.status_code)
        _audit(vendor_id, action, drawdown, values)
        log.info("DRAWDOWN_%s vendor=%s las_id=%s", action.upper(), vendor_id, drawdown.get("id"))
        return jsonify({"drawdown": drawdown or None}), ok_status
    if response.status_code == 409 and (missing := las_refusals.details_missing(body)):
        log.info("DRAWDOWN_DETAILS_MISSING vendor=%s kind=%s", vendor_id, missing["details"]["kind"])  # a refusal, not a failure
        return jsonify(missing), 409
    if response.status_code in refused:
        said = body.get("error") if isinstance(body, dict) else None
        return jsonify({"error": said.strip() if isinstance(said, str) and said.strip() else refused[response.status_code]}), response.status_code
    log.warning("DRAWDOWN_LAS_FAILED vendor=%s: LAS answered HTTP %s: %s", vendor_id, response.status_code, response.text[:300])
    return jsonify({"error": SEND_FAILED}), 503


def _checked(vendor_id, new):
    """The request's values checked against LAS's current fields: (values, None) or (None, error response)."""
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return None, (jsonify({"error": "Request body must be JSON."}), 400)
    try:
        fields = _options(vendor_id)["fields"]
    except LasUnavailable as err:
        log.warning("DRAWDOWN_OPTIONS_LAS_UNAVAILABLE vendor=%s: %s", vendor_id, err)
        return None, (jsonify({"error": SEND_FAILED}), 503)
    try:
        return validate(fields, data, new=new), None
    except Invalid as err:
        return None, (jsonify({"error": str(err)}), 400)


@bp.post("/vendors/me/drawdowns")
@auth.vendor_required(auth.STAGE_ACTIVE)
@agreement_hold.write_guard
@agreement_hold.signed_guard
def submit_drawdown():
    vendor_id = g.vendor["vendor_id"]
    blocked = customer_readiness.guard(vendor_id, "bank")  # the Bank details come before a drawdown
    if blocked:
        return blocked
    values, failed = _checked(vendor_id, new=True)
    if failed:
        return failed
    return _send(vendor_id, "post", LAS_PATH, values, REFUSED, "submitted_to_las", 201)


@bp.put("/vendors/me/drawdowns/<drawdown_id>")
@auth.vendor_required(auth.STAGE_ACTIVE)
@agreement_hold.write_guard
@agreement_hold.signed_guard
def resubmit_drawdown(drawdown_id):
    vendor_id = g.vendor["vendor_id"]
    blocked = customer_readiness.guard(vendor_id, "bank")  # the Bank details come before a drawdown
    if blocked:
        return blocked
    if not _ID.match(drawdown_id):
        return jsonify({"error": REFUSED[404]}), 404
    values, failed = _checked(vendor_id, new=False)
    if failed:
        return failed
    return _send(vendor_id, "put", f"{LAS_PATH}/{drawdown_id}", values, REFUSED_PUT, "resubmitted_to_las", 200)
