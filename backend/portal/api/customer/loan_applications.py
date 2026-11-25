"""Loan applications a customer sends to LAS from the portal (2026-11-16).

The portal keeps no loan applications of its own (there is no loan_application table any more). The customer's
application is checked here and passed to LAS as it is; LAS creates it in SAP (ZFS_LAS_WEB_T001) with Status 01 =
Pending, which is LAS's maker stage, and LAS's own maker / checker workflow decides it. The portal is only the customer's
window: it sends the application and reads its status back from LAS. LAS's statuses are used everywhere:

    01 Pending     with LAS's maker / checker
    02 Approved    sanctionNo names the sanction
    03 Rejected    decisionRemark may say why; the customer can apply again
    04 Reversed    returned to LAS's own maker, who corrects it; shown to the customer as "Correction Required"

There is no "return to customer / correct and resubmit": LAS's maker corrects a reversed application in LAS.

Customer routes (signed in, active):
    GET  /vendors/me/loan-applications   {"applications": [...], "lasUnavailable": bool}; LAS unreachable -> 200, empty list,
                                         lasUnavailable true, so the page still renders
    POST /vendors/me/loan-applications   checked here, then sent to LAS -> 201 {"application": {...}}; LAS's 400 / 409 / 422
                                         text is passed through with its status; LAS unreachable -> 503
    GET  /vendors/me/loan-applications/form
                                         LAS's "New loan application" form data (company code, customer, collateral types,
                                         the collateral master's securities with their LTV, defaults, rules), passed through
                                         with lasUnavailable false; LAS's 422 (no SAP customer yet) -> 422 {"error"};
                                         LAS unreachable -> 200 {"lasUnavailable": true}
    GET  /vendors/me/fsdb/rates?isin=..&isin=..[&refresh=1][&date=YYYY-MM-DD]
                                         FSDB's per-unit prices, LAS's /api/fsdb/rates answer unchanged
                                         ({"rates": [...], "unavailable": [...]}); LAS's 400 -> 400 {"error"};
                                         LAS unreachable -> 503 {"error", "lasUnavailable": true}

The form is LAS's own (Loans-Against-Securities src/forms/workflowForms.js proposalCreate): a start date, collateral lines
(collateral type, a security from LAS's collateral master, a quantity; LAS values them at FSDB's price and the master's
LTV), the Sanction Amount and the penal interest. LAS recomputes every value; the portal sends only what was chosen.

LAS is called server to server exactly as customer_journey.py does (LAS_API_URL, X-Portal-Key = PORTAL_JOURNEY_KEY):
    POST {LAS}/api/customer-portal/loan-applications   {"portalId", "startDate", "lines": [{"productType", "securityId",
                                                        "quantity"}], "sanctionAmount", "penalInterest", "remarks"?}
    GET  {LAS}/api/customer-portal/loan-applications?portalId=<vendor_id>
    GET  {LAS}/api/customer-portal/loan-applications/form?portalId=<vendor_id>
    GET  {LAS}/api/customer-portal/fsdb/rates?portalId=<vendor_id>&isin=..[&refresh=1][&date=..]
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

bp = Blueprint("loan_applications", __name__)

ENTITY = "loan_application"  # audit_log.entity_type only (entity_id = LAS's application id); no table of that name is used
MAX_AMOUNT = Decimal("10000000000000")  # LAS's own cap (1e13)
MAX_PENAL = Decimal("50")  # LAS: "Cannot be more than 50%."
MAX_LINES = 50
MAX_ISINS = 50  # LAS's /api/fsdb/rates MAX_ISINS
_ISIN = re.compile(r"^[A-Z]{2}[A-Z0-9]{9}[0-9]$")
_QUANTITY = re.compile(r"^\d+(\.\d{1,3})?$")  # LAS's units(): up to 3 decimals (mutual fund units)
_DAY = re.compile(r"^\d{4}-\d{2}-\d{2}$")
LAS_PATH = "/loan-applications"
FORM_PATH = "/loan-applications/form"
RATES_PATH = "/fsdb/rates"
RATES_FAILED = "FSDB prices can't be read right now. Please try again in a little while."
# LAS's status -> what the customer reads (statusText). 04 is LAS's "Reversed": back with LAS's own maker.
STATUS_TEXT = {"01": "Pending", "02": "Approved", "03": "Rejected", "04": "Correction Required"}
SEND_FAILED = "Your application could not be sent to LAS right now. Please try again in a little while."
# Used only when LAS refuses without words of its own.
REFUSED = {
    400: "LAS could not accept this application. Please check the details and try again.",
    409: "You already have a loan application pending with LAS.",
    422: "Your loan account is still being set up with LAS. Please try again later.",
}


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
        raise Invalid("Sanction Amount (₹): Enter an amount such as 2000000, 20,00,000, 10L or 1 crore.")
    if amount < 1:
        raise Invalid("Sanction Amount (₹): Must be at least 1.")
    if amount > MAX_AMOUNT:
        raise Invalid("Sanction Amount (₹): The amount is too large.")
    if amount != amount.quantize(Decimal("0.01")):
        raise Invalid("Sanction Amount (₹): Amounts can have at most two decimal places (paise).")
    return amount.quantize(Decimal("0.01"))


def _penal_interest(value):
    if value in (None, ""):
        raise Invalid("Penal interest (%): Required.")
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
    """The collateral lines as LAS's form checks them (CollateralLines.jsx / collateralProblem), in LAS's words."""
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
        lines.append({"productType": product_type, "securityId": security,
                      "quantity": int(quantity) if quantity == quantity.to_integral_value() else float(quantity)})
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


def las_payload(vendor_id, values):
    """What LAS's POST /api/customer-portal/loan-applications takes, from the checked values: only these keys (remarks
    only when the customer gave some; LAS's own form has none)."""
    payload = {
        "portalId": vendor_id,
        "startDate": values["start_date"].isoformat(),
        "lines": values["lines"],
        "sanctionAmount": float(values["sanction_amount"]),
        "penalInterest": float(values["penal_interest"]),
    }
    if values.get("remarks"):
        payload["remarks"] = values["remarks"]
    return payload


def _application(app):
    """One LAS application as the customer reads it: LAS's fields as they are, statusText in the portal's words."""
    status = str(app.get("status") or "").strip()
    status = status.zfill(2) if status.isdigit() else status  # 1 -> "01"
    # An application LAS returned to the customer (Pushback to Customer) is still 01 in SAP; LAS's own words for where it is ("Returned to Customer",
    # "Resubmitted by Customer") are what the customer reads, and its `pushback` (remarks, the fields to correct, the round) passes through unchanged.
    own_words = app.get("pushback") and app.get("statusText")
    return {**app, "status": status, "statusText": own_words or STATUS_TEXT.get(status) or app.get("statusText") or app.get("statusLabel") or ""}


def _body(response):
    try:
        return response.json()
    except ValueError:
        return None


def _audit_submitted(vendor_id, application, values):
    """Best effort: an audit_log row naming LAS's id. The application already exists in LAS, so a failure here is only
    logged, never turned into a failed submit."""
    try:
        conn = get_connection()
        try:
            cursor = conn.cursor()
            application_history.audit(cursor, application.get("id") or "", "submitted_to_las", "customer", None, {
                "portal_id": vendor_id, "las_id": application.get("id"), "status": application.get("status"),
                "sanction_amount": str(values["sanction_amount"]), "lines": len(values["lines"]), "by": g.vendor.get("email"),
            }, entity_type=ENTITY)
            conn.commit()
            cursor.close()
        finally:
            conn.close()
    except Exception as err:  # noqa: BLE001 - see the docstring
        log.warning("LOAN_APPLICATION_AUDIT_FAILED vendor=%s las_id=%s: %s", vendor_id, application.get("id"), err)


# --- customer routes --------------------------------------------------------------------------------------------------

@bp.get("/vendors/me/loan-applications")
@auth.vendor_required(auth.STAGE_ACTIVE)
def my_applications():
    vendor_id = g.vendor["vendor_id"]
    try:
        response = customer_journey._las(LAS_PATH, params={"portalId": vendor_id})
        body = _body(response) if response.status_code == 200 else None
        applications = body.get("applications") if isinstance(body, dict) else None
        if not isinstance(applications, list):
            raise LasUnavailable(f"LAS answered HTTP {response.status_code} ({response.headers.get('Content-Type', '')}) for its applications")
    except LasUnavailable as err:
        # The page still renders; it says LAS can't be reached.
        log.warning("LOAN_APPLICATIONS_LAS_UNAVAILABLE vendor=%s: %s", vendor_id, err)
        return jsonify({"applications": [], "lasUnavailable": True}), 200
    return jsonify({"applications": [_application(a) for a in applications if isinstance(a, dict)], "lasUnavailable": False}), 200


def _said(body, fallback):
    said = body.get("error") if isinstance(body, dict) else None
    return said.strip() if isinstance(said, str) and said.strip() else fallback


@bp.get("/vendors/me/loan-applications/form")
@auth.vendor_required(auth.STAGE_ACTIVE)
def application_form():
    """LAS's "New loan application" form data for the signed-in customer, as LAS gives it."""
    vendor_id = g.vendor["vendor_id"]
    try:
        response = customer_journey._las(FORM_PATH, params={"portalId": vendor_id})
        body = _body(response)
        if response.status_code == 422:
            return jsonify({"error": _said(body, REFUSED[422])}), 422
        if response.status_code != 200 or not isinstance(body, dict) or not isinstance(body.get("securities"), list):
            raise LasUnavailable(f"LAS answered HTTP {response.status_code} ({response.headers.get('Content-Type', '')}) for the form")
    except LasUnavailable as err:
        log.warning("LOAN_APPLICATION_FORM_LAS_UNAVAILABLE vendor=%s: %s", vendor_id, err)
        return jsonify({"lasUnavailable": True}), 200
    return jsonify({**body, "lasUnavailable": False}), 200


@bp.get("/vendors/me/fsdb/rates")
@auth.vendor_required(auth.STAGE_ACTIVE)
def fsdb_rates():
    """FSDB's prices of the named ISINs through LAS (GET /api/fsdb/rates), passed through unchanged."""
    vendor_id = g.vendor["vendor_id"]
    isins = [v.strip().upper() for raw in request.args.getlist("isin") for v in raw.split(",") if v.strip()]
    if not isins:
        return jsonify({"error": "Name the securities by their ISINs (isin=...)."}), 400
    if len(isins) > MAX_ISINS:
        return jsonify({"error": f"Ask for at most {MAX_ISINS} ISINs at a time."}), 400
    if any(not _ISIN.match(isin) for isin in isins):
        return jsonify({"error": "An ISIN must be 12 characters, like INE002A01018."}), 400
    params = {"portalId": vendor_id, "isin": isins}
    if request.args.get("refresh") == "1":
        params["refresh"] = "1"
    day = (request.args.get("date") or "").strip()
    if _DAY.match(day):
        params["date"] = day
    try:
        response = customer_journey._las(RATES_PATH, params=params)
        body = _body(response)
        if response.status_code == 400:
            return jsonify({"error": _said(body, "FSDB could not read these securities.")}), 400
        if response.status_code != 200 or not isinstance(body, dict):
            raise LasUnavailable(f"LAS answered HTTP {response.status_code} ({response.headers.get('Content-Type', '')}) for FSDB rates")
    except LasUnavailable as err:
        log.warning("FSDB_RATES_LAS_UNAVAILABLE vendor=%s: %s", vendor_id, err)
        return jsonify({"error": RATES_FAILED, "lasUnavailable": True}), 503
    return jsonify(body), 200


def _bad(err):
    return jsonify({"error": str(err)}), 400


@bp.post("/vendors/me/loan-applications")
@auth.vendor_required(auth.STAGE_ACTIVE)
@agreement_hold.write_guard
def submit_application():
    vendor_id = g.vendor["vendor_id"]
    try:
        values = validate(request.get_json(silent=True))
    except Invalid as err:
        return _bad(err)
    blocked = customer_readiness.guard(vendor_id, "demat")  # LAS must hold the Demat details before a loan application; a malformed one is refused first
    if blocked:
        return blocked
    try:
        response = customer_journey._las_post(LAS_PATH, json=las_payload(vendor_id, values))
    except LasUnavailable as err:
        log.warning("LOAN_APPLICATION_LAS_UNAVAILABLE vendor=%s: %s", vendor_id, err)
        return jsonify({"error": SEND_FAILED}), 503
    body = _body(response)
    if response.status_code in (200, 201):
        application = _application(body["application"]) if isinstance(body, dict) and isinstance(body.get("application"), dict) else {}
        if not application:
            log.warning("LOAN_APPLICATION_LAS_ANSWER_UNREADABLE vendor=%s: LAS answered HTTP %s without the application",
                        vendor_id, response.status_code)
        _audit_submitted(vendor_id, application, values)
        log.info("LOAN_APPLICATION_SENT_TO_LAS vendor=%s las_id=%s", vendor_id, application.get("id"))
        return jsonify({"application": application or None}), 201
    if response.status_code == 409 and (missing := las_refusals.details_missing(body)):
        log.info("LOAN_APPLICATION_DETAILS_MISSING vendor=%s kind=%s", vendor_id, missing["details"]["kind"])  # a refusal, not a failure
        return jsonify(missing), 409
    if response.status_code in REFUSED:
        return jsonify({"error": _said(body, REFUSED[response.status_code])}), response.status_code
    log.warning("LOAN_APPLICATION_LAS_FAILED vendor=%s: LAS answered HTTP %s: %s", vendor_id, response.status_code, response.text[:300])
    return jsonify({"error": SEND_FAILED}), 503


# --- Pushback to Customer: correct and resubmit ----------------------------------------------------------------------------
# LAS's maker or checker returned the application (LAS integrations/portal-loan-pushback.mjs): its `pushback` {status, round, remarks, items
# [{field_key, label, remark}]} comes with the application in GET above. The items are LAS's Required Changes and the only thing that says which
# fields the customer may change. The corrected application goes back as the same application (LAS: PUT /loan-applications/<key>).
RETURNED = "Returned to Customer"
KEY = re.compile(r"^[A-Za-z0-9]{1,10}-[A-Za-z0-9]{1,20}$")
FIELD_LABELS = {"requestedAmount": "Loan amount", "tenureMonths": "Tenure", "startDate": "Start date", "purpose": "Purpose",
                "collateral": "Securities offered", "remarks": "Remarks"}
REFUSED_PUT = {**REFUSED, 404: "This loan application was not found.", 409: "This application is no longer waiting for your correction, so it can't be changed."}


def _own_application(vendor_id, key):
    """This customer's application `key` as LAS lists it (None when it is not theirs); LasUnavailable when LAS cannot be read."""
    response = customer_journey._las(LAS_PATH, params={"portalId": vendor_id})
    body = _body(response) if response.status_code == 200 else None
    applications = body.get("applications") if isinstance(body, dict) else None
    if not isinstance(applications, list):
        raise LasUnavailable(f"LAS answered HTTP {response.status_code} for its applications")
    return next((a for a in applications if isinstance(a, dict) and str(a.get("id")) == key), None)


def _checked_change(field, value):
    """One corrected value, checked as LAS will (the same limits as its checkedApplication), or Invalid with the customer's words."""
    label = FIELD_LABELS[field]
    if field == "requestedAmount":
        amount = _number(value)
        if amount is None or amount <= 0:
            raise Invalid(f"{label}: enter an amount more than zero.")
        if amount > MAX_AMOUNT or amount != amount.quantize(Decimal("0.01")):
            raise Invalid(f"{label}: at most two decimal places, and not more than the limit.")
        return float(amount)
    if field == "tenureMonths":
        if value in (None, ""):
            return None
        text = str(value).strip()
        if isinstance(value, bool) or not text.isdigit() or not 1 <= int(text) <= 360:
            raise Invalid(f"{label}: a whole number of months from 1 to 360.")
        return int(text)
    if field == "startDate":
        if value in (None, ""):
            return None
        text = str(value).strip()
        try:
            day = date.fromisoformat(text)
        except ValueError:
            raise Invalid(f"{label}: enter a date.") from None
        if not _DAY.match(text) or day < date.today():
            raise Invalid(f"{label}: enter a date that is not in the past.")
        return text
    if field in ("purpose", "remarks"):
        text = " ".join(str(value or "").split())
        low, high = (3, 1000) if field == "purpose" else (0, 2000)
        if not low <= len(text) <= high:
            raise Invalid(f"{label}: between {low} and {high} characters." if low else f"{label}: at most {high} characters.")
        return text
    # collateral: the securities offered, as the first form lists them.
    if not isinstance(value, list) or not value or len(value) > MAX_LINES:
        raise Invalid(f"{label}: list at least one security (at most {MAX_LINES}).")
    rows = []
    for number, row in enumerate(value, start=1):
        row = row if isinstance(row, dict) else {}
        name = " ".join(str(row.get("security_name") or "").split())
        isin = str(row.get("isin") or "").strip().upper()
        quantity = str(row.get("quantity") or "").replace(",", "").strip()
        if not 2 <= len(name) <= 120:
            raise Invalid(f"Security {number}: enter its name.")
        if isin and not _ISIN.match(isin):
            raise Invalid(f"Security {number}: the ISIN must be 12 characters, like INE002A01018.")
        if not _QUANTITY.match(quantity) or Decimal(quantity) <= 0:
            raise Invalid(f"Security {number}: the quantity must be more than 0.")
        rows.append({"security_name": name, "isin": isin or None, "quantity": quantity})
    return rows


def _audit_resubmitted(vendor_id, key, pushback, changes, confirmed):
    """Best effort: the correction in audit_log beside the pushback it answers (the earlier remarks also stay in LAS's own history)."""
    try:
        conn = get_connection()
        try:
            cursor = conn.cursor()
            application_history.audit(cursor, key, "resubmitted_to_las", "customer", {
                "pushback_round": pushback.get("round"), "remarks": pushback.get("remarks"), "items": pushback.get("items"),
            }, {"changed": sorted(changes), "confirmed": sorted(confirmed), "by": g.vendor.get("email")}, entity_type=ENTITY)
            conn.commit()
            cursor.close()
        finally:
            conn.close()
    except Exception as err:  # noqa: BLE001 - the application is already with LAS; only the portal's own note is lost
        log.warning("LOAN_APPLICATION_RESUBMIT_AUDIT_FAILED vendor=%s las_id=%s: %s", vendor_id, key, err)


@bp.put("/vendors/me/loan-applications/<key>")
@auth.vendor_required(auth.STAGE_ACTIVE)
@agreement_hold.write_guard
def resubmit_application(key):
    """{"changes": {field: value}, "confirmed": [field]}: the corrections to an application LAS returned. Only the fields in LAS's Required Changes
    can be given; each must be corrected or confirmed as right; the rest of the application is sent exactly as LAS holds it."""
    vendor_id = g.vendor["vendor_id"]
    if not KEY.match(key):
        return jsonify({"error": REFUSED_PUT[404]}), 404
    data = request.get_json(silent=True)
    if not isinstance(data, dict) or not isinstance(data.get("changes", {}), dict) or not isinstance(data.get("confirmed", []), list):
        return _bad(Invalid("Request body must be JSON with the corrected fields."))
    try:
        app = _own_application(vendor_id, key)
    except LasUnavailable as err:
        log.warning("LOAN_APPLICATION_LAS_UNAVAILABLE vendor=%s: %s", vendor_id, err)
        return jsonify({"error": SEND_FAILED}), 503
    if app is None:
        return jsonify({"error": REFUSED_PUT[404]}), 404
    pushback = app.get("pushback") or {}
    if pushback.get("status") != RETURNED:
        return jsonify({"error": REFUSED_PUT[409]}), 409
    asked = {str(i.get("field_key")) for i in pushback.get("items") or [] if isinstance(i, dict)} & set(FIELD_LABELS)
    changes = data.get("changes") or {}
    confirmed = {str(f) for f in data.get("confirmed") or []}
    outside = sorted((set(changes) | confirmed) - asked)
    if outside:
        names = ", ".join(FIELD_LABELS.get(f, f) for f in outside)
        return jsonify({"error": f"Only the fields our team asked you to correct can be changed: {names} was not asked."}), 400
    try:
        checked = {field: _checked_change(field, value) for field, value in changes.items()}
    except Invalid as err:
        return _bad(err)
    unchanged = {field for field in checked if checked[field] == app.get(field)}
    open_items = sorted(field for field in asked if field not in confirmed and (field not in checked or field in unchanged))
    if open_items:
        names = ", ".join(FIELD_LABELS[f] for f in open_items)
        return jsonify({"error": f"Correct, or confirm as right, each field our team asked about: {names}.", "fields": open_items}), 400
    # The rest of the application is what LAS holds, unchanged; only the corrected fields differ.
    payload = {"portalId": vendor_id, "currency": app.get("currency") or "INR", "requestedAmount": app.get("requestedAmount"),
               "tenureMonths": app.get("tenureMonths"), "startDate": app.get("startDate"), "purpose": app.get("purpose") or "",
               "collateral": app.get("collateral") or [], "remarks": app.get("remarks") or "", **checked}
    try:
        response = customer_journey._las_put(f"{LAS_PATH}/{key}", json=payload)
    except LasUnavailable as err:
        log.warning("LOAN_APPLICATION_LAS_UNAVAILABLE vendor=%s: %s", vendor_id, err)
        return jsonify({"error": SEND_FAILED}), 503
    body = _body(response)
    if response.status_code == 200:
        application = _application(body["application"]) if isinstance(body, dict) and isinstance(body.get("application"), dict) else {}
        _audit_resubmitted(vendor_id, key, pushback, checked, confirmed)
        log.info("LOAN_APPLICATION_RESUBMITTED_TO_LAS vendor=%s las_id=%s round=%s", vendor_id, key, pushback.get("round"))
        return jsonify({"application": application or None}), 200
    if response.status_code in REFUSED_PUT:
        return jsonify({"error": _said(body, REFUSED_PUT[response.status_code])}), response.status_code
    log.warning("LOAN_APPLICATION_RESUBMIT_FAILED vendor=%s: LAS answered HTTP %s: %s", vendor_id, response.status_code, response.text[:300])
    return jsonify({"error": SEND_FAILED}), 503
