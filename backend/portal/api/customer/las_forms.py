"""LAS's own New loan application and New drawdown forms in the portal (2026-11-16), served from SAP.

The customer fills in LAS's own forms (frontend/src/las: LAS's form code, copied as it is). Their API calls used to be relayed to LAS; they now
read SAP directly (SAP-SCHEMA-PLAN §17.3 #8) and the portal keeps none of it.

Customer routes (signed in, active):
    GET  /vendors/me/las/<path>          one of the lookups the forms call (ALLOWED), answered from SAP and kept in the SAP cache table T088
                                         (scope PICKLIST) for LOOKUP_SECONDS; the Customer list is this customer only
    GET  /vendors/me/las-drawdown-context   the drawdown form's workspace: this customer's approved sanctions, what each may still draw, their
                                         earlier drawdowns, the form's fields and choices, the customer record
    POST /vendors/me/las-sanctions       {"body": <the New loan application as its form submits it>} -> the application is written to SAP like
                                         a portal application (loan_applications.create_application) -> 201 {"application"}
A refusal from SAP (4xx) is passed on with its words and status; SAP unreachable -> 503.

FSDB (fsdb/rates, fsdb/tickers) holds market prices that only LAS reads: SAP has no copy, so those two lookups answer 503 (see
loan_applications.PRICES_UNAVAILABLE). PROVISIONAL: the SAP services behind the other lookups are assumptions (LOOKUPS), not read from live SAP.
"""
import json
import logging

from flask import Blueprint, g, jsonify, request

from portal.api.customer import drawdowns, loan_applications
from portal.core import auth
from portal.integrations import sap_client
from portal.services import agreement_hold, sap_core, sap_loans

log = logging.getLogger(__name__)

bp = Blueprint("las_forms", __name__)

LOOKUP_SECONDS = 600
# lookup path (as the forms call it) -> (service, entity set) in SAP; None = no source in SAP.
LOOKUPS = {
    "sap/company-codes": ("zfs_sd_lassanction", "LasCompanyCode"),
    "sap/business-partners": "customer",
    "sap/product-types": ("zfs_sd_lassanction", "LasProductType"),
    "sap/sanction-collateral-types": ("zfs_sd_lassanction", "LasCollateralType"),
    "sap/fee-flow-types": ("zapi_fs_las_web_t005_o4", "LasFeeFlowType"),
    "sap/collateral-master": ("zfs_sd_trmsecclass", "Stock"),
    "fsdb/rates": None,
    "fsdb/tickers": None,
}
ALLOWED = tuple(LOOKUPS)
LIST_UNAVAILABLE = "This list can't be loaded right now. Please try again in a little while."
CONTEXT_UNAVAILABLE = "Your sanctions can't be loaded right now. Please try again in a little while."
MAX_BODY = 200_000


def _unavailable(what, message, err):
    log.warning("LAS_FORMS_UNAVAILABLE %s vendor=%s: %s", what, g.vendor["vendor_id"], getattr(err, "code", err))
    return jsonify({"error": message}), 503


@bp.get("/vendors/me/las/<path:las_path>")
@auth.vendor_required(auth.STAGE_ACTIVE)
def las_lookup(las_path):
    if las_path not in LOOKUPS:
        return jsonify({"error": "Not found."}), 404
    source = LOOKUPS[las_path]
    if source is None:
        return _unavailable(las_path, LIST_UNAVAILABLE, "no source in SAP")
    try:
        if source == "customer":  # the Customer list: only this customer, never anyone else's
            me = sap_loans.customer(g.vendor["vendor_id"]) or {}
            return jsonify({"items": [{"businessPartner": me["business_partner"], "name": me.get("vendor_legal_name")}] if me.get("business_partner") else []}), 200
        key = f"PICK:{las_path}"
        items = sap_core.cache_get(key)
        if items is None:
            service, entity = source
            items, _ = sap_client.query(service, entity, binding=sap_loans._binding(service), top=2000)
            sap_core.cache_put(key, "PICKLIST", items, LOOKUP_SECONDS)
    except sap_client.SapError as err:
        return _unavailable(las_path, LIST_UNAVAILABLE, err)
    return jsonify({"items": items}), 200


@bp.get("/vendors/me/las-drawdown-context")
@auth.vendor_required(auth.STAGE_ACTIVE)
def las_drawdown_context():
    vendor_id = g.vendor["vendor_id"]
    try:
        options = drawdowns._options(vendor_id)
        me = sap_loans.customer(vendor_id) or {}
        earlier = [sap_loans.drawdown_item(r) for r in sap_loans.rows("drawdown", sap_loans.customer_filter("drawdown", me))] if me.get("business_partner") else []
    except sap_client.SapError as err:
        return _unavailable("drawdown-context", CONTEXT_UNAVAILABLE, err)
    return jsonify({**options, "drawdowns": earlier, "customer": {"businessPartner": me.get("business_partner"), "name": me.get("vendor_legal_name")}}), 200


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
    body, status = loan_applications.create_application(g.vendor["vendor_id"], form)
    return jsonify(body), status
