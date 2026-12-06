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

FSDB prices (fsdb/rates) are read live from FSDB by integrations/fsdb.py, for the collateral master's ISINs only; nothing is kept
(AGENTS.md). fsdb/tickers still answers 503 (see loan_applications.PRICES_UNAVAILABLE). The other lookups read the sources LAS itself reads (LOOKUPS: ZFS_LAS_SANC_2026_SRV company codes, ZFS_SD_TRMMASTER
product and flow types, ZFS_SD_TRMSECCLASS security classes), verified against live SAP 2026-11-30, and answer { "records": [...] } as the forms expect.
"""
import json
import logging

from flask import Blueprint, g, jsonify, request

from portal.api.customer import drawdowns, loan_applications
from portal.core import auth
from portal.integrations import fsdb, sap_client
from portal.services import agreement_hold, sap_core, sap_loans

log = logging.getLogger(__name__)

bp = Blueprint("las_forms", __name__)

LOOKUP_SECONDS = 600


# ---- The lookups, as the forms read them -----------------------------------------------------------------------------------------
# The forms are LAS's own code and read LAS's answers: { records: [...] } with LAS's field names (frontend/src/las/src/api/endpoints.js).
# Each reader below is LAS's own (server/integrations/sap/lookups.mjs, security-class.mjs, fees.mjs) on the same live SAP source. The
# entity names the first SAP migration guessed here (LasCompanyCode, LasProductType, LasCollateralType, LasFeeFlowType) do not exist in SAP:
# every one answered 404 and the New loan application form could not open (checked live 2026-11-30).
TRM_MASTER = "zfs_sd_trmmaster"        # ZFS_SD_TRMMASTER: TRM customising (product types, flow types)
TRM_SECCLASS = "zfs_sd_trmsecclass"    # ZFS_SD_TRMSECCLASS: security classes (stocks, investment certificates, bonds) with their T002 ISIN and LTV
LAS_SANC_V2 = "ZFS_LAS_SANC_2026_SRV"  # OData V2: companyCodeSet (the only SAP source of the company codes)
COLLATERAL_CATEGORIES = ("10", "20", "40")
SANCTION_COLLATERAL_CATEGORIES = ("10", "20")   # the loan application's Collateral type: stocks and mutual funds
COLLATERAL_STOCK_TYPES = ("23C",)
COLLATERAL_CREATE_TYPES = {"23B": "Mutual Fund", "23C": "Equity"}
PRODUCT_CATEGORY_SET = {10: "Stock", 20: "InvestmentCertificate", 40: "Bond"}
ENTITY_LABEL = {"Stock": "Stock", "InvestmentCertificate": "Investment certificate", "Bond": "Bond"}
T002_SETS = ("Bond", "InvestmentCertificate", "Stock")
T002_FILTER = "Status ne '2' and (Isin ne '' or Ltv gt 0)"   # live classes that have a T002 row (ISIN or LTV)
FEE_FLOW_TYPES = ("1901",)                                   # LAS's trmDealItem.defaults.FeeFlowTypes
FEE_CONTRACT_TYPE = "5"
_text = lambda value: str(value if value is not None else "").strip()  # noqa: E731



def _company_codes(_vendor_id):
    rows = sap_client.read_v2_set(LAS_SANC_V2, "companyCodeSet")
    return [{"code": _text(r.get("Companycode")), "name": _text(r.get("Companyname"))} for r in rows if _text(r.get("Companycode"))]


def _business_partners(vendor_id):
    """The Customer list holds only this customer (never anyone else's), as LAS's own portal option gives it."""
    me = sap_loans.customer(vendor_id) or {}
    if not me.get("business_partner"):
        return []
    return [{"partner": _text(me["business_partner"]), "name": _text(me.get("vendor_legal_name")), "customerType": _text(me.get("vendor_type"))}]


def _product_types(categories, keep=lambda p: True):
    flt = " or ".join(f"ProductCategory eq '{c}'" for c in categories)
    rows, _ = sap_client.query(TRM_MASTER, "ProductType", binding=sap_loans._binding(TRM_MASTER), filter=flt, top=2000)
    types = []
    for r in rows:
        code, entity_set = _text(r.get("ProductType")), PRODUCT_CATEGORY_SET.get(int(_text(r.get("ProductCategory")) or 0))
        if not code or not entity_set:
            continue
        item = {"code": code, "name": _text(r.get("ProductTypeName")), "category": r.get("ProductCategory"), "entitySet": entity_set,
                "entityLabel": ENTITY_LABEL[entity_set]}
        if code in COLLATERAL_CREATE_TYPES:
            item.update(label=COLLATERAL_CREATE_TYPES[code], creatable=True)
        if keep(item):
            types.append(item)
    return sorted(types, key=lambda p: p["code"])


def _collateral_types(_vendor_id):
    return _product_types(SANCTION_COLLATERAL_CATEGORIES)


def _all_product_types(_vendor_id):
    # A stock is offered only as 23C (as LAS's collateral list does); mutual funds and bonds as SAP has them.
    return _product_types(COLLATERAL_CATEGORIES, keep=lambda p: int(p["category"]) != 10 or p["code"] in COLLATERAL_STOCK_TYPES)


def _fee_flow_types(_vendor_id):
    rows, _ = sap_client.query(TRM_MASTER, "FlowType", binding=sap_loans._binding(TRM_MASTER), filter=f"ContractType eq '{FEE_CONTRACT_TYPE}'", top=2000)
    names = {_text(r.get("FlowType")): _text(r.get("FlowTypeName")) for r in rows}
    return [{"code": code, "name": names[code]} for code in FEE_FLOW_TYPES if code in names]


def _collateral_master(_vendor_id):
    """The securities a loan application may list: the classes with a T002 row (ISIN or LTV), as LAS's Collateral Master reads them."""
    records = []
    for entity_set in T002_SETS:
        rows, _ = sap_client.query(TRM_SECCLASS, entity_set, binding=sap_loans._binding(TRM_SECCLASS), filter=T002_FILTER, top=2000)
        for r in rows:
            isin, ltv = _text(r.get("Isin")), float(r.get("Ltv") or 0) or None
            if not isin and not ltv:
                continue
            records.append({
                "id": f"{entity_set}/{r.get('SecurityClass')}", "entitySet": entity_set, "entityLabel": ENTITY_LABEL[entity_set],
                "securityClass": r.get("SecurityClass"), "productCategory": r.get("ProductCategory"), "productType": r.get("ProductType"),
                "shortName": r.get("ShortName"), "longName": r.get("LongName"), "issuer": _text(r.get("Issuer")), "issuerName": "",
                "issueStart": r.get("IssueStart") or "", "nominalValue": r.get("NominalValue"), "currency": r.get("IssueCurrency"),
                "status": r.get("Status"), "isin": isin, "ltvPercent": ltv, "lendable": ltv is not None})
    return records


# lookup path (as the forms call it) -> reader(vendor_id) -> the list of records; None = no source in SAP.
LOOKUPS = {
    "sap/company-codes": _company_codes,
    "sap/business-partners": _business_partners,
    "sap/product-types": _all_product_types,
    "sap/sanction-collateral-types": _collateral_types,
    "sap/fee-flow-types": _fee_flow_types,
    "sap/collateral-master": _collateral_master,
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


def _fsdb_rates_answer():
    """The form's FSDB prices by ISIN (`isin`, optional `date`): the collateral master's securities only, live from FSDB (no cache here)."""
    isins = [i.strip().upper() for i in request.args.getlist("isin") if i.strip()]
    if not isins:
        return jsonify({"error": "Name the security by its ISIN."}), 400
    try:
        known = {_text(r.get("isin")).upper() for r in _collateral_master(g.vendor["vendor_id"])}
    except sap_client.SapError as err:
        return _unavailable("fsdb/rates", LIST_UNAVAILABLE, err)
    if any(i not in known for i in isins):
        return jsonify({"error": "Only the collateral master's securities can be priced here."}), 400
    try:
        return jsonify(fsdb.fsdb_rates(isins, as_of=request.args.get("date", ""))), 200
    except fsdb.FsdbError as err:
        log.warning("LAS_FORMS_UNAVAILABLE fsdb/rates vendor=%s: %s", g.vendor["vendor_id"], err)
        return jsonify({"error": loan_applications.PRICES_UNAVAILABLE}), 503


@bp.get("/vendors/me/las/<path:las_path>")
@auth.vendor_required(auth.STAGE_ACTIVE)
def las_lookup(las_path):
    if las_path not in LOOKUPS:
        return jsonify({"error": "Not found."}), 404
    if las_path == "fsdb/rates":
        return _fsdb_rates_answer()
    source = LOOKUPS[las_path]
    if source is None:
        return _unavailable(las_path, LIST_UNAVAILABLE, "no source in SAP")
    vendor_id = g.vendor["vendor_id"]
    try:
        if las_path == "sap/business-partners":  # the Customer list: this customer only, so never kept in the shared pick-list cache
            return jsonify({"records": source(vendor_id)}), 200
        # No "/" in the cache key: SAP's URI parser answers a syntax error for a key predicate holding one (checked live 2026-11-30), and
        # cache_get raises on it, which made every lookup a 503. A cache that cannot be read is skipped: the list is read from SAP.
        key = "PICK:" + las_path.replace("/", "_")
        try:
            records = sap_core.cache_get(key)
        except sap_client.SapError as err:
            log.warning("LOOKUP_CACHE_UNREADABLE %s: %s", las_path, err.code)
            records = None
        if records is None:
            records = source(vendor_id)
            sap_core.cache_put(key, "PICKLIST", records, LOOKUP_SECONDS)
    except sap_client.SapError as err:
        return _unavailable(las_path, LIST_UNAVAILABLE, err)
    return jsonify({"records": records}), 200


LENDING_PRODUCT = {"id": "LAS", "name": "Loans Against Securities"}
INTEREST_CALC = "3"      # LAS's default interest calculation method, ACT/365 (portal-drawdowns.mjs DEFAULTS.interestCalc)
SANCTIONED_STAGE = 40   # LAS's own number for a sanction whose facility exists (31-80 is "sanctioned"): the form lists only those as drawable


def _lines_of(sanction):
    """The sanction's collateral lines (T003) as the drawdown form shows them: the security, its quantity, one unit's value and the LTV, with the
    security's name and ISIN from the collateral master (the form falls back to the code when the master gives none)."""
    key = f"CompanyCode eq {sap_loans.q(sanction['companyCode'])} and SrNo eq {sap_loans.q(sanction['srNo'])}"
    lines = []
    for row in sap_loans.rows("sanction_line", key, top=50):
        security = _text(row.get("Security"))
        try:
            master = (sap_loans.rows("security", f"SecurityClass eq {sap_loans.q(security)}", top=1) or [{}])[0] if security else {}
        except sap_client.SapError:
            master = {}
        lines.append({"lineNo": _text(row.get("LineNum")), "securityClass": security, "securityId": security, "name": _text(master.get("ShortName")),
                      "isin": _text(master.get("Isin")), "productType": _text(master.get("ProductType")), "quantity": sap_loans._num(row.get("Quantity")),
                      "unitValue": sap_loans._num(row.get("CollateralValue")), "ltvPercent": sap_loans._num(row.get("LtvPct"))})
    return lines


def form_workspace(me, sanctions):
    """What LAS's own Request a drawdown form reads of the customer's workspace ({proposals, requests, products, customers, drawingPower}, LAS's
    portal-las-forms.mjs portalDrawdownFormContext), built from SAP: the customer's approved sanctions (a sanction without its number is not a
    facility yet), each with what it may still draw. Without this the form finds no sanction to draw on and says "This sanction cannot be drawn right
    now". A sanction holds no rate in SAP, so the maker's entry stands; the frequency starts at Monthly."""
    partner = _text(me.get("business_partner"))
    proposals, power = [], {}
    for s in sanctions:
        if not s.get("sanctionNo"):
            continue
        key = f"{s['companyCode']}/{s['srNo']}"
        proposals.append({
            "id": key, "companyCode": s["companyCode"], "productId": LENDING_PRODUCT["id"], "customerId": partner, "partner": partner,
            "partnerDesc": me.get("vendor_legal_name") or s.get("customerName") or "", "sanctionNo": s["sanctionNo"], "sanctionName": s["sanctionNo"],
            "startDate": _text(s.get("startDate"))[:10], "endDate": _text(s.get("endDate"))[:10], "rate": None, "frequency": "Monthly",
            "interestCalc": INTEREST_CALC, "sanction": s.get("maxLoanAmount"),
            "stage": SANCTIONED_STAGE, "returned": False, "currency": s.get("currency") or "INR", "loanType": "LAS", "requested": s.get("requestedAmount"),
            "collateralLines": _lines_of(s),
        })
        power[key] = s.get("available") or 0
    customers = [{"id": partner, "name": me.get("vendor_legal_name") or "", "customerCode": partner}] if proposals else []
    return {"proposals": proposals, "requests": [], "products": [LENDING_PRODUCT] if proposals else [], "customers": customers, "drawingPower": power}


@bp.get("/vendors/me/las-drawdown-context")
@auth.vendor_required(auth.STAGE_ACTIVE)
def las_drawdown_context():
    vendor_id = g.vendor["vendor_id"]
    try:
        options = drawdowns._options(vendor_id)
        me = sap_loans.customer(vendor_id) or {}
        # Each earlier drawdown with its SAP product type, so the form keeps a later drawdown on its sanction to the same product (2026-12-04).
        earlier = [{**sap_loans.drawdown_item(r), "productType": r.get("ProductType") or "", "companyCode": r.get("CompanyCode")}
                   for r in sap_loans.rows("drawdown", sap_loans.customer_filter("drawdown", me))] if me.get("business_partner") else []
        form = form_workspace(me, options["sanctions"])
    except sap_client.SapError as err:
        return _unavailable("drawdown-context", CONTEXT_UNAVAILABLE, err)
    return jsonify({**options, **form, "drawdowns": earlier, "customer": {"businessPartner": me.get("business_partner"), "name": me.get("vendor_legal_name")}}), 200


def _application_values(form):
    """LAS's New loan application, as its form submits it, in the keys loan_applications.validate reads.

    The form (frontend/src/las, LAS's own) names its values the way LAS does: startDate, penalCharges (the penal interest), collateralLines
    (each line carrying entitySet + securityClass, not a securityId), requested (the sanction amount) and purpose. Reading them under the
    portal's own names ("lines", "sanctionAmount", ...) found no collateral, so every application was refused with "Add at least one
    collateral." even with lines on screen. A body that already uses the portal's names is passed through unchanged."""
    if not isinstance(form, dict) or "lines" in form:
        return form
    lines = form.get("collateralLines")
    if isinstance(lines, list):
        lines = [
            {"productType": line.get("productType"), "securityId": line.get("securityClass") or line.get("securityId"), "quantity": line.get("quantity"),
             "collateralValue": line.get("collateralValue"), "ltvPercent": line.get("ltvPercent")}
            if isinstance(line, dict) else line
            for line in lines
        ]
    return {
        "startDate": form.get("startDate"),
        "lines": lines,
        "sanctionAmount": form.get("requested", form.get("sanctionAmount")),
        "penalInterest": form.get("penalCharges", form.get("penalInterest")),
        "remarks": form.get("purpose", form.get("remarks")),
    }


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
    body, status = loan_applications.create_application(g.vendor["vendor_id"], _application_values(form))
    return jsonify(body), status
