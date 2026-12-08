"""Refund requests a customer raises in the portal (2026-11-20).

The portal keeps no refund requests of its own: SAP is the record (T054 header, T055 receipt lines). The request is shape-checked here and created
in T054 (Source customer, Status Requested) with its lines in one deep create; LAS's maker forwards it to the checker or declines it, and SAP writes
the history and the refund.requested event. The checker's approval is listed by customer_refunds.py (the Refunds page); this module does not touch that.

Customer routes (signed in, active):
    GET  /vendors/me/refund-options    {receipts, asOf, notAvailable, unavailable}   the confirmed receipts with an excess (remaining) not already claimed
    GET  /vendors/me/refund-requests   {requests, unavailable}                       SAP unreachable -> 200, [], unavailable true
    POST /vendors/me/refund-requests   {lines: [{receiptId, amount}], note} -> 201 {request}; SAP's 4xx words pass through with their status

The customer id is always the signed-in customer's, never taken from the request.
PROVISIONAL: the T054/T055 property names. The "refundable excess" (remaining = held − dues it pays, LAS sap/prepayment.mjs receiptsOf) is
worked out here from SAP's T007 / T008 rows as of today in India; it leaves out the T012 priority order and carried advances, so SAP's validations
must still refuse what the portal cannot see.
"""
import logging
import re
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation

from flask import Blueprint, g, jsonify, request

from portal.core import auth
from portal.integrations import sap_client
from portal.services import agreement_hold, rejections, sap_core, sap_loans

log = logging.getLogger(__name__)

bp = Blueprint("customer_refund_requests", __name__)

OBJ_TYPE = "REFUND_REQ"
RETURNED_TEXT = "Returned for correction"
OPEN = ("Requested", "Pending", "Approving")
MAX_LINES = 50
MAX_ID = 60
MAX_NOTE = 500
MAX_AMOUNT = Decimal("1000000000000")
SEND_FAILED = "Your refund request could not be sent right now. Please try again in a little while."
_CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")


class Invalid(ValueError):
    """A customer value that cannot be accepted; the message is shown to the customer."""


def validate(data):
    """The values for SAP (without the customer), or Invalid."""
    if not isinstance(data, dict):
        raise Invalid("Request body must be JSON.")
    lines = data.get("lines")
    if not isinstance(lines, list) or not lines:
        raise Invalid("Choose at least one receipt to refund.")
    if len(lines) > MAX_LINES:
        raise Invalid(f"You can request a refund for at most {MAX_LINES} receipts at a time.")
    out, seen = [], set()
    for line in lines:
        if not isinstance(line, dict):
            raise Invalid("Each receipt needs a receipt and an amount.")
        receipt = line.get("receiptId")
        if not isinstance(receipt, str) or not receipt.strip() or len(receipt.strip()) > MAX_ID:
            raise Invalid("A receipt in your request is not valid.")
        receipt = receipt.strip()
        if receipt in seen:
            raise Invalid("Each receipt can appear only once in a request.")
        seen.add(receipt)
        raw = line.get("amount")
        if isinstance(raw, bool) or not isinstance(raw, (int, float, str)):
            raise Invalid("Each refund amount must be a number.")
        try:
            amount = Decimal(str(raw).strip())
        except InvalidOperation:
            raise Invalid("Each refund amount must be a number.") from None
        if not amount.is_finite():
            raise Invalid("Each refund amount must be a number.")
        if amount <= 0:
            raise Invalid("Each refund amount must be more than 0.")
        if amount > MAX_AMOUNT:
            raise Invalid("A refund amount is too large.")
        if amount != amount.quantize(Decimal("0.01")):
            raise Invalid("Refund amounts can have at most 2 decimal places.")
        out.append({"receiptId": receipt, "amount": float(amount)})
    values = {"lines": out}
    note = data.get("note")
    if note is not None and not isinstance(note, str):
        raise Invalid("The note must be text.")
    note = re.sub(r"[ \t]+", " ", _CONTROL.sub("", note or "")).strip()
    if len(note) > MAX_NOTE:
        raise Invalid(f"The note can be at most {MAX_NOTE} characters.")
    if note:
        values["note"] = note
    return values


def _claimed(customer_id, exclude=None):
    """{receipt id: amount} already claimed by this customer's open refund requests (`exclude`: the id of a request being corrected, whose own
    receipts do not count against it)."""
    claimed = {}
    for request_row in sap_loans.rows("refund_req", f"CustomerId eq {sap_loans.q(customer_id)}", top=200):
        if str(request_row.get("Status")) not in OPEN or request_row.get("RefundReqId") == exclude:
            continue
        for line in sap_loans.rows("refund_line", f"RefundReqId eq {sap_loans.q(request_row['RefundReqId'])}", top=200):
            key = f"{line.get('ReceiptCompanyCode')}-{line.get('ReceiptSrNo')}"
            claimed[key] = claimed.get(key, 0.0) + float(line.get("RefundAmount") or 0)
    return claimed


DUE_FLOWS = ("1110", "1120", "1130", "1140", "1200")  # principal and interest: LAS prepayment.mjs PRINCIPAL_FLOW_TYPES, INTEREST_FLOW_TYPE
INDIA = timezone(timedelta(hours=5, minutes=30))  # LAS works "as of today in India"; this server runs in UTC


def _today():
    return datetime.now(INDIA).date()


def _cents(value):
    return round(float(value or 0) * 100)


def _unpad(value):
    return re.sub(r"^0+(?=\d)", "", str(value or "").strip())


def _open_dues(customer):
    """The customer's open principal and interest dues a receipt can pay, as LAS's allocation queue sees them (allocation-queue.mjs eligible):
    due on or before today and something still open. Each: company, sanction, disbursement, pay date, open (paise).
    Not read here: the T012 priority order (only the order of pay-off changes, not the total a receipt takes) and carried advances."""
    today = _today().isoformat()
    dues = []
    for row in sap_loans.rows("due", sap_loans.customer_filter("due", customer), top=500):
        if str(row.get("Zflow") or "").strip() not in DUE_FLOWS:
            continue
        pay = str(row.get("ZpayDate") or row.get("ZdueDate") or "")[:10]
        if not pay or pay > today:
            continue
        open_paise = 0 if sap_loans._flag(row.get("ZaFull")) else max(_cents(row.get("Zamt")) - _cents(row.get("ZaAmt")), 0)
        if open_paise > 0:
            dues.append({"company": str(row.get("Zbukrs") or "").strip(), "sanction": _unpad(row.get("ZsanctionNo")),
                         "disbursement": _unpad(row.get("ZdisburseRfha")), "pay": pay, "open": open_paise})
    return sorted(dues, key=lambda d: (d["pay"], d["disbursement"]))


def _options(customer, customer_id, exclude=None):
    """(receipts offered, receipts not offered with the reason). Raises sap_client.SapError.

    The Refund screen's figures, as LAS's receiptsOf works them (sap/prepayment.mjs): a confirmed receipt holds its ZbAmt once allocation
    began, else its whole Amount (SAP's ZbAmt is the balance still held, not the part applied). The dues it would pay come first; what is left
    is its excess (`remaining`), the most it can refund. Receipts are taken oldest first, each against what the older ones left open."""
    claimed = _claimed(customer_id, exclude)
    dues = _open_dues(customer)
    rows = sorted(sap_loans.rows("receipt", sap_loans.customer_filter("receipt", customer), orderby="ZrecDate asc", top=500),
                  key=lambda r: (str(r.get("ZrecDate") or ""), str(r.get("SrNo") or "")))
    entries = []
    for row in rows:
        item = sap_loans.receipt_item(row)
        if item["status"] != "confirmed":
            continue
        balance = _cents(row.get("ZbAmt"))
        held = balance if balance > 0 else _cents(row.get("Amount"))
        company, sanction = str(row.get("CompanyCode") or "").strip(), _unpad(item["sanctionNo"])
        taken = 0
        for due in dues:  # every receipt takes from the same open dues, claimed or not: LAS does the same before it offers anything
            if taken >= held:
                break
            if due["company"] != company or (sanction and due["sanction"] != sanction):
                continue
            pay = min(due["open"], held - taken)
            due["open"] -= pay
            taken += pay
        entries.append({"item": item, "dues": taken, "remaining": held - taken})
    offered, not_available = [], []
    for entry in reversed(entries):  # newest first
        item, taken, left = entry["item"], entry["dues"], entry["remaining"]
        free = round(left / 100, 2)
        if free <= 0:
            continue
        # LAS (portal-refunds.mjs) takes a whole receipt into one open request: a receipt with any claim in flight is not offered at all.
        if claimed.get(item["receiptId"], 0.0) > 0:
            not_available.append({"receiptId": item["receiptId"], "srNo": item["receiptNo"], "date": item["paymentDate"], "amount": item["amount"],
                                  "reason": "This receipt is already in an open refund request."})
            continue
        # The fields the Refunds dialog reads (frontend RefundRequests.jsx): srNo, date, utrNo, dues, excess, open.
        offered.append({**item, "available": free, "refundable": free, "srNo": item["receiptNo"], "date": item["paymentDate"],
                        "utrNo": item["reference"], "applied": round(taken / 100, 2), "unapplied": free,
                        "dues": round(taken / 100, 2), "excess": free, "open": False})
    return offered, not_available


def _request_item(row):
    return {"id": row.get("RefundReqId"), "status": row.get("Status"), "amount": float(row.get("Amount") or 0), "currency": row.get("Currency") or "INR",
            "note": row.get("Note") or None, "requestedAt": row.get("RequestedAt"), "source": row.get("Source"),
            "reason": row.get("Remarks") or None, "etag": row.get("@odata.etag")}


def _lines_for(values, by_id):
    """(T055 rows for the request's lines, None) or (None, the refusal in the customer's words): each receipt must be one the customer may refund
    now and the amount no more than it has left. Amounts go as JSON numbers: SAP's parser rejects a decimal sent as a string ("Error while parsing an
    XML stream"), as the drawdown writes already do. `by_id` is {receipt id: offered receipt} (_options)."""
    lines = []
    for number, line in enumerate(values["lines"], start=1):
        receipt = by_id.get(line["receiptId"])
        if receipt is None:
            return None, "A receipt in your request can't be refunded right now."
        if line["amount"] > receipt["available"]:
            return None, "A refund amount is more than that receipt has left to refund."
        company, serial = sap_loans.key_of(line["receiptId"])
        lines.append({"LineNo": f"{number:03d}", "ReceiptCompanyCode": company, "ReceiptSrNo": serial, "ReceiptDate": receipt["paymentDate"],
                      "SanctionNo": receipt["sanctionNo"], "DisbursementNo": receipt["disbursementNo"], "UtrNo": receipt["reference"],
                      "ReceiptAmount": float(receipt["amount"]), "KeptForDues": round(receipt["dues"], 2),
                      "RefundAmount": float(line["amount"])})
    return lines, None


@bp.get("/vendors/me/refund-options")
@auth.vendor_required(auth.STAGE_ACTIVE)
def refund_options():
    vendor_id = g.vendor["vendor_id"]
    try:
        customer = sap_loans.customer(vendor_id) or {}
        offered, not_available = _options(customer, vendor_id) if customer.get("business_partner") else ([], [])
        # What the customer still owes on all loans (the same dues the loan pages show), shown beside the refund.
        outstanding = round(sum(sap_loans.due_item(row)["outstanding"] for row in sap_loans.rows("due", sap_loans.customer_filter("due", customer), top=500)), 2) if customer.get("business_partner") else 0.0
    except sap_client.SapError as err:
        log.warning("REFUND_OPTIONS_SAP_UNAVAILABLE vendor=%s: %s", vendor_id, err.code)
        return jsonify({"receipts": [], "asOf": None, "notAvailable": [], "outstanding": None, "unavailable": True}), 200
    return jsonify({"receipts": offered, "asOf": _today().isoformat(), "notAvailable": not_available[:20], "outstanding": outstanding, "unavailable": False}), 200


@bp.get("/vendors/me/refund-requests")
@auth.vendor_required(auth.STAGE_ACTIVE)
def my_refund_requests():
    vendor_id = g.vendor["vendor_id"]
    try:
        rows = sap_loans.rows("refund_req", f"CustomerId eq {sap_loans.q(vendor_id)}", orderby="RequestedAt desc", top=200)
        items = [_request_item(r) for r in rows]
        # An open round with the customer (T024, status 02) makes the request "Returned for correction", whatever its own status says: LAS moves
        # that itself. Keyed by the request's own id (LAS Central contract, 2026-12-07).
        rounds = rejections.open_rounds(OBJ_TYPE, [i["id"] for i in items])
    except sap_client.SapError as err:
        log.warning("REFUND_REQUESTS_SAP_UNAVAILABLE vendor=%s: %s", vendor_id, err.code)
        return jsonify({"requests": [], "unavailable": True}), 200
    returned = [i["id"] for i in items if i["id"] in rounds]
    lines = {}
    if returned:
        # The lines of a returned request, so the correction can be pre-filled (one query for all of them).
        try:
            for line in sap_loans.rows("refund_line", " or ".join(f"RefundReqId eq {sap_loans.q(i)}" for i in returned), top=500):
                lines.setdefault(line.get("RefundReqId"), []).append(
                    {"receiptId": f"{line.get('ReceiptCompanyCode')}-{line.get('ReceiptSrNo')}", "amount": float(line.get("RefundAmount") or 0), "_no": str(line.get("LineNo"))})
        except sap_client.SapError as err:
            log.warning("REFUND_REQUEST_LINES_UNAVAILABLE vendor=%s: %s", vendor_id, err.code)
    for item in items:
        round_ = rounds.get(item["id"])
        item["pushback"] = rejections.pushback_view(round_) if round_ else None
        if round_:
            own = sorted(lines.get(item["id"], []), key=lambda l: l["_no"])
            item.update(statusText=RETURNED_TEXT, reason=round_["overall_remark"] or item["reason"], lines=[{k: v for k, v in l.items() if k != "_no"} for l in own])
    return jsonify({"requests": items, "unavailable": False}), 200


@bp.post("/vendors/me/refund-requests")
@auth.vendor_required(auth.STAGE_ACTIVE)
@agreement_hold.write_guard
@agreement_hold.signed_guard
def submit_refund_request():
    vendor_id = g.vendor["vendor_id"]
    try:
        values = validate(request.get_json(silent=True))
    except Invalid as err:
        return jsonify({"error": str(err)}), 400
    try:
        customer = sap_loans.customer(vendor_id) or {}
        offered, _ = _options(customer, vendor_id) if customer.get("business_partner") else ([], [])
        by_id = {r["receiptId"]: r for r in offered}
        lines, refused = _lines_for(values, by_id)
        if refused:
            return jsonify({"error": refused}), 409
        created = sap_loans.post("refund_req", {
            "CompanyCode": lines[0]["ReceiptCompanyCode"], "AsOf": _today().isoformat(), "BusinessPartner": customer["business_partner"],
            "CustomerId": str(vendor_id), "CustomerName": customer.get("vendor_legal_name") or "", "Amount": round(sum(l["amount"] for l in values["lines"]), 2),
            "Currency": "INR", "Status": "Requested", "Source": "customer", "Note": values.get("note", ""),
            "RequestedAt": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")})
        # T054 / T055 are flat entities (no composition, SAP 2026-11-27): the header first, then one T055 row per line.
        refund_id = (created or {}).get("RefundReqId")
        if not refund_id:
            raise sap_client.SapError("SAP_NO_KEY", "We couldn't record your request. Please try again.", 502,
                                      "T054 answered without refund_req_id: SAP numbering for T054 is not live yet")
        try:
            for line in lines:
                sap_loans.post("refund_line", {"RefundReqId": refund_id, **line})
        except sap_client.SapError:
            try:  # the request is not complete: withdraw the header (best effort) so no half request is left for the checker
                sap_loans.delete("refund_req", f"(RefundReqId={sap_loans.q(refund_id)})", created.get("@odata.etag"))
            except sap_client.SapError as undo:
                log.error("REFUND_REQUEST_UNDO_FAILED id=%s: %s", refund_id, undo.code)
            raise
    except sap_client.SapError as err:
        log.warning("REFUND_REQUEST_SAP_FAILED vendor=%s: %s", vendor_id, err.code)
        payload, status = sap_loans.refusal(err, SEND_FAILED)
        return jsonify(payload), status
    row = _request_item(created) if isinstance(created, dict) and created else None
    try:
        sap_core.audit(OBJ_TYPE, (row or {}).get("id") or "", "requested", actor_role="customer",
                       after={"receipts": [l["receiptId"] for l in values["lines"]], "amount": sum(l["amount"] for l in values["lines"])})
    except sap_client.SapError as err:
        log.warning("REFUND_REQUEST_AUDIT_FAILED vendor=%s: %s", vendor_id, err.code)
    log.info("REFUND_REQUEST_SUBMITTED vendor=%s id=%s", vendor_id, (row or {}).get("id"))
    return jsonify({"request": row}), 201


@bp.put("/vendors/me/refund-requests/<request_id>")
@auth.vendor_required(auth.STAGE_ACTIVE)
@agreement_hold.write_guard
@agreement_hold.signed_guard
def resubmit_refund_request(request_id):
    """A refund request LAS returned to the customer, corrected and sent again (LAS Central contract, 2026-12-07): the lines and the note may change,
    with the checks of a new request (the request's own receipts do not count against it). It is the SAME request: its T055 lines are rewritten, T054
    gets the new amount and note and its status back to Requested, then the open round (REFUND_REQ, key = the request id) is closed with its resubmit
    action. 409 when the request has no open round or is not this customer's."""
    vendor_id = g.vendor["vendor_id"]
    not_returned = {"error": "This request is no longer waiting for your correction, so it can't be changed."}
    if not request_id or len(request_id) > MAX_ID or not re.fullmatch(r"[\w.-]+", request_id):
        return jsonify(not_returned), 409
    try:
        values = validate(request.get_json(silent=True))
    except Invalid as err:
        return jsonify({"error": str(err)}), 400
    try:
        found = sap_loans.rows("refund_req", f"RefundReqId eq {sap_loans.q(request_id)} and CustomerId eq {sap_loans.q(vendor_id)}", top=1)
        found = [r for r in found if str(r.get("Status")) == "Returned"]   # LAS's stored word for a returned request
        round_ = rejections.open_round(OBJ_TYPE, request_id) if found else None
        if not found or round_ is None:
            return jsonify(not_returned), 409   # another customer's request answers as one that is not returned
        row = found[0]
        customer = sap_loans.customer(vendor_id) or {}
        offered, _ = _options(customer, vendor_id, exclude=request_id) if customer.get("business_partner") else ([], [])
        lines, refused = _lines_for(values, {r["receiptId"]: r for r in offered})
        if refused:
            return jsonify({"error": refused}), 409
        # T055 is a flat entity: rows 1..n are updated in place (or created), then any row beyond n is deleted, so the request never has no lines.
        # SAP hands LINE_NO back without its leading zeros ("1" for the "001" that was written), so rows are matched by number and addressed
        # with the key exactly as SAP returned it; matching on the padded string made every line look new and the POST hit "key already in use".
        existing = {int(r.get("LineNo") or 0): r for r in sap_loans.rows("refund_line", f"RefundReqId eq {sap_loans.q(request_id)}", top=200)}
        for line in lines:
            old = existing.pop(int(line["LineNo"]), None)
            if old is None:
                sap_loans.post("refund_line", {"RefundReqId": request_id, **line})
            else:
                body = {k: v for k, v in line.items() if k != "LineNo"}
                sap_loans.patch("refund_line", f"(RefundReqId={sap_loans.q(request_id)},LineNo={sap_loans.q(old['LineNo'])})", body, old.get("@odata.etag") or "*")
        for old in existing.values():
            sap_loans.delete("refund_line", f"(RefundReqId={sap_loans.q(request_id)},LineNo={sap_loans.q(old['LineNo'])})", old.get("@odata.etag") or "*")
        header = {"Amount": round(sum(l["amount"] for l in values["lines"]), 2), "Note": values.get("note", ""), "Status": "Requested"}
        sap_loans.patch("refund_req", f"(RefundReqId={sap_loans.q(request_id)})", header, row.get("@odata.etag") or "*")
        # The round's resubmit last (it closes the round, 03): a failure before it leaves the round open, to be sent again.
        rejections.resubmit_round(OBJ_TYPE, request_id, round_["round_no"], round_.get("etag"))
        updated = _request_item({**row, **header})
    except sap_client.SapError as err:
        log.warning("REFUND_REQUEST_RESUBMIT_FAILED vendor=%s id=%s: %s", vendor_id, request_id, err.code)
        payload, status = sap_loans.refusal(err, SEND_FAILED)
        return jsonify(payload), status
    try:
        sap_core.audit(OBJ_TYPE, request_id, "resubmitted", actor_role="customer",
                       after={"receipts": [l["receiptId"] for l in values["lines"]], "amount": sum(l["amount"] for l in values["lines"]), "round": round_["round_no"]})
    except sap_client.SapError as err:
        log.warning("REFUND_REQUEST_AUDIT_FAILED vendor=%s: %s", vendor_id, err.code)
    log.info("REFUND_REQUEST_RESUBMITTED vendor=%s id=%s round=%s", vendor_id, request_id, round_["round_no"])
    return jsonify({"request": updated}), 200
