"""Refund requests a customer raises in the portal (2026-11-20).

The portal keeps no refund requests of its own: SAP is the record (T054 header, T055 receipt lines). The request is shape-checked here and created
in T054 (Source customer, Status Requested) with its lines in one deep create; LAS's maker forwards it to the checker or declines it, and SAP writes
the history and the refund.requested event. The checker's approval is listed by customer_refunds.py (the Refunds page); this module does not touch that.

Customer routes (signed in, active):
    GET  /vendors/me/refund-options    {receipts, asOf, notAvailable, unavailable}   the confirmed receipts with an unapplied amount not already claimed
    GET  /vendors/me/refund-requests   {requests, unavailable}                       SAP unreachable -> 200, [], unavailable true
    POST /vendors/me/refund-requests   {lines: [{receiptId, amount}], note} -> 201 {request}; SAP's 4xx words pass through with their status

The customer id is always the signed-in customer's, never taken from the request.
PROVISIONAL: the T054/T055 property names and the "refundable excess" rule (a confirmed receipt's amount not applied to dues and not claimed in an open
request): LAS recomputed it with its own allocation logic, which the portal cannot see; SAP's validations must refuse what the portal cannot.
"""
import logging
import re
from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation

from flask import Blueprint, g, jsonify, request

from portal.core import auth
from portal.integrations import sap_client
from portal.services import agreement_hold, sap_core, sap_loans

log = logging.getLogger(__name__)

bp = Blueprint("customer_refund_requests", __name__)

OBJ_TYPE = "REFUND_REQ"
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


def _claimed(customer_id):
    """{receipt id: amount} already claimed by this customer's open refund requests."""
    claimed = {}
    for request_row in sap_loans.rows("refund_req", f"CustomerId eq {sap_loans.q(customer_id)}", top=200):
        if str(request_row.get("Status")) not in OPEN:
            continue
        for line in sap_loans.rows("refund_line", f"RefundReqId eq {sap_loans.q(request_row['RefundReqId'])}", top=200):
            key = f"{line.get('ReceiptCompanyCode')}-{line.get('ReceiptSrNo')}"
            claimed[key] = claimed.get(key, 0.0) + float(line.get("RefundAmount") or 0)
    return claimed


def _options(customer, customer_id):
    """(receipts offered, receipts not offered with the reason). Raises sap_client.SapError."""
    claimed = _claimed(customer_id)
    offered, not_available = [], []
    for row in sap_loans.rows("receipt", sap_loans.customer_filter("receipt", customer), orderby="ZrecDate desc", top=500):
        item = sap_loans.receipt_item(row)
        if item["status"] != "confirmed" or item["unapplied"] <= 0:
            continue
        free = round(item["unapplied"] - claimed.get(item["receiptId"], 0.0), 2)
        if free <= 0:
            not_available.append({"receiptId": item["receiptId"], "srNo": item["receiptNo"], "date": item["paymentDate"], "amount": item["amount"],
                                  "reason": "This receipt is already in an open refund request."})
            continue
        # The fields the Refunds dialog reads (frontend RefundRequests.jsx): srNo, date, utrNo, dues, excess, open.
        offered.append({**item, "available": free, "refundable": free, "srNo": item["receiptNo"], "date": item["paymentDate"],
                        "utrNo": item["reference"], "dues": item["applied"], "excess": free, "open": False})
    return offered, not_available


def _request_item(row):
    return {"id": row.get("RefundReqId"), "status": row.get("Status"), "amount": float(row.get("Amount") or 0), "currency": row.get("Currency") or "INR",
            "note": row.get("Note") or None, "requestedAt": row.get("RequestedAt"), "source": row.get("Source"),
            "reason": row.get("Remarks") or None, "etag": row.get("@odata.etag")}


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
    return jsonify({"receipts": offered, "asOf": date.today().isoformat(), "notAvailable": not_available[:20], "outstanding": outstanding, "unavailable": False}), 200


@bp.get("/vendors/me/refund-requests")
@auth.vendor_required(auth.STAGE_ACTIVE)
def my_refund_requests():
    vendor_id = g.vendor["vendor_id"]
    try:
        rows = sap_loans.rows("refund_req", f"CustomerId eq {sap_loans.q(vendor_id)}", orderby="RequestedAt desc", top=200)
    except sap_client.SapError as err:
        log.warning("REFUND_REQUESTS_SAP_UNAVAILABLE vendor=%s: %s", vendor_id, err.code)
        return jsonify({"requests": [], "unavailable": True}), 200
    return jsonify({"requests": [_request_item(r) for r in rows], "unavailable": False}), 200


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
        lines = []
        for number, line in enumerate(values["lines"], start=1):
            receipt = by_id.get(line["receiptId"])
            if receipt is None:
                return jsonify({"error": "A receipt in your request can't be refunded right now."}), 409
            if line["amount"] > receipt["available"]:
                return jsonify({"error": "A refund amount is more than that receipt has left to refund."}), 409
            company, serial = sap_loans.key_of(line["receiptId"])
            lines.append({"LineNo": f"{number:03d}", "ReceiptCompanyCode": company, "ReceiptSrNo": serial, "ReceiptDate": receipt["paymentDate"],
                          "SanctionNo": receipt["sanctionNo"], "DisbursementNo": receipt["disbursementNo"], "UtrNo": receipt["reference"],
                          "ReceiptAmount": str(receipt["amount"]), "KeptForDues": str(round(receipt["amount"] - receipt["available"], 2)),
                          "RefundAmount": str(line["amount"])})
        created = sap_loans.post("refund_req", {
            "CompanyCode": lines[0]["ReceiptCompanyCode"], "AsOf": date.today().isoformat(), "BusinessPartner": customer["business_partner"],
            "CustomerId": str(vendor_id), "CustomerName": customer.get("vendor_legal_name") or "", "Amount": str(round(sum(l["amount"] for l in values["lines"]), 2)),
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
