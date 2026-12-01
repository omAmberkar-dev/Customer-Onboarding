"""Collateral pledging after the customer signs the loan agreement, done by the portal itself.

As LAS Central did it (server/controllers/pledging.controller.mjs initiateAfterSignature, integrations/sap/sanction-agreement.mjs
recordSignature), now without it:

    1. T001 goes to SancStage 20 (agreement signed) with AgreementSignedOn, once (a sanction already past stage 10 is left alone);
    2. the body TPI takes is built from SAP: the application (T001), its collateral lines (T003, each with SAP's line number: TPI's key of
       the line), the security master (ISIN, product type) and the customer's demat id (T009);
    3. TPI's list is read: a record already held under the application's key is not sent again;
    4. the body is POSTed to TPI's pledging API (integrations/tpi_pledging.py).

Everything after the signature is best effort: the signature stands whatever happens here, and `after_signature` never raises. A failure is
logged and returned, so the caller can say so; `initiate` can be run again for the same application (it checks TPI first).

The body, per TPI's live records (2026-12-01):
    {CompanyCode, SanctionNo (the SAP SrNo), CustomerNo (the ten-digit business partner), CustomerName,
     Collateral: [{LineNo, CollateralType, Security, ISIN, DematNumber, Quantity, CollateralValue (one unit's value), TotalValue
                   (Quantity x CollateralValue), LTV (percent), MaxLoanAmount (TotalValue x LTV / 100)}]}
"""
import logging
from datetime import date
from decimal import Decimal, InvalidOperation

from portal.integrations import sap_client, tpi_pledging
from portal.services import sap_loans

log = logging.getLogger(__name__)

STAGE_OFFERED, STAGE_SIGNED = "10", "20"   # T001 SancStage (LAS: src/utils/sanctionAgreement.js SANC_STAGE)
MAX_LINES = 50
_HEADER = {"CompanyCode": "company code", "CustomerNo": "customer number", "CustomerName": "customer name"}
_LINE = {"LineNo": "line number", "CollateralType": "collateral type", "Security": "security", "ISIN": "ISIN", "Quantity": "quantity",
         "CollateralValue": "market rate", "LTV": "LTV"}


class PledgingRefused(Exception):
    """The application cannot be sent to TPI (data missing, or TPI refused); the message names why."""


def _dec(value):
    try:
        number = Decimal(str(value))
    except (InvalidOperation, TypeError):
        return None
    return number if number.is_finite() else None


def _money(number):
    return number.quantize(Decimal("0.01"))


def _unpadded(value):
    return str(value or "").strip().lstrip("0") or str(value or "").strip()


def build_body(t001, lines, origin_lines, securities, partner, demat_id):
    """The TPI body for one application. `lines` are its T003 rows, `origin_lines` its T051 rows, `securities` {security class: master row}."""
    product_of = {str(o.get("SecurityId") or ""): str(o.get("ProductType") or "") for o in origin_lines}
    collateral = []
    for line in sorted(lines, key=lambda l: str(l.get("LineNum") or "")):
        security = str(line.get("Security") or "").strip()
        master = securities.get(security) or {}
        quantity, rate, ltv = _dec(line.get("Quantity")), _dec(line.get("CollateralValue")), _dec(line.get("LtvPct"))
        unit = _money(rate) if rate is not None else None
        total = _money(quantity * unit) if quantity is not None and unit is not None else None
        collateral.append({
            "LineNo": str(line.get("LineNum") or "").strip(),
            "CollateralType": str(master.get("ProductType") or product_of.get(security) or "").strip(),
            "Security": security,
            "ISIN": str(master.get("Isin") or "").strip(),
            "DematNumber": str(demat_id or "").strip(),
            "Quantity": float(quantity) if quantity is not None else None,
            "CollateralValue": float(unit) if unit is not None else None,
            "TotalValue": float(total) if total is not None else None,
            "LTV": float(ltv) if ltv is not None else None,
            "MaxLoanAmount": float(_money(total * ltv / 100)) if total is not None and ltv is not None else None,
        })
    return {
        "CompanyCode": str(t001.get("CompanyCode") or "").strip(),
        "SanctionNo": _unpadded(t001.get("SrNo")),
        "CustomerNo": str(partner).strip().zfill(10) if str(partner or "").strip() else "",
        "CustomerName": str(t001.get("CustomerName") or "").strip(),
        "Collateral": collateral,
    }


def problems(body):
    """What the body lacks, one entry per place; empty when it can be sent (the rules LAS's tpi-collateral.mjs applies before it sends)."""
    def missing(value):
        return value is None or (value <= 0 if isinstance(value, (int, float)) else not str(value).strip())

    out = []
    head = [label for key, label in _HEADER.items() if missing(body.get(key))]
    if not body.get("SanctionNo"):
        head.append("request number")
    if head:
        out.append(", ".join(head))
    if not body["Collateral"]:
        out.append("collateral lines (the application has none)")
    for index, line in enumerate(body["Collateral"], start=1):
        gaps = [label for key, label in _LINE.items() if missing(line.get(key))]
        if (line.get("LTV") or 0) > 100:
            gaps.append("LTV above 100%")
        if gaps:
            out.append(f"collateral line {index}{' (' + line['Security'] + ')' if line.get('Security') else ''}: {', '.join(gaps)}")
    return out


def _held(listing, company, sr_no):
    """TPI's records under this application's key (company code + request number, leading zeros ignored)."""
    return [r for r in listing.get("records", []) if str(r.get("CompanyCode") or "").strip() == company and _unpadded(r.get("SanctionNo")) == _unpadded(sr_no)]


def initiate(vendor_id, company, sr_no):
    """Send application `company`/`sr_no` of this customer to TPI for pledging. Returns {"initiated": True, "body": ...}, or {"held": True} when TPI
    already holds a record for it (nothing is sent again). Raises PledgingRefused with the reason otherwise."""
    try:
        me = sap_loans.customer(vendor_id) or {}
        key = f"CompanyCode eq {sap_loans.q(company)} and SrNo eq {sap_loans.q(sr_no)}"
        found = sap_loans.rows("sanction", key, top=1)
        if not found or not me.get("business_partner"):
            raise PledgingRefused(f"SAP holds no application {company}-{sr_no} for this customer.")
        t001 = found[0]
        if str(t001.get("CustomerCode") or "").lstrip("0") != str(me["business_partner"]).lstrip("0"):
            raise PledgingRefused(f"Application {company}-{sr_no} is not this customer's.")
        lines = sap_loans.rows("sanction_line", key, top=MAX_LINES)
        origin_lines = sap_loans.rows("origin_line", key, top=MAX_LINES)
        securities = {}
        for line in lines:
            security = str(line.get("Security") or "").strip()
            if security and security not in securities:
                master = sap_loans.rows("security", f"SecurityClass eq {sap_loans.q(security)}", top=1)
                securities[security] = master[0] if master else {}
    except sap_client.SapError as err:
        raise PledgingRefused(f"SAP could not be read for the pledging request ({err.code}).") from err

    body = build_body(t001, lines, origin_lines, securities, me["business_partner"], me.get("demat_id"))
    gaps = problems(body)
    if gaps:
        raise PledgingRefused("The collateral cannot be sent to TPI. Missing or zero: " + "; ".join(gaps) + ".")
    try:
        if _held(tpi_pledging.read_list(), company, sr_no):
            return {"initiated": False, "held": True}
        tpi_pledging.post(body)
    except tpi_pledging.TpiPledgingError as err:
        raise PledgingRefused(str(err)) from err
    return {"initiated": True, "held": False, "body": body}


def mark_signed(company, sr_no, signed_on=None):
    """T001 to SancStage 20 with AgreementSignedOn, as LAS's recordSignature does once the signed copy is recorded. A sanction that is not at stage
    10 (already signed, expired, withdrawn) is left as it is. Returns True when it was written. Raises sap_client.SapError."""
    found = sap_loans.rows("sanction", f"CompanyCode eq {sap_loans.q(company)} and SrNo eq {sap_loans.q(sr_no)}", top=1)
    if not found or str(found[0].get("SancStage") or "").strip() != STAGE_OFFERED:
        return False
    sap_loans.patch("sanction", f"(CompanyCode={sap_loans.q(company)},SrNo={sap_loans.q(sr_no)})",
                    {"SancStage": STAGE_SIGNED, "AgreementSignedOn": signed_on or date.today().isoformat()}, found[0].get("@odata.etag") or "*")
    return True


def after_signature(vendor_id, agreement_id, signed_on=None):
    """Everything that follows a recorded signature, in LAS's order: the stage, then the pledging request. Never raises. Returns
    {"stage": bool, "pledging": {"initiated"/"held"/"error": ...}} for the log and the caller."""
    company, _, rest = str(agreement_id).partition("-")
    sr_no = rest.rpartition("-")[0]
    result = {"stage": False, "pledging": {"initiated": False}}
    try:
        result["stage"] = mark_signed(company, sr_no, signed_on)
    except sap_client.SapError as err:
        log.error("AGREEMENT_STAGE_NOT_WRITTEN vendor=%s application=%s-%s: %s %s", vendor_id, company, sr_no, err.code, err.detail)
    try:
        result["pledging"] = initiate(vendor_id, company, sr_no)
        outcome = "PLEDGING_HELD" if result["pledging"].get("held") else "PLEDGING_INITIATED"
        log.info("%s vendor=%s application=%s-%s", outcome, vendor_id, company, sr_no)
    except PledgingRefused as err:
        result["pledging"] = {"initiated": False, "error": str(err)}
        log.error("PLEDGING_NOT_INITIATED vendor=%s application=%s-%s: %s", vendor_id, company, sr_no, err)
    except Exception as err:  # noqa: BLE001 - the signature stands whatever goes wrong here
        result["pledging"] = {"initiated": False, "error": "unexpected error"}
        log.exception("PLEDGING_FAILED vendor=%s application=%s-%s: %s", vendor_id, company, sr_no, err)
    return result
