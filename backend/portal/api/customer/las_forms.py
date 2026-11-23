"""LAS's own New loan application and New drawdown forms in the portal (2026-11-16).

The customer fills in LAS's own forms (frontend/src/las: LAS's form code, copied as it is); their API calls
come here and go to LAS, which answers with its own handlers for this customer only
(LAS: controllers/customer-portal-las-forms.controller.mjs). The portal keeps none of it.

Customer routes (signed in, active):
    GET  /vendors/me/las/<path>          one of LAS's read APIs the forms call (ALLOWED, LAS's path under /api/), with the
                                         same query; LAS's answer and status as they are (the Customer list: this customer)
    GET  /vendors/me/las-drawdown-context   the drawdown form's workspace: this customer's approved sanctions, what each may
                                         still draw, their earlier drawdowns, products, the customer record
    POST /vendors/me/las-sanctions       {"body": <LAS's New loan application as its form submits it>} -> LAS runs its own
                                         proposalCreate for this customer (the customer fixed by LAS) and the application
                                         sits with LAS's maker, then its checker -> 201 {"application"}
LAS's 400 / 404 / 409 / 422 words are passed through with their status; LAS unreachable -> 503.

LAS is called server to server as customer_journey.py does (LAS_API_URL, X-Portal-Key = PORTAL_JOURNEY_KEY):
    GET  {LAS}/api/customer-portal/las/<path>?portalId=…   GET {LAS}/api/customer-portal/las-drawdown-context?portalId=
    POST {LAS}/api/customer-portal/sanctions {"portalId", "body"}
portalId is always the signed-in customer's vendor id, never taken from the request.
"""
import json
import logging

from flask import Blueprint, g, jsonify, request

from portal.services import agreement_hold, customer_readiness, las_refusals
from portal.core import auth
from portal.api.customer import customer_journey
from portal.api.customer.customer_journey import LasUnavailable

log = logging.getLogger(__name__)

bp = Blueprint("las_forms", __name__)

# LAS's read APIs the two forms call (src/las/src/api/endpoints.js), by their path under LAS's /api/. Nothing else is asked
# of LAS through here; LAS keeps the same list (customer-portal-las-forms.controller.mjs MIRRORED).
ALLOWED = (
    "sap/company-codes",
    "sap/business-partners",
    "sap/product-types",
    "sap/sanction-collateral-types",
    "sap/fee-flow-types",
    "sap/collateral-master",
    "fsdb/rates",
    "fsdb/tickers",
)
PASS_THROUGH = (400, 404, 409, 422)
LIST_UNAVAILABLE = "This list can't be loaded right now. Please try again in a little while."
CONTEXT_UNAVAILABLE = "Your sanctions can't be loaded right now. Please try again in a little while."
SEND_FAILED = "Your loan application could not be sent to LAS right now. Please try again in a little while."
MAX_BODY = 200_000


def _answer(response, fallback, ok=(200, 201)):
    """LAS's JSON answer as it is when it is one of `ok` or a refusal the customer may read; else None."""
    try:
        body = response.json()
    except ValueError:
        return None
    if response.status_code in ok and isinstance(body, dict):
        return jsonify(body), response.status_code
    if response.status_code == 409 and (missing := las_refusals.details_missing(body)):
        log.info("LAS_DETAILS_MISSING vendor=%s kind=%s", g.vendor["vendor_id"], missing["details"]["kind"])  # a refusal, not a failure
        return jsonify(missing), 409
    if response.status_code in PASS_THROUGH:
        message = body.get("error") if isinstance(body, dict) else None
        return jsonify({"error": message or fallback}), response.status_code
    return None


def _unavailable(what, message, err):
    log.warning("LAS_FORMS_UNAVAILABLE %s vendor=%s: %s", what, g.vendor["vendor_id"], err)
    return jsonify({"error": message}), 503


@bp.get("/vendors/me/las/<path:las_path>")
@auth.vendor_required(auth.STAGE_ACTIVE)
def las_lookup(las_path):
    if las_path not in ALLOWED:
        return jsonify({"error": "Not found."}), 404
    params = [(key, value) for key, value in request.args.items(multi=True) if key != "portalId"]
    params.append(("portalId", str(g.vendor["vendor_id"])))
    try:
        response = customer_journey._las(f"/las/{las_path}", params=params)
    except LasUnavailable as err:
        return _unavailable(las_path, LIST_UNAVAILABLE, err)
    answer = _answer(response, LIST_UNAVAILABLE, ok=(200,))
    return answer or _unavailable(las_path, LIST_UNAVAILABLE, f"LAS answered HTTP {response.status_code}")


@bp.get("/vendors/me/las-drawdown-context")
@auth.vendor_required(auth.STAGE_ACTIVE)
def las_drawdown_context():
    try:
        response = customer_journey._las("/las-drawdown-context", params={"portalId": g.vendor["vendor_id"]})
    except LasUnavailable as err:
        return _unavailable("drawdown-context", CONTEXT_UNAVAILABLE, err)
    answer = _answer(response, CONTEXT_UNAVAILABLE, ok=(200,))
    return answer or _unavailable("drawdown-context", CONTEXT_UNAVAILABLE, f"LAS answered HTTP {response.status_code}")


@bp.post("/vendors/me/las-sanctions")
@auth.vendor_required(auth.STAGE_ACTIVE)
@agreement_hold.write_guard
def las_sanction():
    data = request.get_json(silent=True)
    form = data.get("body") if isinstance(data, dict) else None
    if not isinstance(form, dict):
        return jsonify({"error": "The application is missing."}), 400
    if len(json.dumps(form, default=str)) > MAX_BODY:
        return jsonify({"error": "The application is too large."}), 400
    vendor_id = g.vendor["vendor_id"]
    blocked = customer_readiness.guard(vendor_id, "demat")  # the Demat details come before a loan application
    if blocked:
        return blocked
    try:
        response = customer_journey._las_post("/sanctions", json={"portalId": str(vendor_id), "body": form})
    except LasUnavailable as err:
        return _unavailable("sanction", SEND_FAILED, err)
    answer = _answer(response, "LAS could not accept this loan application. Please check the details and try again.", ok=(201,))
    if answer:
        if response.status_code == 201:
            log.info("LAS_SANCTION_SUBMITTED vendor=%s las=%s", vendor_id, (response.json().get("application") or {}).get("id"))
        return answer
    return _unavailable("sanction", SEND_FAILED, f"LAS answered HTTP {response.status_code}")
