"""The Refund screen's data (2026-11-20): the refunds the bank approved for the signed-in customer, each with its Refund Details PDF.

    GET /vendors/me/refunds                      {refunds: [...], unavailable}, newest approval first
    GET /vendors/me/refunds/<ref>/pdf            the refund's PDF, inline; ?download=1 to save it

A refund is the approved subset of the refund requests in SAP (T054, status Approved, its receipt lines T055): there is no separate copy any more
(SAP-SCHEMA-PLAN §1 decision 7). Its PDF is the first attachment (T034 Seq 1) of the refund's communication (T033, type refund, application_ref =
the refund request's id), read from SAP DMS. The portal has no route that creates, changes or deletes one. Every read is bound to the
signed-in customer's id, so another customer's refund or PDF answers exactly as one that does not exist (404). A refund whose PDF is missing is
still listed, with `pdf: null`, and its PDF route answers 404 with a plain message; SAP that cannot be read answers `unavailable`, never an empty
list that would pass for "no refunds".
PROVISIONAL: the T054/T055/T033/T034 property names.
"""
import logging
import re
from urllib.parse import quote

from flask import Blueprint, Response, g, jsonify, request

from portal.core import auth
from portal.integrations import sap_client
from portal.services import sap_loans

log = logging.getLogger(__name__)

bp = Blueprint("customer_refunds", __name__)

MAX_ITEMS = 100
_REF = re.compile(r"^[A-Za-z0-9][\w-]{0,39}$")


def _split(value):
    return [part.strip() for part in str(value or "").split(",") if part.strip()]


def _comm_of(vendor_id, ref):
    """The customer's refund communication of one refund request, or None."""
    found = sap_loans.rows("comm", f"CustomerId eq {sap_loans.q(vendor_id)} and CommType eq 'refund' and ApplicationRef eq {sap_loans.q(ref)}", top=1, orderby="SentAt desc")
    return found[0] if found else None


def _pdf_attachment(comm):
    # The refund's first PDF, whatever its Seq is written as ("001" or "1"): SAP holds both forms.
    found = sap_loans.rows("comm_att", f"CommId eq {sap_loans.q(comm['CommId'])}", orderby="Seq asc", top=1) if comm else []
    return found[0] if found else None


def _refund(row, lines, comm, attachment):
    return {
        "id": row.get("RefundReqId"), "refundNo": row.get("RefundReqId"), "amount": float(row.get("Amount") or 0), "currency": row.get("Currency") or "INR",
        "refundDate": row.get("RefundDate"), "approvedAt": row.get("ApprovedAt"), "status": "Approved",
        "sanctionNos": sorted({str(l.get("SanctionNo")) for l in lines if l.get("SanctionNo")}),
        "drawdownNos": sorted({str(l.get("DisbursementNo")) for l in lines if l.get("DisbursementNo")}),
        "receipts": [{"receiptNo": l.get("ReceiptSrNo"), "receiptDate": l.get("ReceiptDate"), "utrNo": l.get("UtrNo"), "sanctionNo": l.get("SanctionNo"),
                      "disbursementNo": l.get("DisbursementNo"), "receiptAmount": float(l.get("ReceiptAmount") or 0),
                      "keptForDues": float(l.get("KeptForDues") or 0), "refundAmount": float(l.get("RefundAmount") or 0)} for l in lines],
        "notificationId": f"comm-{comm['CommId']}" if comm else None,
        "pdf": {"fileName": attachment.get("FileName"), "size": attachment.get("SizeBytes")} if attachment else None,
    }


def _flagged_refund(row):
    """A receipt LAS flagged for refund (T007 ZREFUND_FLAG = X, amount ZREFUND_AMT): listed as its own refund, with no PDF yet."""
    key = f"{row.get('CompanyCode')}-{row.get('SrNo')}"
    amount = float(row.get("ZrefundAmt") or 0)
    receipt = {"receiptNo": row.get("SrNo"), "receiptDate": row.get("ZrecDate"), "utrNo": row.get("UtrNo"), "sanctionNo": row.get("SanctionNo"),
               "disbursementNo": row.get("DisbursementNo"), "receiptAmount": float(row.get("Amount") or 0), "keptForDues": 0.0, "refundAmount": amount}
    return key, {
        "id": f"receipt-{key}", "refundNo": row.get("SrNo"), "amount": amount, "currency": row.get("Currency") or "INR",
        "refundDate": None, "approvedAt": None, "status": "Flagged by LAS", "source": "receipt",
        "sanctionNos": [str(row["SanctionNo"])] if row.get("SanctionNo") else [],
        "drawdownNos": [str(row["DisbursementNo"])] if row.get("DisbursementNo") else [],
        "receipts": [receipt], "notificationId": None, "pdf": None,
    }


@bp.get("/vendors/me/refunds")
@auth.vendor_required()
def my_refunds():
    vendor_id = g.vendor["vendor_id"]
    try:
        rows = sap_loans.rows("refund_req", f"CustomerId eq {sap_loans.q(vendor_id)} and Status eq 'Approved'", orderby="ApprovedAt desc", top=MAX_ITEMS)
        refunds, covered = [], set()
        for row in rows:
            lines = sap_loans.rows("refund_line", f"RefundReqId eq {sap_loans.q(row['RefundReqId'])}", orderby="LineNo asc", top=200)
            covered.update(f"{l.get('ReceiptCompanyCode')}-{l.get('ReceiptSrNo')}" for l in lines)
            comm = _comm_of(vendor_id, row["RefundReqId"])
            refunds.append(_refund(row, lines, comm, _pdf_attachment(comm)))
    except sap_client.SapError as err:
        log.warning("MY_REFUNDS_SAP_UNAVAILABLE vendor=%s: %s", vendor_id, err.code)
        return jsonify({"refunds": [], "unavailable": True}), 200
    # Receipts LAS flagged for refund. A failed read leaves the refund requests on screen rather than hiding them.
    try:
        customer = sap_loans.customer(vendor_id) or {}
        # The flag is read here, not filtered in SAP: a server-side `ZrefundFlag eq 'X'` returned the unflagged receipts instead (checked 2026-11-30).
        receipts = sap_loans.rows("receipt", sap_loans.customer_filter("receipt", customer), orderby="ZrecDate desc", top=500)
        for row in receipts:
            if str(row.get("ZrefundFlag") or "").strip() != "X":
                continue
            key, item = _flagged_refund(row)
            if key not in covered and item["amount"] > 0:
                refunds.append(item)
    except sap_client.SapError as err:
        log.warning("MY_REFUNDS_FLAGGED_UNAVAILABLE vendor=%s: %s", vendor_id, err.code)
    return jsonify({"refunds": refunds, "unavailable": False}), 200


@bp.get("/vendors/me/refunds/<ref>/pdf")
@auth.vendor_required()
def my_refund_pdf(ref):
    vendor_id = g.vendor["vendor_id"]
    if not _REF.match(ref or ""):
        return jsonify({"error": "We couldn't find that refund."}), 404
    try:
        # CustomerId and Approved in the filter: another customer's refund answers exactly as one that does not exist.
        found = sap_loans.rows("refund_req", f"CustomerId eq {sap_loans.q(vendor_id)} and Status eq 'Approved' and RefundReqId eq {sap_loans.q(ref)}", top=1)
        if not found:
            return jsonify({"error": "We couldn't find that refund."}), 404
        attachment = _pdf_attachment(_comm_of(vendor_id, ref))
        if attachment is None:
            log.warning("REFUND_PDF_MISSING vendor=%s refund=%s", vendor_id, ref)
            return jsonify({"error": "The Refund Details PDF isn't available for this refund yet. Please contact support."}), 404
        content, _, fetched = sap_loans.dms_content("comm_att", attachment.get("DocNumber"), attachment.get("DocVersion") or "00")
    except sap_client.SapError as err:
        log.warning("REFUND_PDF_SAP_UNAVAILABLE vendor=%s refund=%s: %s", vendor_id, ref, err.code)
        return jsonify({"error": "This refund's PDF can't be loaded right now. Please try again."}), 503
    name = attachment.get("FileName") or fetched or f"Refund_Details_{ref}.pdf"
    ascii_name = re.sub(r"[^\w.-]+", "_", name)
    disposition = "attachment" if request.args.get("download") in ("1", "true") else "inline"
    log.info("REFUND_PDF_SERVED vendor=%s refund=%s %s", vendor_id, ref, disposition)
    return Response(content, status=200, mimetype="application/pdf", headers={
        "Content-Disposition": f"{disposition}; filename=\"{ascii_name}\"; filename*=UTF-8''{quote(name)}",
        "Cache-Control": "private, no-store",
        "X-Content-Type-Options": "nosniff",
    })
