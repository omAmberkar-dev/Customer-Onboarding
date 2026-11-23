"""The Refund screen's data (2026-11-20): the refunds the bank approved for the signed-in customer, each with its Refund Details PDF.

    GET /vendors/me/refunds                      {refunds: [...], unavailable}, newest approval first
    GET /vendors/me/refunds/<ref>/pdf            the refund's PDF, inline; ?download=1 to save it

A refund exists here only because LAS's checker approved it in SAP and then pushed it (notification_center.py, type refund): the record
(customer_refund) and the PDF (customer_notification_attachment, the very bytes emailed) are written with the notification in one
transaction. The portal has no route that creates, changes or deletes one. Every query is bound to the signed-in customer's vendor_id,
so another customer's refund or PDF answers exactly as one that does not exist (404). A refund whose PDF is missing is still listed, with
`pdf: null`, and its PDF route answers 404 with a plain message; a database that cannot be read answers 503 / `unavailable`, never an
empty list that would pass for "no refunds".
"""
import json
import logging
import re
from datetime import date, datetime
from urllib.parse import quote

from flask import Blueprint, Response, g, jsonify, request
from mysql.connector import Error as MySQLError

from portal.api.customer import customer_home
from portal.api.customer.notification_center import MAX_ITEMS, _table_missing
from portal.core import auth

log = logging.getLogger(__name__)

bp = Blueprint("customer_refunds", __name__)

_REF = re.compile(r"^[A-Za-z0-9][\w-]{0,39}$")


def _iso(value):
    if isinstance(value, datetime):
        return value.strftime("%Y-%m-%dT%H:%M:%S")
    if isinstance(value, date):
        return value.isoformat()
    return str(value) if value else None


def _receipts(raw):
    try:
        rows = json.loads(raw) if raw else []
    except (TypeError, ValueError):
        return []
    return rows if isinstance(rows, list) else []


def _split(value):
    return [part.strip() for part in str(value or "").split(",") if part.strip()]


def _refund(row, pdf):
    return {
        "id": row["refund_ref"], "refundNo": row["refund_ref"], "amount": float(row["amount"]), "currency": row["currency"] or "INR",
        "refundDate": _iso(row["refund_date"]), "approvedAt": _iso(row["approved_at"]), "status": row["status"] or "Approved",
        "sanctionNos": _split(row["sanction_nos"]), "drawdownNos": _split(row["drawdown_nos"]), "receipts": _receipts(row["receipts_json"]),
        "notificationId": f"comm-{row['notification_id']}", "pdf": pdf,
    }


def _refunds_reader(cursor, vendor_id):
    try:
        # Only this customer's own rows (vendor_id is the signed-in one's). The attachment is a LEFT JOIN: a refund without its PDF still lists.
        cursor.execute(
            "SELECT r.refund_ref, r.notification_id, r.amount, r.currency, r.refund_date, r.approved_at, r.status, r.sanction_nos, "
            "r.drawdown_nos, r.receipts_json, a.seq AS pdf_seq, a.file_name AS pdf_name, a.size_bytes AS pdf_size "
            "FROM customer_refund r LEFT JOIN customer_notification_attachment a ON a.notification_id = r.notification_id AND a.seq = 1 "
            "WHERE r.vendor_id = %s ORDER BY r.approved_at DESC, r.refund_id DESC LIMIT %s",
            (vendor_id, MAX_ITEMS),
        )
    except MySQLError as err:
        _table_missing(err, "refunds")
        raise
    return cursor.fetchall()


@bp.get("/vendors/me/refunds")
@auth.vendor_required()
def my_refunds():
    rows, ok = customer_home._read("refunds", lambda cursor: _refunds_reader(cursor, g.vendor["vendor_id"]))
    if not ok:
        return jsonify({"refunds": [], "unavailable": True}), 200
    refunds = [_refund(r, {"fileName": r["pdf_name"], "size": r["pdf_size"]} if r.get("pdf_seq") else None) for r in rows]
    return jsonify({"refunds": refunds, "unavailable": False}), 200


@bp.get("/vendors/me/refunds/<ref>/pdf")
@auth.vendor_required()
def my_refund_pdf(ref):
    vendor_id = g.vendor["vendor_id"]
    if not _REF.match(ref or ""):
        return jsonify({"error": "We couldn't find that refund."}), 404

    def reader(cursor):
        # vendor_id in the WHERE: another customer's refund answers exactly as one that does not exist.
        cursor.execute(
            "SELECT r.notification_id, a.file_name, a.content FROM customer_refund r "
            "LEFT JOIN customer_notification_attachment a ON a.notification_id = r.notification_id AND a.seq = 1 "
            "WHERE r.refund_ref = %s AND r.vendor_id = %s",
            (ref, vendor_id),
        )
        return cursor.fetchone()

    row, ok = customer_home._read("refund pdf", reader)
    if not ok:
        return jsonify({"error": "This refund's PDF can't be loaded right now. Please try again."}), 503
    if row is None:
        return jsonify({"error": "We couldn't find that refund."}), 404
    if not row.get("content"):
        log.warning("REFUND_PDF_MISSING vendor=%s refund=%s", vendor_id, ref)
        return jsonify({"error": "The Refund Details PDF isn't available for this refund yet. Please contact support."}), 404
    name = row["file_name"] or f"Refund_Details_{ref}.pdf"
    ascii_name = re.sub(r"[^\w.-]+", "_", name)
    disposition = "attachment" if request.args.get("download") in ("1", "true") else "inline"
    log.info("REFUND_PDF_SERVED vendor=%s refund=%s %s", vendor_id, ref, disposition)
    return Response(bytes(row["content"]), status=200, mimetype="application/pdf", headers={
        "Content-Disposition": f"{disposition}; filename=\"{ascii_name}\"; filename*=UTF-8''{quote(name)}",
        "Cache-Control": "private, no-store",
        "X-Content-Type-Options": "nosniff",
    })
