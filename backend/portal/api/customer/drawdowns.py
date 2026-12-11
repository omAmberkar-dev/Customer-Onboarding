"""Drawdowns: drawdown requests a customer raises in the portal against an approved sanction (2026-11-16).

The portal keeps no drawdowns of its own: SAP (T004, entity LasDrawdown) is the record. The customer's request is shape-checked here and
written to T004 with the portal link (PortalCustomerId, PortalStage 'maker', PortalRound); LAS's maker and then its checker take it from
there, and SAP writes the history and the drawdown.requested event in the same step. LAS's statuses are used everywhere:

    01 Pending                   with LAS's maker ("maker") or checker ("checker")
    02 Approved                  transactionNo names SAP's deal
    03 Rejected                  decisionRemark may say why
    04 Returned for Correction   the maker sent it back with returnRemark; the customer corrects and resubmits THE SAME
                                 request (PUT), never a new one

Customer routes (signed in, active):
    GET /vendors/me/drawdowns/options   the approved sanctions with what each may still draw, the form's fields, choices and defaults;
                                        SAP unreachable -> 200 with empty data and lasUnavailable true
    GET /vendors/me/drawdowns           all the customer's drawdowns (portal and LAS raised); SAP unreachable -> 200, empty list
    POST /vendors/me/drawdowns          shape-checked, then written to SAP -> 201 {"drawdown"}
    PUT /vendors/me/drawdowns/<id>      a returned request, corrected -> 200 {"drawdown"}
A refusal from SAP (4xx) is passed on with its words and status; SAP unreachable -> 503.

PROVISIONAL: the T004 property names (BusinessPartner, ProductType, DrawdownAmount, PrincipleRepayment*, Portal*), the form's field list
(FIELDS: SAP has no field catalogue and LAS's own list is not available to the portal) and the headroom rule (the sanction's MaxLoanAmount
less the customer's pending and approved drawdowns on it) are assumptions until the SAP service and its validations are built.
"""
import json
import logging
import re
from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation

from flask import Blueprint, g, jsonify, request

from portal.core import auth
from portal.integrations import sap_client
from portal.services import agreement_hold, customer_readiness, rejections, sap_core, sap_loans

log = logging.getLogger(__name__)

bp = Blueprint("drawdowns", __name__)

OBJ_TYPE = "DRAWDOWN"  # T030 ObjType
MAX_AMOUNT = Decimal("1000000000000")
MAX_TEXT = 255
_ID = re.compile(r"^[\w.-]{1,64}$")
NUMBER_TYPES = {"amount", "number", "percent", "decimal", "money", "integer", "currency"}
STATUS_TEXT = sap_loans.STATUS_TEXT
DEFAULT_FREQUENCY = "01"  # Monthly, the default (the applicant may change it)
DEFAULT_MONTH_END = "01"  # Yes, the default (the applicant may change it)
DEFAULT_CALC_METHOD = "3"  # ACT/365, the first option of LAS's list: used when the customer leaves it blank
DEFAULT_INTEREST_RATE = "12"  # percent, as SAP holds it (Edm.Decimal); the LAS maker can change it before approval
CHOICES = {
    # The interest terms the customer sees on the form (LAS's codes, workflowForms / drawdownCodes.js). SAP's record needs all of them.
    "interestCategory": [{"value": "1", "label": "Fixed"}, {"value": "2", "label": "Variable"}],
    "interestCalc": [{"value": "3", "label": "ACT/365"}, {"value": "4", "label": "ACT/366"}, {"value": "6", "label": "ACT/ACTY"}],
    "monthEnd": [{"value": "01", "label": "Yes"}, {"value": "02", "label": "No"}],
    # Interest frequency: monthly by default, editable by the applicant (LAS's DRAWDOWN_FREQUENCIES codes).
    "frequency": [{"value": "01", "label": "Monthly"}, {"value": "02", "label": "Quarterly"}, {"value": "03", "label": "Semi-Annually"},
                  {"value": "04", "label": "Annually"}, {"value": "05", "label": "End of Term"}],
    "principalRepaymentType": [{"value": "01", "label": "Installment"}, {"value": "02", "label": "Bullet"},
                               {"value": "03", "label": "EMI"}, {"value": "04", "label": "User Defined"}],
    "principalRepaymentFreq": [{"value": "01", "label": "Monthly"}, {"value": "02", "label": "Quarterly"},
                               {"value": "03", "label": "Semi-Annually"}, {"value": "04", "label": "Annually"}],
}
FIELDS = [
    {"key": "amount", "label": "Drawdown amount", "type": "amount", "required": True},
    {"key": "startDate", "label": "Start date", "type": "date", "required": True},
    {"key": "endDate", "label": "End date", "type": "date", "required": True},
    {"key": "principalRepaymentType", "label": "Principal repayment", "type": "select", "required": False},
    {"key": "principalRepaymentFreq", "label": "Repayment frequency", "type": "select", "required": False},
    {"key": "remarks", "label": "Remarks", "type": "text", "required": False},
    {"key": "productType", "label": "Product type", "type": "text", "required": False},
    {"key": "interestCategory", "label": "Interest category", "type": "select", "required": True},
    {"key": "interestCalc", "label": "Interest calc. method", "type": "select", "required": False},
    {"key": "monthEnd", "label": "Month end", "type": "select", "required": False},
    {"key": "frequency", "label": "Interest frequency", "type": "select", "required": False},
]
EMPTY_OPTIONS = {"sanctions": [], "choices": {}, "defaults": {}, "fields": []}
SEND_FAILED = "Your drawdown request could not be sent right now. Please try again in a little while."
NOT_FOUND = "We couldn't find that drawdown request."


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


def validate(fields, data, new=True):
    """The values SAP is sent, checked for shape against the form's field list (types and required keys), or Invalid.
    SAP's own validations check the limits, the dates against the sanction and the product rules."""
    if not isinstance(data, dict):
        raise Invalid("Request body must be JSON.")
    # LAS's form sends its own names for the repayment type and frequency (repaymentType, repaymentFreq): read them as the portal's.
    data = {**data, "principalRepaymentType": data.get("principalRepaymentType") or data.get("repaymentType"),
            "principalRepaymentFreq": data.get("principalRepaymentFreq") or data.get("repaymentFreq")}
    values = {}
    if new:
        sanction = data.get("sanctionId")
        if _empty(sanction) or not isinstance(sanction, (str, int)) or isinstance(sanction, bool) or len(str(sanction)) > 64:
            raise Invalid("Choose the sanction to draw from.")
        # LAS's form names a sanction "<company>/<SrNo>", the portal's own "<company>-<SrNo>" (sanction_item's id): read both the same way,
        # or the sanction is never found and every drawdown is refused as "Choose one of your approved sanctions" (2026-12-03).
        values["sanctionId"] = sanction.strip().replace("/", "-") if isinstance(sanction, str) else sanction
    for field in fields:
        key = field["key"]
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
        elif kind == "select":
            allowed = {c["value"] for c in CHOICES.get(key, [])}
            if str(raw) not in allowed:
                raise Invalid(f"{label} is not valid.")
            values[key] = str(raw)
        else:
            if not isinstance(raw, (str, int, float)) or isinstance(raw, bool):
                raise Invalid(f"{label} is not valid.")
            text = re.sub(r"\s+", " ", str(raw)).strip()
            if len(text) > MAX_TEXT:
                raise Invalid(f"{label} can be at most {MAX_TEXT} characters.")
            values[key] = text
    if values.get("startDate") and values.get("endDate") and values["endDate"] < values["startDate"]:
        raise Invalid("The drawdown end date cannot be before its start date.")
    # The interest rate and calculation method and the Fees & Charges are the LAS maker's, never the customer's: none is sent from here.
    return values


def _drawdown(item):
    """One drawdown as the customer reads it: the status as SAP's two-digit code with its text."""
    status = str(item.get("status") or "").strip()
    status = status.zfill(2) if status.isdigit() else status
    return {**item, "status": status, "statusText": STATUS_TEXT.get(status) or item.get("statusText") or ""}


def _returned(item, round_):
    """The drawdown as the customer reads it, with its open round with the customer (or None) applied: status 04 and its words, the round's remark
    as `returnRemark`, and the `pushback` the loan screens already read."""
    out = _drawdown(item)
    if round_ is None:
        return {**out, "pushback": None}
    return {**out, "status": "04", "statusText": STATUS_TEXT.get("04") or "Returned for Correction", "returnRemark": round_["overall_remark"] or out.get("returnRemark"),
            "pushback": rejections.pushback_view(round_)}


def _open_amount(drawdowns, sanction_no):
    """What the customer already has pending, approved or returned on one sanction (a rejected request frees its share)."""
    return sum(d["amount"] for d in drawdowns if d.get("sanctionNo") == sanction_no and d["status"] in ("01", "02", "04"))


def _options(vendor_id):
    """The approved sanctions with their headroom, and the form's fields; raises sap_client.SapError."""
    me = sap_loans.customer(vendor_id) or {}
    if not me.get("business_partner"):
        return {**EMPTY_OPTIONS, "fields": FIELDS, "choices": CHOICES}
    sanctions = [sap_loans.sanction_item(r) for r in sap_loans.rows("sanction", sap_loans.customer_filter("sanction", me) + " and Status eq '02'")]
    drawdowns = [sap_loans.drawdown_item(r) for r in sap_loans.rows("drawdown", sap_loans.customer_filter("drawdown", me))]
    for s in sanctions:
        s["available"] = max(s["maxLoanAmount"] - _open_amount(drawdowns, s["sanctionNo"]), 0.0)
        # What the Loans & Drawdown "Your Sanctions" table reads: the sanctioned limit, what is drawn (approved drawdowns), and what is left to draw.
        s["sanctionedAmount"] = s["maxLoanAmount"]
        s["drawnAmount"] = sum(d["amount"] for d in drawdowns if d.get("sanctionNo") == s["sanctionNo"] and d["status"] == "02")
        s["availableAmount"] = s["available"]
    return {"sanctions": sanctions, "choices": CHOICES, "defaults": {}, "fields": FIELDS}


def _audit(action, drawdown_id, values):
    """Best effort: a history row naming SAP's id. The request already exists in SAP, so a failure here is only logged."""
    try:
        sap_core.audit(OBJ_TYPE, drawdown_id, action, actor_role="customer", after={"sanction_id": values.get("sanctionId"), "amount": values.get("amount")})
    except sap_client.SapError as err:
        log.warning("DRAWDOWN_AUDIT_FAILED vendor=%s drawdown=%s: %s", g.vendor["vendor_id"], drawdown_id, err.code)


def _now():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


# --- customer routes --------------------------------------------------------------------------------------------------

@bp.get("/vendors/me/drawdowns/options")
@auth.vendor_required(auth.STAGE_ACTIVE)
def drawdown_options():
    vendor_id = g.vendor["vendor_id"]
    try:
        options = _options(vendor_id)
    except sap_client.SapError as err:
        log.warning("DRAWDOWN_OPTIONS_SAP_UNAVAILABLE vendor=%s: %s", vendor_id, err.code)
        return jsonify({**EMPTY_OPTIONS, "lasUnavailable": True}), 200
    return jsonify({**options, "lasUnavailable": False}), 200


@bp.get("/vendors/me/drawdowns")
@auth.vendor_required(auth.STAGE_ACTIVE)
def my_drawdowns():
    vendor_id = g.vendor["vendor_id"]
    try:
        me = sap_loans.customer(vendor_id) or {}
        found = sap_loans.rows("drawdown", sap_loans.customer_filter("drawdown", me), orderby="StartDate desc") if me.get("business_partner") else []
        items = [sap_loans.drawdown_item(r) for r in found]
        # An open round with the customer (T024, status 02) makes the request "returned for correction" whatever its own status says: LAS moves that
        # itself. The round's remark is the return remark; the whole request may then be corrected.
        rounds = rejections.open_rounds(OBJ_TYPE, [rejections.return_key(d["id"]) for d in items])
    except sap_client.SapError as err:
        log.warning("DRAWDOWNS_SAP_UNAVAILABLE vendor=%s: %s", vendor_id, err.code)
        return jsonify({"drawdowns": [], "lasUnavailable": True}), 200
    return jsonify({"drawdowns": [_returned(d, rounds.get(rejections.return_key(d["id"]))) for d in items], "lasUnavailable": False}), 200


def _checked(new):
    """The request's values checked against FIELDS: (values, None) or (None, error response)."""
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return None, (jsonify({"error": "Request body must be JSON."}), 400)
    try:
        return validate(FIELDS, data, new=new), None
    except Invalid as err:
        return None, (jsonify({"error": str(err)}), 400)


def _fixed_product(vendor_id, sanction, requested):
    """The SAP product type already set on this sanction's drawdowns (not rejected), when the request names a different one; else ''."""
    me = sap_loans.customer(vendor_id) or {}
    if not me.get("business_partner") or not requested:
        return ""
    rows = sap_loans.rows("drawdown", sap_loans.customer_filter("drawdown", me) + f" and SanctionNo eq {sap_loans.q(sanction['sanctionNo'])}", top=500)
    earlier = {str(r.get("ProductType") or "").strip() for r in rows if str(r.get("Status") or "").strip() != "03" and str(r.get("ProductType") or "").strip()}
    if not earlier or str(requested).strip() in earlier:
        return ""
    return ", ".join(sorted(earlier))


def _body_for_sap(values, sanction, customer):
    return {
        "BusinessPartner": customer["business_partner"], "SanctionNo": sanction["sanctionNo"], "CompanyCode": sanction["companyCode"],
        "ProductType": values.get("productType") or sanction.get("productType") or "", "DrawdownAmount": float(values["amount"]), "Currency": sanction["currency"],
        "StartDate": values["startDate"], "EndDate": values["endDate"], "PrincipleRepaymentType": values.get("principalRepaymentType", ""),
        "PrincipleRepaymentFreq": values.get("principalRepaymentFreq", ""), "Remark": values.get("remarks", ""), "Status": "01",
        "PortalCustomerId": str(customer["vendor_id"]), "PortalStage": "maker", "PortalRound": "1", "PortalSubmittedAt": _now(),
        # The interest terms the customer chose, and the record's own required fields (SAP's $metadata 2026-12-03: all non-nullable).
        "InterestCategory": values["interestCategory"], "InterestCalculationMethod": values.get("interestCalc") or DEFAULT_CALC_METHOD,
        # The rate is the LAS maker's: the customer never sets it. SAP needs a value to hold the record, so the default applies until
        # the maker sets the real rate in LAS before approving (2026-12-03: default 12%).
        "InterestRate": float(DEFAULT_INTEREST_RATE), "InterestFrequency": values.get("frequency") or DEFAULT_FREQUENCY, "MonthEnd": values.get("monthEnd") or DEFAULT_MONTH_END,
        "PortalSanctionId": str(sanction.get("id") or ""), "PortalTermsJson": json.dumps({k: values.get(k, "") for k in ("amount", "startDate", "endDate", "interestCategory", "monthEnd")} | {"interestCalc": values.get("interestCalc") or DEFAULT_CALC_METHOD}),
        "PortalHistoryJson": "[]",
    }


@bp.post("/vendors/me/drawdowns")
@auth.vendor_required(auth.STAGE_ACTIVE)
@agreement_hold.write_guard
@agreement_hold.signed_guard
def submit_drawdown():
    vendor_id = g.vendor["vendor_id"]
    blocked = customer_readiness.guard(vendor_id, "bank")  # the Bank details come before a drawdown
    if blocked:
        return blocked
    values, failed = _checked(new=True)
    if failed:
        return failed
    try:
        options = _options(vendor_id)
        sanction = next((s for s in options["sanctions"] if str(s["id"]) == str(values["sanctionId"])), None)
        if sanction is None:
            return jsonify({"error": "Choose one of your approved sanctions to draw from."}), 409
        # The product type is fixed by the sanction's first drawdown: a later one on the same sanction must be of that product (2026-12-04).
        fixed = _fixed_product(vendor_id, sanction, values.get("productType"))
        if fixed:
            return jsonify({"error": f"This sanction's drawdowns are of product type {fixed}. A later drawdown on it cannot change the product type."}), 409
        if values["amount"] > sanction["available"]:
            return jsonify({"error": "The amount is more than this sanction still allows you to draw."}), 409
        body = sap_loans.post("drawdown", _body_for_sap(values, sanction, sap_loans.customer(vendor_id)))
    except sap_client.SapError as err:
        log.warning("DRAWDOWN_SAP_FAILED vendor=%s: %s", vendor_id, err.code)
        payload, status = sap_loans.refusal(err, SEND_FAILED)
        return jsonify(payload), status
    drawdown = _drawdown(sap_loans.drawdown_item(body)) if isinstance(body, dict) and body else {}
    _audit("submitted", drawdown.get("id") or "", values)
    log.info("DRAWDOWN_SUBMITTED vendor=%s id=%s", vendor_id, drawdown.get("id"))
    return jsonify({"drawdown": drawdown or None}), 201


@bp.put("/vendors/me/drawdowns/<drawdown_id>")
@auth.vendor_required(auth.STAGE_ACTIVE)
@agreement_hold.write_guard
@agreement_hold.signed_guard
def resubmit_drawdown(drawdown_id):
    vendor_id = g.vendor["vendor_id"]
    blocked = customer_readiness.guard(vendor_id, "bank")  # the Bank details come before a drawdown
    if blocked:
        return blocked
    company, serial = sap_loans.key_of(drawdown_id)
    if not _ID.match(drawdown_id) or not company:
        return jsonify({"error": NOT_FOUND}), 404
    values, failed = _checked(new=False)
    if failed:
        return failed
    try:
        me = sap_loans.customer(vendor_id) or {}
        flt = f"{sap_loans.customer_filter('drawdown', me)} and CompanyCode eq {sap_loans.q(company)} and SrNo eq {sap_loans.q(serial)}"
        found = sap_loans.rows("drawdown", flt, top=1) if me.get("business_partner") else []
        if not found:
            return jsonify({"error": NOT_FOUND}), 404  # also another customer's request: it answers as one that does not exist
        row = found[0]
        # Returned = LAS's own status 04, or an open round with the customer (LAS moves the record's status itself, so either may come first).
        round_ = rejections.open_round(OBJ_TYPE, rejections.return_key(drawdown_id))
        if sap_loans.drawdown_item(row)["status"] != "04" and round_ is None:
            return jsonify({"error": "This drawdown request is no longer returned for correction, so it can't be changed."}), 409
        change = {"DrawdownAmount": str(values["amount"]) if "amount" in values else row.get("DrawdownAmount"),
                  "StartDate": values.get("startDate", row.get("StartDate")), "EndDate": values.get("endDate", row.get("EndDate")),
                  "Remark": values.get("remarks", ""), "Status": "01", "PortalStage": "maker",
                  "PortalRound": int(row.get("PortalRound") or 1) + 1, "PortalSubmittedAt": _now()}
        sap_loans.patch("drawdown", f"(CompanyCode={sap_loans.q(company)},SrNo={sap_loans.q(serial)})", change, row.get("@odata.etag") or "*")
        if round_ is not None:
            # The record first, the round's resubmit last (it closes the round, 03). A round with items must have them answered: SAP refuses otherwise.
            rejections.resubmit_round(OBJ_TYPE, rejections.return_key(drawdown_id), round_["round_no"], round_.get("etag"))
        updated = sap_loans.drawdown_item({**row, **change})
    except sap_client.SapError as err:
        log.warning("DRAWDOWN_SAP_FAILED vendor=%s: %s", vendor_id, err.code)
        payload, status = sap_loans.refusal(err, SEND_FAILED)
        return jsonify(payload), status
    _audit("resubmitted", drawdown_id, values)
    log.info("DRAWDOWN_RESUBMITTED vendor=%s id=%s", vendor_id, drawdown_id)
    return jsonify({"drawdown": _drawdown(updated)}), 200
