"""Sanction closure: a customer asks, in the portal, for one of their sanctions to be closed (2026-11-21).

The portal keeps no closures of its own (no table): LAS / SAP is the record. The customer's request is shape-checked
here and passed to LAS, which decides whether the facility can be closed (it must be Active, have no closure already
open, and owe nothing in SAP) and puts the request with its maker, then its checker. The portal never closes anything
itself, and a request here is only a request: LAS's staff close the sanction. LAS's statuses are used everywhere:

    01 Pending Approval     with LAS's checker for approval
    02 In Progress          approved; LAS is carrying out the closure steps
    03 Rejected             LAS refused it; remark may say why; the customer may ask again
    04 Returned             LAS's checker pushed it back to LAS's maker (Returned to Maker): still open, nothing for the
                            customer to do
    05 Completed            the sanction is closed
(LAS's own closure codes in SAP; the portal reads them as they are.)

Customer routes (signed in, active):
    GET  /vendors/me/closures/options   each of the customer's sanctions with whether it can be closed now (canClose, and
                                        LAS's own words in reason when it cannot); LAS unreachable -> 200, empty,
                                        lasUnavailable true
    GET  /vendors/me/closures           all the customer's closure requests; LAS unreachable -> 200, empty, lasUnavailable true
    POST /vendors/me/closures           {sanctionId, remarks} -> 201 {"closure"}
On a POST, LAS's 404 / 409 words are passed through with their status; LAS unreachable -> 503.

LAS is called server to server as drawdowns.py does (LAS_API_URL, X-Portal-Key = PORTAL_JOURNEY_KEY):
    GET  {LAS}/api/customer-portal/closures/options?portalId=   GET {LAS}/api/customer-portal/closures?portalId=
    POST {LAS}/api/customer-portal/closures
portalId is always the signed-in customer's vendor id, never taken from the request.
"""
import logging
import re

from flask import Blueprint, g, jsonify, request

from portal.api import customer_journey
from portal.api.customer_journey import LasUnavailable
from portal.core import auth
from portal.core.db import get_connection
from portal.services import agreement_hold, application_history

log = logging.getLogger(__name__)

bp = Blueprint("loan_closures", __name__)

ENTITY = "closure_request"  # audit_log.entity_type only (entity_id = LAS's id); the portal has no closure table
LAS_PATH = "/closures"
MAX_REMARKS = 200  # LAS's maker reference (ZinitRemarks) holds 200 characters
_ID = re.compile(r"^[\w./-]{1,64}$")
STATUS_TEXT = {"01": "Pending Approval", "02": "In Progress", "03": "Rejected", "04": "Under Review", "05": "Completed"}
SEND_FAILED = "Your closure request could not be sent to LAS right now. Please try again in a little while."
# Used only when LAS refuses without words of its own.
REFUSED = {
    404: "We couldn't find that sanction.",
    409: "This sanction can't be closed right now. LAS needs it to be active, with nothing owed and no closure already open.",
}


class Invalid(ValueError):
    """A customer value that cannot be accepted; the message is shown to the customer."""


def validate(data):
    """{sanctionId, sanctionNo?, remarks} from the request body, or Invalid. sanctionNo helps LAS find the facility."""
    sanction_id = str(data.get("sanctionId") or "").strip()
    if not sanction_id or not _ID.match(sanction_id):
        raise Invalid("Choose the sanction you want to close.")
    sanction_no = str(data.get("sanctionNo") or "").strip()
    if sanction_no and not _ID.match(sanction_no):
        raise Invalid("Choose the sanction you want to close.")
    # One line, no control characters: LAS keeps it as the maker's reference (a single 200-character field).
    remarks = re.sub(r"\s+", " ", re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", "", str(data.get("remarks") or ""))).strip()
    if len(remarks) < 3:
        raise Invalid("Tell us briefly why you want to close this sanction (at least 3 characters).")
    if len(remarks) > MAX_REMARKS:
        raise Invalid(f"Keep the reason to {MAX_REMARKS} characters or fewer.")
    return {"sanctionId": sanction_id, **({"sanctionNo": sanction_no} if sanction_no else {}), "remarks": remarks}


def _closure(item):
    """One LAS closure as the customer reads it: LAS's fields as they are, the status as LAS's two-digit code."""
    status = str(item.get("status") or "").strip()
    status = status.zfill(2) if status.isdigit() else status
    return {**item, "status": status, "statusText": STATUS_TEXT.get(status) or item.get("statusText") or ""}


def _body(response):
    try:
        return response.json()
    except ValueError:
        return None


def _audit(vendor_id, closure, values):
    """Best effort: an audit_log row naming LAS's id. The request already exists in LAS, so a failure here is only logged."""
    try:
        conn = get_connection()
        try:
            cursor = conn.cursor()
            application_history.audit(cursor, str(closure.get("id") or ""), "submitted_to_las", "customer", None, {
                "portal_id": vendor_id, "las_id": closure.get("id"), "status": closure.get("status"),
                "sanction_id": values.get("sanctionId") or closure.get("sanctionId"), "by": g.vendor.get("email"),
            }, entity_type=ENTITY)
            conn.commit()
            cursor.close()
        finally:
            conn.close()
    except Exception as err:  # noqa: BLE001 - see the docstring
        log.warning("CLOSURE_AUDIT_FAILED vendor=%s las_id=%s: %s", vendor_id, closure.get("id"), err)


@bp.get("/vendors/me/closures/options")
@auth.vendor_required(auth.STAGE_ACTIVE)
def closure_options():
    vendor_id = g.vendor["vendor_id"]
    try:
        response = customer_journey._las(f"{LAS_PATH}/options", params={"portalId": vendor_id})
        body = _body(response) if response.status_code == 200 else None
        sanctions = body.get("sanctions") if isinstance(body, dict) else None
        if not isinstance(sanctions, list):
            raise LasUnavailable(f"LAS answered HTTP {response.status_code} ({response.headers.get('Content-Type', '')}) for closure options")
    except LasUnavailable as err:
        log.warning("CLOSURE_OPTIONS_LAS_UNAVAILABLE vendor=%s: %s", vendor_id, err)
        return jsonify({"sanctions": [], "lasUnavailable": True}), 200
    return jsonify({"sanctions": [s for s in sanctions if isinstance(s, dict)], "lasUnavailable": False}), 200


@bp.get("/vendors/me/closures")
@auth.vendor_required(auth.STAGE_ACTIVE)
def my_closures():
    vendor_id = g.vendor["vendor_id"]
    try:
        response = customer_journey._las(LAS_PATH, params={"portalId": vendor_id})
        body = _body(response) if response.status_code == 200 else None
        items = body.get("closures") if isinstance(body, dict) else None
        if not isinstance(items, list):
            raise LasUnavailable(f"LAS answered HTTP {response.status_code} ({response.headers.get('Content-Type', '')}) for its closures")
    except LasUnavailable as err:
        log.warning("CLOSURES_LAS_UNAVAILABLE vendor=%s: %s", vendor_id, err)
        return jsonify({"closures": [], "lasUnavailable": True}), 200
    return jsonify({"closures": [_closure(c) for c in items if isinstance(c, dict)], "lasUnavailable": False}), 200


@bp.post("/vendors/me/closures")
@auth.vendor_required(auth.STAGE_ACTIVE)
@agreement_hold.write_guard
@agreement_hold.signed_guard
def request_closure():
    vendor_id = g.vendor["vendor_id"]
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify({"error": "Request body must be JSON."}), 400
    try:
        values = validate(data)
    except Invalid as err:
        return jsonify({"error": str(err)}), 400
    try:
        response = customer_journey._las_post(LAS_PATH, json={**values, "portalId": vendor_id})
    except LasUnavailable as err:
        log.warning("CLOSURE_LAS_UNAVAILABLE vendor=%s: %s", vendor_id, err)
        return jsonify({"error": SEND_FAILED}), 503
    body = _body(response)
    if response.status_code in (200, 201):
        closure = _closure(body["closure"]) if isinstance(body, dict) and isinstance(body.get("closure"), dict) else {}
        if not closure:
            log.warning("CLOSURE_LAS_ANSWER_UNREADABLE vendor=%s: LAS answered HTTP %s without the closure", vendor_id, response.status_code)
        _audit(vendor_id, closure, values)
        log.info("CLOSURE_REQUESTED vendor=%s las_id=%s sanction=%s", vendor_id, closure.get("id"), values["sanctionId"])
        return jsonify({"closure": closure or None}), 201
    if response.status_code in REFUSED:
        said = body.get("error") if isinstance(body, dict) else None
        return jsonify({"error": said.strip() if isinstance(said, str) and said.strip() else REFUSED[response.status_code]}), response.status_code
    log.warning("CLOSURE_LAS_FAILED vendor=%s: LAS answered HTTP %s: %s", vendor_id, response.status_code, response.text[:300])
    return jsonify({"error": SEND_FAILED}), 503
