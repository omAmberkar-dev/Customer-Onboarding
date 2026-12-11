"""Loan applications a customer sends from the portal (2026-11-16).

The portal keeps no loan applications of its own: SAP is the record. The customer's application is checked here and written to T001
(entity LasSanction) with Status 01 = Pending, which is LAS's maker stage, with its collateral lines, and the portal link PortalCustomerId;
LAS's own maker / checker workflow decides it, and SAP writes the history and the loan_application.submitted event in the same step. LAS's
statuses are used everywhere:

    01 Pending     with LAS's maker / checker
    02 Approved    sanctionNo names the sanction
    03 Rejected    decisionRemark may say why; the customer can apply again
    04 Reversed    returned to LAS's own maker, who corrects it; shown to the customer as "Correction Required"

An application returned to the CUSTOMER carries its return round (T024, items T025): `pushback` {status, round, remarks, items}; the customer
corrects the flagged fields (a plain PATCH of T001, which SAP's return guard validates) and resubmits (PUT).

Customer routes (signed in, active):
    GET  /vendors/me/loan-applications   {"applications": [...], "lasUnavailable": bool}; SAP unreachable -> 200, empty list
    POST /vendors/me/loan-applications   checked here, then written to SAP -> 201 {"application": {...}}; a 4xx from SAP passes through
    PUT  /vendors/me/loan-applications/<key>   the corrections to a returned application -> 200
    GET  /vendors/me/loan-applications/form   the "New loan application" form data: the collateral master's securities with their LTV,
                                         the collateral types, defaults; SAP unreachable -> 200 {"lasUnavailable": true}
    GET  /vendors/me/fsdb/rates         FSDB's per-unit prices. They live in FSDB, which only LAS reads; SAP has no copy, so this answers 503
                                         until the prices are available in SAP (see PRICES_UNAVAILABLE).

PROVISIONAL: the T001/T003 property names, the form's lookups (sap_loans.SERVICES security / collateral_type), the company code (SAP_COMPANY_CODE,
else the code of the customer's earlier sanctions) and the T024/T025 entities are assumptions until the SAP services are built.
"""
import calendar
import logging
import os
import re
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation

from flask import Blueprint, g, jsonify, request

from portal.core import auth
from portal.integrations import sap_client
from portal.services import agreement_hold, customer_readiness, rejections, sap_core, sap_loans

log = logging.getLogger(__name__)

bp = Blueprint("loan_applications", __name__)

OBJ_TYPE = "LOAN_APP"  # T030 / T024 ObjType
MAX_AMOUNT = Decimal("10000000000000")  # LAS's own cap (1e13)
MAX_PENAL = Decimal("50")  # LAS: "Cannot be more than 50%."
DEFAULT_PENAL = Decimal("18")  # LAS's own default (DEFAULT_PENAL_INTEREST): the lender sets it, the customer never types it
MAX_LINES = 50
_ISIN = re.compile(r"^[A-Z]{2}[A-Z0-9]{9}[0-9]$")
_QUANTITY = re.compile(r"^\d+(\.\d{1,3})?$")  # up to 3 decimals (mutual fund units)
_DAY = re.compile(r"^\d{4}-\d{2}-\d{2}$")
PRICES_UNAVAILABLE = "Prices can't be read right now. Please try again in a little while."
# SAP's status -> what the customer reads (statusText). 04 is LAS's "Reversed": back with LAS's own maker.
STATUS_TEXT = {"01": "Pending", "02": "Approved", "03": "Rejected", "04": "Correction Required"}
SEND_FAILED = "Your application could not be sent right now. Please try again in a little while."
NOT_SET_UP = "Your loan account is still being set up. Please try again later."


class Invalid(ValueError):
    """A customer value that cannot be accepted; the message is shown to the customer."""


# --- values -----------------------------------------------------------------------------------------------------------

def _text(data, key, label, low, high, required=True):
    value = data.get(key)
    value = re.sub(r"\s+", " ", value).strip() if isinstance(value, str) else ""
    if not value:
        if required:
            raise Invalid(f"{label} is required.")
        return None
    if not low <= len(value) <= high:
        raise Invalid(f"{label} must be between {low} and {high} characters.")
    return value


def _number(value):
    """A number as JSON or as plain digits ("2000000", "20,00,000"); None when it is not one."""
    if isinstance(value, bool) or value is None:
        return None
    try:
        number = Decimal(str(value).replace(",", "").strip())
    except (InvalidOperation, AttributeError):
        return None
    return number if number.is_finite() else None


def _sanction_amount(value):
    if value in (None, ""):
        raise Invalid("Sanction Amount (₹): Required.")
    amount = _number(value)
    if amount is None:
        raise Invalid("Sanction Amount (₹): Enter an amount such as 2000000 or 20,00,000.")
    if amount < 1:
        raise Invalid("Sanction Amount (₹): Must be at least 1.")
    if amount > MAX_AMOUNT:
        raise Invalid("Sanction Amount (₹): The amount is too large.")
    if amount != amount.quantize(Decimal("0.01")):
        raise Invalid("Sanction Amount (₹): Amounts can have at most two decimal places (paise).")
    return amount.quantize(Decimal("0.01"))


def _penal_interest(value):
    if value in (None, ""):
        return DEFAULT_PENAL  # optional: the form shows it as the lender's and sends nothing
    rate = _number(value.strip().rstrip("%").strip() if isinstance(value, str) else value)
    if rate is None or rate < 0:
        raise Invalid("Penal interest (%): Enter a percentage such as 50 or 50%.")
    if rate > MAX_PENAL:
        raise Invalid("Penal interest (%): Cannot be more than 50%.")
    return rate


def _start_date(value):
    if value in (None, ""):
        raise Invalid("Start date: Required.")
    if not isinstance(value, str) or not _DAY.match(value.strip()):
        raise Invalid("Start date: Enter the start date as a date.")
    try:
        return date.fromisoformat(value.strip())
    except ValueError:
        raise Invalid("Start date: Enter the start date as a date.") from None


def _key(item, name, high):
    value = item.get(name)
    if isinstance(value, int) and not isinstance(value, bool):
        value = str(value)
    value = value.strip() if isinstance(value, str) else ""
    return value if 0 < len(value) <= high else ""


def _lines(items):
    """The collateral lines as the form checks them, in the form's words."""
    if not isinstance(items, list) or not items:
        raise Invalid("Add at least one collateral.")
    if len(items) > MAX_LINES:
        raise Invalid(f"You can add at most {MAX_LINES} collaterals.")
    lines, seen = [], set()
    for index, item in enumerate(items, start=1):
        n = f"Line {index}: "
        item = item if isinstance(item, dict) else {}
        product_type = _key(item, "productType", 10)
        if not product_type:
            raise Invalid(n + "select a collateral type.")
        security = _key(item, "securityId", 120)
        if not security:
            raise Invalid(n + "select a security.")
        raw = item.get("quantity")
        text = "" if raw is None or isinstance(raw, bool) else str(raw).strip()
        quantity = _number(text) if _QUANTITY.match(text) else None
        if quantity is None or quantity <= 0 or quantity > Decimal("1000000000000"):
            raise Invalid(n + "enter a quantity above zero (up to 3 decimals).")
        if security in seen:
            raise Invalid(n + "this security is already listed.")
        seen.add(security)
        value, ltv = _number(item.get("collateralValue")), _number(item.get("ltvPercent"))
        lines.append({"productType": product_type, "securityId": security,
                      "quantity": int(quantity) if quantity == quantity.to_integral_value() else float(quantity),
                      # The live price the form valued the line at and the security's LTV (LAS checks and values the lines again).
                      "collateralValue": float(value) if value is not None and value > 0 else None,
                      "ltvPercent": float(ltv) if ltv is not None and 0 < ltv <= 100 else None})
    return lines


def validate(data):
    """The application's values from the customer's form, or Invalid. LAS checks them again and values the lines."""
    if not isinstance(data, dict):
        raise Invalid("Request body must be JSON.")
    return {
        "start_date": _start_date(data.get("startDate")),
        "lines": _lines(data.get("lines")),
        "sanction_amount": _sanction_amount(data.get("sanctionAmount")),
        "penal_interest": _penal_interest(data.get("penalInterest")),
        "remarks": _text(data, "remarks", "Remarks", 1, 1000, required=False),
    }


def _application(row, pushback=None):
    """One T001 application as the customer reads it (statusText in the portal's words)."""
    app = sap_loans.sanction_item(row)
    app["statusText"] = STATUS_TEXT.get(app["status"], "")
    app["pushback"] = pushback
    if pushback:
        app["statusText"] = pushback["status"]
    return app


# The company code for a customer with no sanction yet. 9990 is the code every T001 row on Dev carries; it is the default in code so a missing
# SAP_COMPANY_CODE can never write a blank company code (a blank one was stored on 2026-12-07 when the setting was absent).
DEFAULT_COMPANY_CODE = os.getenv("SAP_COMPANY_CODE", "").strip() or "9990"


def _company_code(customer, existing):
    """The company code the application is written under: the one its existing rows carry (the sanction's), else the default."""
    return next((r.get("CompanyCode") for r in existing if r.get("CompanyCode")), DEFAULT_COMPANY_CODE)


DEFAULT_TENURE_MONTHS = 36  # the facility runs 36 months from its start date unless LAS's maker sets another end date


def default_end_date(start):
    """The last day of a 36-month facility starting on `start`: the same day 36 months later, less a day (1 Dec 2026 -> 30 Nov 2029, as LAS's
    maker sets it on 9990-10000299). A start on the 29th-31st lands on the last day of a shorter month."""
    month = start.month - 1 + DEFAULT_TENURE_MONTHS
    year, month = start.year + month // 12, month % 12 + 1
    later = date(year, month, min(start.day, calendar.monthrange(year, month)[1]))
    return later - timedelta(days=1)


def _currency(customer):
    """The application's currency is the customer's own, from the customer master (T009 Currency); INR only when the record has none."""
    return str(customer.get("currency") or "").strip().upper() or "INR"


def sap_body(customer, values, company_code):
    """The T001 row (LasSanction) with its T003 collateral lines (navigation _Collateral) for a checked application.

    Written to the shape ZFS_SD_LASSANCTION's $metadata gives (read live 2026-12-01): T001 has no PortalCustomerId (the customer is the
    business partner in CustomerCode) and the lines hang under `_Collateral` with Security, Quantity, CollateralValue and LtvPct only (no
    ProductType, no `CollateralLines`). The earlier body used those names, so SAP refused every application. LoanType is LAS, as the
    applications LAS's own maker creates; the customer type is SAP's upper-case word."""
    currency = _currency(customer)
    lines, total_value, total_max = [], Decimal("0"), Decimal("0")
    for l in values["lines"]:
        line = {"Security": l["securityId"], "Quantity": float(l["quantity"])}
        if l.get("collateralValue") is not None:
            # An amount goes with its currency (SAP: "Together with property 'CollateralValue' also property 'Currency' needs to be provided").
            line["CollateralValue"], line["Currency"] = float(l["collateralValue"]), currency
        if l.get("ltvPercent") is not None:
            line["LtvPct"] = float(l["ltvPercent"])
        if l.get("collateralValue") is not None and l.get("ltvPercent") is not None:
            # The line's maximum loan: quantity x unit value x LTV / 100. SAP stores 0 when it is not sent, and then LAS's maker cannot send the
            # application to the checker (its maximum loan is below the amount asked for). The unit value is what T003 holds as CollateralValue.
            worth = Decimal(str(l["quantity"])) * Decimal(str(l["collateralValue"]))
            maximum = (worth * Decimal(str(l["ltvPercent"])) / 100).quantize(Decimal("0.01"))
            line["MaxLoanAmount"] = float(maximum)
            total_value, total_max = total_value + worth, total_max + maximum
        lines.append(line)
    # The same shape LAS's own create sends (server/integrations/sap/loan-sanction.mjs buildLasSanctionPayload): CustomerCode in SAP's
    # 10-character ALPHA form, the header's collateral fields always present (blank or 0 when there is no collateral), and no Remark: LAS
    # sends a remark only where SAP exposes a field for it (RemarksProperty), and the customer's words are kept on the origin record.
    total_value_out = float(total_value.quantize(Decimal("0.01"))) if total_value > 0 else 0
    total_max_out = float(total_max) if total_max > 0 else 0
    ltv_out = float((total_max / total_value * 100).quantize(Decimal("0.01"))) if total_value > 0 else 0
    body = {
        "CompanyCode": company_code, "Status": "01",
        "ProposalDate": date.today().isoformat(),
        "CustomerCode": alpha_partner(customer["business_partner"]), "CustomerName": customer.get("vendor_legal_name") or "",
        "CustomerType": str(customer.get("vendor_type") or "").upper(),
        "PenalInterest": float(values["penal_interest"]), "LoanType": "LAS",
        "RequestedAmount": float(values["sanction_amount"]),
        "StartDate": values["start_date"].isoformat(), "EndDate": default_end_date(values["start_date"]).isoformat(),
        "CollateralType": "", "Security": "", "Quantity": 0, "Currency": currency,
        "CollateralValue": total_value_out, "LtvPct": ltv_out, "MaxLoanAmount": total_max_out,
        "SanctionNo": "",
        "_Collateral": lines,
    }
    return body


def alpha_partner(partner):
    """A numeric business partner in SAP's ALPHA form (10 characters, zero-padded), as LAS sends it; any other value as it is."""
    text = str(partner or "").strip()
    return text.zfill(10) if text.isdigit() else text


def _audit(action, application_id, detail):
    """Best effort: a history row naming SAP's id. The application already exists in SAP, so a failure here is only logged."""
    try:
        sap_core.audit(OBJ_TYPE, application_id, action, actor_role="customer", after=detail)
    except sap_client.SapError as err:
        log.warning("LOAN_APPLICATION_AUDIT_FAILED vendor=%s id=%s: %s", g.vendor["vendor_id"], application_id, err.code)


# --- returns (T024 round, T025 items) --------------------------------------------------------------------------------------

def open_return(application_id):
    """The open return to the customer of one application as {status, round, entityRound, remarks, whole, items}, or None. The round and its items
    are one read: T025 is the round's child composition (SAP, 2026-11-27). The round is keyed as LAS writes it (rejections.return_key)."""
    round_ = rejections.open_round(OBJ_TYPE, rejections.return_key(application_id))
    return rejections.pushback_view(round_) if round_ else None


def open_returns(application_ids):
    """{application id: pushback} for the applications that have an open round with the customer: one read for all of them."""
    found = rejections.open_rounds(OBJ_TYPE, [rejections.return_key(i) for i in application_ids])
    return {i: rejections.pushback_view(found[rejections.return_key(i)]) for i in application_ids if rejections.return_key(i) in found}


# --- customer routes --------------------------------------------------------------------------------------------------

def _own_rows(customer):
    return sap_loans.rows("sanction", sap_loans.customer_filter("sanction", customer), orderby="ProposalDate desc") if customer.get("business_partner") else []


def _purpose(row):
    """The purpose of loan as the customer gave it: T050's Remarks (the portal's own loan request) first, then T001's Remark where an
    application kept it there. T001's Remark is also the decision remark for a rejection, so it is only used when T050 has no purpose."""
    company, serial = row.get("CompanyCode"), row.get("SrNo")
    if company and serial:
        origin = sap_loans.rows("origin", f"CompanyCode eq {sap_loans.q(company)} and SrNo eq {sap_loans.q(serial)}", top=1)
        if origin and (origin[0].get("Remarks") or "").strip():
            return origin[0]["Remarks"].strip()
    return (row.get("Remark") or "").strip()


@bp.get("/vendors/me/loan-applications")
@auth.vendor_required(auth.STAGE_ACTIVE)
def my_applications():
    vendor_id = g.vendor["vendor_id"]
    try:
        customer = sap_loans.customer(vendor_id) or {}
        own = _own_rows(customer)
        # Any application with an open round with the customer is "returned", whatever its own status says (LAS moves that itself).
        pushbacks = open_returns([sap_loans.sanction_item(row)["id"] for row in own])
        apps = [{**_application(row, pushbacks.get(sap_loans.sanction_item(row)["id"])), "purpose": _purpose(row)} for row in own]
    except sap_client.SapError as err:
        # The page still renders; it says SAP can't be reached.
        log.warning("LOAN_APPLICATIONS_SAP_UNAVAILABLE vendor=%s: %s", vendor_id, err.code)
        return jsonify({"applications": [], "lasUnavailable": True}), 200
    return jsonify({"applications": apps, "lasUnavailable": False}), 200


@bp.get("/vendors/me/loan-applications/form")
@auth.vendor_required(auth.STAGE_ACTIVE)
def application_form():
    """The "New loan application" form data for the signed-in customer: the collateral master's securities and the collateral types."""
    vendor_id = g.vendor["vendor_id"]
    try:
        customer = sap_loans.customer(vendor_id) or {}
        if not customer.get("business_partner"):
            return jsonify({"error": NOT_SET_UP}), 422
        securities = sap_core.cache_get("PICK:security")
        if securities is None:
            securities = [{"securityId": r.get("SecurityClass") or r.get("ClassId"), "name": r.get("Name") or r.get("Description"),
                           "isin": r.get("Isin"), "ltv": r.get("Ltv"), "productType": r.get("ProductType")}
                          for r in sap_loans.rows("security", "Status ne '2'", top=2000)]
            sap_core.cache_put("PICK:security", "PICKLIST", securities, 600)
        types = sap_core.cache_get("PICK:collateral_type")
        if types is None:
            types = [{"value": r.get("ProductType") or r.get("Code"), "label": r.get("Description") or r.get("Name")} for r in sap_loans.rows("collateral_type", None, top=200)]
            sap_core.cache_put("PICK:collateral_type", "PICKLIST", types, 600)
    except sap_client.SapError as err:
        log.warning("LOAN_APPLICATION_FORM_SAP_UNAVAILABLE vendor=%s: %s", vendor_id, err.code)
        return jsonify({"lasUnavailable": True}), 200
    return jsonify({"securities": securities, "collateralTypes": types, "customer": {"name": customer.get("vendor_legal_name"), "no": customer["business_partner"]},
                    "defaults": {"penalInterest": None}, "lasUnavailable": False}), 200


@bp.get("/vendors/me/fsdb/rates")
@auth.vendor_required(auth.STAGE_ACTIVE)
def fsdb_rates():
    """FSDB's prices are not in SAP and the portal reads nothing but SAP, so there is no source for them yet."""
    log.warning("FSDB_RATES_NO_SOURCE vendor=%s: the prices live in FSDB, which only LAS reads", g.vendor["vendor_id"])
    return jsonify({"error": PRICES_UNAVAILABLE, "lasUnavailable": True}), 503


def _bad(err):
    return jsonify({"error": str(err)}), 400


def _submitted_stamp(value):
    """SubmittedAt is an Edm.DateTimeOffset in SAP (T050, $metadata 2026-12-01): a full timestamp. A bare date (the repair path passes the
    application's ProposalDate, "2026-12-01") is refused as "does not represent a valid date/time", so it is read as midnight UTC of that day."""
    text = str(value or "").strip()
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", text):
        return f"{text}T00:00:00Z"
    if text:
        return text
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def origin_rows(customer, values, company, serial, submitted_at=None):
    """The T050 loan-request row and its T051 collateral rows for a checked application, under the T001 key (company_code + sr_no). The form has
    no purpose, tenure or form of financing, so those T050 fields are not sent."""
    # Decimals go as JSON numbers: SAP's V4 JSON parser refuses them as strings ("CX_SXML_PARSE_ERROR: Error while parsing an XML stream",
    # live 2026-12-01; the same header with numbers was accepted).
    head = {
        "CompanyCode": company, "SrNo": serial, "CustomerId": str(customer["vendor_id"]),
        "SubmittedAt": _submitted_stamp(submitted_at), "RequestedAmount": float(values["sanction_amount"]),
        "Currency": _currency(customer), "StartDateCust": values["start_date"].isoformat(), "PenalInterestCust": float(values["penal_interest"]),
        "Remarks": values.get("remarks") or "", "Purpose": values.get("remarks") or "",
    }
    lines = []
    for number, line in enumerate(values["lines"], start=1):
        row = {"CompanyCode": company, "SrNo": serial, "LineNo": f"{number:03d}", "SecurityId": line["securityId"], "Quantity": float(line["quantity"])}
        if line.get("productType"):  # T003 has no product type, so a repaired line may have none: it is left out, not sent as null
            row["ProductType"] = line["productType"]
        lines.append(row)
    return head, lines


def write_origin(customer, values, company, serial, submitted_at=None):
    """POST the T050 row and then its T051 lines, with the SAME key as the T001 row just created (LAS Central's screens and the correction
    flow read T050). Raises sap_client.SapError; the T001 row is never deleted, repair_origin completes a half-written one."""
    head, lines = origin_rows(customer, values, company, serial, submitted_at)
    sap_loans.post("origin", head)
    for line in lines:
        sap_loans.post("origin_line", line)


def _values_of_sanction(row, line_rows):
    """The checked-values dict (as validate returns it) rebuilt from a T001 row and its T003 lines, to complete an origin write that failed."""
    def number(value):
        try:
            return Decimal(str(value))
        except (InvalidOperation, TypeError):
            return Decimal("0")
    day = str(row.get("StartDate") or "")[:10]
    return {
        "start_date": date.fromisoformat(day) if _DAY.match(day) else date.today(), "sanction_amount": number(row.get("RequestedAmount")),
        "penal_interest": number(row.get("PenalInterest")), "remarks": row.get("Remark") or "",
        "lines": [{"productType": r.get("ProductType"), "securityId": r.get("Security"), "quantity": number(r.get("Quantity"))} for r in line_rows],
    }


def repair_origin(customer, row):
    """Complete the T050/T051 rows of a pending application whose origin write failed earlier (no T050 row for its key): the data is read back
    from T001/T003, so nothing has to be remembered. True when a repair was written, False when the origin was already there."""
    company, serial = row.get("CompanyCode"), row.get("SrNo")
    if not company or not serial:
        return False
    key = f"CompanyCode eq {sap_loans.q(company)} and SrNo eq {sap_loans.q(serial)}"
    has_head = bool(sap_loans.rows("origin", key, top=1))
    if has_head and sap_loans.rows("origin_line", key, top=1):
        return False
    lines = sap_loans.rows("sanction_line", key, top=MAX_LINES)
    values = _values_of_sanction(row, lines)
    if has_head:  # the T050 header was written but its T051 lines were not: only the lines are missing
        for line in origin_rows(customer, values, company, serial)[1]:
            sap_loans.post("origin_line", line)
    else:
        write_origin(customer, values, company, serial, submitted_at=str(row.get("ProposalDate") or "") or None)
    log.info("LOAN_APPLICATION_ORIGIN_REPAIRED vendor=%s id=%s-%s", customer.get("vendor_id"), company, serial)
    return True


def create_application(vendor_id, data):
    """Check and write a new application: (body, status). Shared by this module's route and LAS's own New loan application form (las_forms.py)."""
    try:
        values = validate(data)
    except Invalid as err:
        return {"error": str(err)}, 400
    blocked = customer_readiness.guard(vendor_id, "demat")  # the Demat details must be on record before a loan application
    if blocked:
        return blocked[0].get_json(), blocked[1]
    try:
        customer = sap_loans.customer(vendor_id) or {}
        if not customer.get("business_partner"):
            return {"error": NOT_SET_UP}, 422
        existing = _own_rows(customer)
        # A new application is allowed while others are Pending (the customer's own rule, 2026-11-26; the screen already allows it). Any
        # pending application whose T050 write failed earlier is completed first, best effort: it must not stop the new one.
        for row in (r for r in existing if sap_loans.sanction_item(r)["status"] == "01"):
            try:
                repair_origin(customer, row)
            except sap_client.SapError as err:
                log.warning("LOAN_APPLICATION_ORIGIN_REPAIR_FAILED vendor=%s id=%s-%s: %s", vendor_id, row.get("CompanyCode"), row.get("SrNo"), err.code)
        company = _company_code(customer, existing)
        body = sap_body(customer, values, company)
        log.info("LOAN_APPLICATION_BODY vendor=%s requested=%s max=%s value=%s ltv=%s currency=%s lines=%s", vendor_id, body["RequestedAmount"], body.get("MaxLoanAmount"),
                 body.get("CollateralValue"), body.get("LtvPct"), body["Currency"], body["_Collateral"])
        created = sap_loans.post("sanction", body)
        created_key = (created.get("CompanyCode") or company, created.get("SrNo")) if isinstance(created, dict) else (company, None)
        if created_key[1]:
            try:
                write_origin(customer, values, *created_key)
            except sap_client.SapError as err:
                # T001 exists and stays: the customer's next try completes the origin from it (repair_origin) instead of starting again.
                log.error("LOAN_APPLICATION_ORIGIN_FAILED vendor=%s id=%s-%s: %s %s", vendor_id, created_key[0], created_key[1], err.code, err.detail)
                return {"error": "Your application was received but could not be completed. Please try again in a moment to complete it."}, 502
        else:
            log.error("LOAN_APPLICATION_NO_KEY vendor=%s: the T001 answer carried no SrNo, so T050/T051 were not written", vendor_id)
    except sap_client.SapError as err:
        log.warning("LOAN_APPLICATION_SAP_FAILED vendor=%s: %s", vendor_id, err.code)
        return sap_loans.refusal(err, SEND_FAILED)
    application = _application(created) if isinstance(created, dict) and created else {}
    _audit("submitted", application.get("id") or "", {"sanction_amount": str(values["sanction_amount"]), "lines": len(values["lines"])})
    log.info("LOAN_APPLICATION_SUBMITTED vendor=%s id=%s", vendor_id, application.get("id"))
    return {"application": application or None}, 201


@bp.post("/vendors/me/loan-applications")
@auth.vendor_required(auth.STAGE_ACTIVE)
@agreement_hold.write_guard
def submit_application():
    body, status = create_application(g.vendor["vendor_id"], request.get_json(silent=True))
    return jsonify(body), status


# --- Returned to the customer: correct and resubmit ------------------------------------------------------------------------
# The return's items are the Required Changes and the only thing that says which fields the customer may change. The corrected
# values are a plain PATCH of T001 (the return guard in SAP validates it and marks the items fixed); fields confirmed as right are an
# action on their item; the return is then answered with its resubmit action, which closes the round.
KEY = re.compile(r"^[A-Za-z0-9]{1,10}-[A-Za-z0-9]{1,20}$")
FIELD_LABELS = {"requestedAmount": "Loan amount", "startDate": "Start date", "penalInterest": "Penal interest", "remarks": "Remarks"}
SAP_FIELD = {"requestedAmount": "RequestedAmount", "startDate": "StartDate", "penalInterest": "PenalInterest", "remarks": "Remark"}   # T001 (new application)
# The customer's corrections go to the portal's own loan request, T050 (not T001: LAS handles that when it sees return.resubmitted).
ORIGIN_FIELD = {"requestedAmount": "RequestedAmount", "startDate": "StartDateCust", "penalInterest": "PenalInterestCust", "remarks": "Remarks"}


def _checked_change(field, value):
    """One corrected value, checked as the form checks it, or Invalid with the customer's words."""
    label = FIELD_LABELS[field]
    if field == "requestedAmount":
        return str(_sanction_amount(value))
    if field == "penalInterest":
        return str(_penal_interest(value))
    if field == "startDate":
        day = _start_date(value)
        if day < date.today():
            raise Invalid(f"{label}: enter a date that is not in the past.")
        return day.isoformat()
    text = " ".join(str(value or "").split())
    if len(text) > 1000:
        raise Invalid(f"{label}: at most 1000 characters.")
    return text


def write_correction(company, serial, checked):
    """PATCH the corrected values onto the application's T050 row (If-Match with the ETag just read). `checked` is {field: value} as
    _checked_change returns it. Nothing happens when nothing changed. Raises sap_client.SapError (409 STALE_VERSION when T050 moved meanwhile;
    NOT_FOUND when the application has no T050 row)."""
    if not checked:
        return
    flt = f"CompanyCode eq {sap_loans.q(company)} and SrNo eq {sap_loans.q(serial)}"
    found = sap_loans.rows("origin", flt, top=1)
    if not found:
        raise sap_client.SapError("NOT_FOUND", "This loan application was not found.", 404, f"no T050 row for {company}-{serial}")
    body = {ORIGIN_FIELD[field]: (str(value) if not isinstance(value, str) else value) for field, value in checked.items()}
    sap_loans.patch("origin", f"(CompanyCode={sap_loans.q(company)},SrNo={sap_loans.q(serial)})", body, found[0].get("@odata.etag") or "*")


# The steps the portal can show for one application: what it sent to LAS and what the customer resubmitted (SAP's history, T030, written by
# _audit), plus a step for an open return. LAS's own maker / checker steps are not in SAP's history, so they are not listed here.
HISTORY_LABELS = {"submitted": "Sent to LAS", "resubmitted": "Corrections sent back to LAS"}


@bp.get("/vendors/me/loan-applications/<key>/history")
@auth.vendor_required(auth.STAGE_ACTIVE)
def application_history(key):
    """{"steps": [{key, label, on}]}, oldest first. Another customer's application answers as one that does not exist."""
    vendor_id = g.vendor["vendor_id"]
    not_found = {"error": "This loan application was not found."}
    if not KEY.match(key):
        return jsonify(not_found), 404
    try:
        customer = sap_loans.customer(vendor_id) or {}
        own = {sap_loans.sanction_item(row)["id"] for row in _own_rows(customer)}
        if key not in own:
            return jsonify(not_found), 404
        names = sap_core.P_EVENT
        steps = [
            {"key": row.get(names["action"]), "label": HISTORY_LABELS[row.get(names["action"])], "on": row.get(names["at"])}
            for row in sap_core.history(OBJ_TYPE, key, top=200) if row.get(names["action"]) in HISTORY_LABELS
        ]
        if open_return(key):
            steps.append({"key": "returned", "label": "Returned to you for correction", "on": None})
    except sap_client.SapError as err:
        log.warning("LOAN_APPLICATION_HISTORY_UNAVAILABLE vendor=%s id=%s: %s", vendor_id, key, err.code)
        return jsonify({"error": "The history of this application can’t be loaded right now. Please try again in a little while."}), 503
    return jsonify({"steps": steps}), 200


@bp.put("/vendors/me/loan-applications/<key>")
@auth.vendor_required(auth.STAGE_ACTIVE)
@agreement_hold.write_guard
def resubmit_application(key):
    """{"changes": {field: value}, "confirmed": [field]}: the corrections to an application returned to the customer. Only the fields in the
    return's items can be given; each must be corrected or confirmed as right."""
    vendor_id = g.vendor["vendor_id"]
    not_found = {"error": "This loan application was not found."}
    if not KEY.match(key):
        return jsonify(not_found), 404
    data = request.get_json(silent=True)
    if not isinstance(data, dict) or not isinstance(data.get("changes", {}), dict) or not isinstance(data.get("confirmed", []), list):
        return _bad(Invalid("Request body must be JSON with the corrected fields."))
    company, serial = sap_loans.key_of(key)
    try:
        customer = sap_loans.customer(vendor_id) or {}
        flt = f"{sap_loans.customer_filter('sanction', customer)} and CompanyCode eq {sap_loans.q(company)} and SrNo eq {sap_loans.q(serial)}"
        found = sap_loans.rows("sanction", flt, top=1) if customer.get("business_partner") else []
        if not found:
            return jsonify(not_found), 404  # also another customer's application: it answers as one that does not exist
        row = found[0]
        pushback = open_return(key)
        if pushback is None:
            return jsonify({"error": "This application is no longer waiting for your correction, so it can't be changed."}), 409
        # A round without items returns the whole application: every field may be corrected and none has to be (the customer may resubmit as is).
        whole = pushback["whole"]
        asked = set(FIELD_LABELS) if whole else {i["field_key"] for i in pushback["items"]} & set(FIELD_LABELS)
        changes, confirmed = data.get("changes") or {}, {str(f) for f in data.get("confirmed") or []}
        outside = sorted((set(changes) | confirmed) - asked)
        if outside:
            names = ", ".join(FIELD_LABELS.get(f, f) for f in outside)
            return jsonify({"error": f"Only the fields our team asked you to correct can be changed: {names} was not asked."}), 400
        try:
            checked = {field: _checked_change(field, value) for field, value in changes.items()}
        except Invalid as err:
            return _bad(err)
        open_items = [] if whole else sorted(field for field in asked if field not in confirmed and field not in checked)
        if open_items:
            names = ", ".join(FIELD_LABELS[f] for f in open_items)
            return jsonify({"error": f"Correct, or confirm as right, each field our team asked about: {names}.", "fields": open_items}), 400
        # Order matters (SAP): the corrected values are written to T050 FIRST, the round's resubmit LAST. The portal writes neither T001 nor
        # T050's pushback status: LAS does that when it handles the return.resubmitted event.
        write_correction(company, serial, checked)
        by_field = {i["field_key"]: i for i in pushback["items"]}
        round_key = rejections.return_key(key)   # the entity_key as LAS wrote it
        for field in sorted(confirmed):
            rejections.confirm_item(OBJ_TYPE, round_key, pushback["round"], by_field[field]["item_no"])
        # `resubmit` is an action on the round: SAP refuses UNANSWERED_ITEMS n while items are unanswered and ROUND_CLOSED when it is not open.
        rejections.resubmit_round(OBJ_TYPE, round_key, pushback["round"], pushback.get("etag"))
        # (no parameters: the round's resubmit touches nothing else; a customer's ONBOARDING return uses T009's resubmit instead, never both)
        updated = _application({**row, **{SAP_FIELD[f]: v for f, v in checked.items()}})
    except sap_client.SapError as err:
        log.warning("LOAN_APPLICATION_RESUBMIT_FAILED vendor=%s: %s", vendor_id, err.code)
        payload, status = sap_loans.refusal(err, SEND_FAILED)
        return jsonify(payload), status
    _audit("resubmitted", key, {"pushback_round": pushback.get("round"), "changed": sorted(checked), "confirmed": sorted(confirmed)})
    log.info("LOAN_APPLICATION_RESUBMITTED vendor=%s id=%s round=%s", vendor_id, key, pushback.get("round"))
    return jsonify({"application": updated}), 200
