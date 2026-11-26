"""The Notification Center: every communication sent to the customer, in one place.

Two sources, one list:
  * LAS's communications (customer_notification): whenever LAS emails the customer a Sanction Memo, a Drawdown Memo,
    invoices or another notice, it also pushes the communication here (POST /las/notifications, with LAS's own key for it,
    source_key, so a repeated push changes nothing). LAS knows the customer by the PORTAL-<vendor id> it keeps on their SAP
    business partner, so a communication is never matched by email address or name.
  * Agreements (agreement_event): issued, renewed, signed... as the header bell reads them (notifications_feed.py).
Which ones the customer has read is kept in customer_notification_read, as for the bell (ids "comm-<n>" and "agr-<event>").

    POST /las/notifications                         (LAS, X-LAS-Key) one communication; 201, or 200 {"duplicate": true};
                                                    404 for an unknown portal_id; 503 while the table is missing (LAS retries)
    GET  /vendors/me/notification-center            {items, unread, counts, unavailable}, newest first; ?limit=10 for the latest ten; ?type=memo|invoice|email|agreement|receipt|allocation|drawdown|sanction|collateral|refund|closure&unread=1
    GET  /vendors/me/notification-center/<id>       one of the customer's own communications with its content (body, sanitised)
    GET  /vendors/me/notification-center/<id>/files/<n>   one of its PDFs as emailed; ?download=1 to save it
    POST /vendors/me/notification-center/read       {ids: [...]} or {all: true}

LAS's push (type memo | invoice | email | receipt | allocation | drawdown | sanction | collateral | refund | closure; receipt .. collateral have no PDF, their body is plain text; a collateral notice may carry the shortfall email as sent; a refund carries the Refund Details PDF and a `refund` record, see below):
{portal_id, source_key, type, subject, summary, body, sent_to, application_ref, sanction_no, drawdown_no, doc_kind,
doc_id, attachment, sent_at, sent_by, attachments, refund}. body is the email's content (plain text or HTML, kept as sent up to MAX_BODY
characters); HTML is sanitised (safe_html.py, a strict allowlist) every time it is returned, never trusted as stored.
attachments (2026-11-17) is the PDFs the email carried, [{file_name, content_type, content_base64}], the very bytes the customer
was sent: kept in customer_notification_attachment with the notification, in the same transaction, so a communication is never
kept without its PDF (customer_notification_attachment.sql). Only PDFs, at most MAX_FILES, MAX_FILE_BYTES each and
MAX_FILES_BYTES in all; anything else is refused (400), as LAS sends only what fits.

A refund (2026-11-20): LAS pushes it once the checker's approval has gone through in SAP, as type refund with application_ref = the refund
request's id (RF-xxxxxxxx), the Refund Details PDF and refund = {ref, amount, currency, date, approved_at, sanction_nos, drawdown_nos,
receipts: [{receiptNo, receiptDate, utrNo, sanctionNo, disbursementNo, receiptAmount, keptForDues, refundAmount}]}. The record is kept in
customer_refund (customer_refund.sql) in the same transaction as the notification and its PDF, so the Refund screen (customer_refunds.py)
only ever lists refunds LAS approved, once each (UNIQUE vendor_id + refund_ref, and the notification's own source_key), and the
notification opens that refund on the screen (/refunds?refund=<ref>). A refund push without its record is refused (400).

A loan closure (2026-11-23): type closure, application_ref = the customer's closure request id (CR-xxxxxxxx, or CLS-<company>-<no.> for a
closure LAS's maker started). LAS tells the customer when the checker approves it, when the maker declines it or the checker rejects it (with the
reason) and, once the steps after the approval are done, with the emailed Loan Closure Letter and No Dues Certificate as PDFs. The notification
opens /loan-closure?request=<id>, and the Loan Closure screen (customer_loan_closure.py) lists those PDFs on the request; they open through the
file route below, so nothing is kept twice. The record itself lives in LAS: the portal has no closure table.

A refund asked for or paid (2026-11-23) is also a type refund notice, keyed refund-requested:<company>-<RF id> or refund-paid:<company>-<RF id>, with
application_ref = the RF id and its PDF (the Refund Request, the Refund Payment Advice) but no `refund` record: it opens /refunds?refund=<RF id>, where
the request is listed, and the approved refund's own record and PDF come with the key refund:. Pledge, closure-initiated and collateral-unpledged
notices are type sanction / closure with their PDFs, kept as any other.

A communication's PDFs open from the copy kept here. One pushed before files were sent (no attachments) still opens its memo
or invoice through GET /vendors/me/loans/documents/<kind>/<id> (customer_journey.py), which asks LAS for it with the signed-in
customer's own id. Either way a customer can only ever open their own documents. The portal has no route that uploads, edits,
replaces or deletes a LAS memo or invoice: they are view and download only.
"""
import base64
import binascii
import hashlib
import json
import logging
import re
from datetime import date, datetime, timezone
from urllib.parse import quote

from flask import Blueprint, Response, g, jsonify, request
from mysql.connector import Error as MySQLError

from portal.core import auth
from portal.api.customer import customer_home
from portal.api.las import las_integration
from portal.api.customer import notifications_feed
from portal.core import safe_html
from portal.core.db import get_connection

log = logging.getLogger(__name__)

bp = Blueprint("notification_center", __name__)
las_bp = Blueprint("las_notifications", __name__, url_prefix="/las")
las_bp.before_request(las_integration._require_key)

# receipt / allocation / drawdown / sanction (2026-11-19): LAS tells the customer when their payment is recorded, decided or applied to
# their dues, when its maker or checker raises, changes, corrects, returns or turns down their drawdown or loan application, and when a
# collateral shortfall is notified or acted on (a sale of securities, collateral added, a repayment): type collateral.
TYPES = ("memo", "invoice", "email", "agreement", "receipt", "allocation", "drawdown", "sanction", "collateral", "refund", "closure")
DOC_KINDS = ("sanction", "drawdown", "invoice")
# Where a notification takes the customer: the screen and the very record (2026-11-19). LAS names the record in fields it already sends:
# a memo's doc_kind / doc_id and a drawdown's or sanction's application_ref are the journey's own ids (customer-journey.mjs rowId, the same
# ids the Drawdown Requests and Sanctions lists use), an invoice's doc_id is the invoice's id on the Invoice screen, a receipt's or
# allocation's number is in its source_key (receipt:<company>-<receipt no.>:...), and a collateral notice names its sanction.
# The link is only ever built from those, quoted, and answers the page alone when a field is missing; the pages open the record when
# it is the customer's own (their own data is all they can load), so a link to another customer's record opens nothing.
_RECEIPT_KEY = re.compile(r"^(?:receipt|allocation):[A-Za-z0-9]+-(\d{1,12}):")
_REF = re.compile(r"^[\w-]{1,200}$")
# The source key of LAS's Limit Monitoring alert (an email: the outstanding is above the updated maximum loan amount).
LIMIT_ALERT_KEY = "limit-alert:"


def _record_link(row):
    kind, doc_kind, doc_id = row["type"], row.get("doc_kind"), row.get("doc_id")
    ref = row.get("application_ref")
    safe = lambda value: quote(str(value), safe="")  # noqa: E731

    def with_ref(path, name, value):
        return f"{path}?{name}={safe(value)}" if value and _REF.match(str(value)) else path

    if kind in ("receipt", "allocation"):
        match = _RECEIPT_KEY.match(row.get("source_key") or "")
        return with_ref("/payments", "receipt", match.group(1) if match else None)
    if kind == "invoice" or doc_kind == "invoice":
        return with_ref("/invoices", "invoice", doc_id if doc_kind == "invoice" else None)
    if kind == "drawdown" or doc_kind == "drawdown":
        return with_ref("/drawdowns", "request", doc_id if doc_kind == "drawdown" else ref)
    if kind == "sanction" or doc_kind == "sanction":
        return with_ref("/loans", "sanction", doc_id if doc_kind == "sanction" else ref)
    if kind == "refund" or str(row.get("source_key") or "").startswith("refund"):
        return with_ref("/refunds", "refund", ref)
    if kind == "closure":
        return with_ref("/loan-closure", "request", ref)
    # A Limit Monitoring alert (LAS limit-monitor.mjs, an email keyed limit-alert:) opens the same collateral view as a shortfall notice.
    if kind == "collateral" or str(row.get("source_key") or "").startswith(LIMIT_ALERT_KEY):
        sanction = row.get("sanction_no")
        return "/loans?focus=collateral" + (f"&sanction_no={safe(sanction)}" if sanction and _REF.match(str(sanction)) else "")
    # Any other email: its application, when it names one, else the dashboard.
    return with_ref("/loans", "sanction", ref) if ref else "/home"


_KEY = re.compile(r"^[\w.:/|-]{1,160}$")
_DOC_ID = re.compile(r"^[\w-]{1,200}$")
# comm-<notification_id>, or agr-<agreement_id>-v<version>-<issued|signed> (from LAS Central, services/central_agreements.py)
_ID = re.compile(r"^(comm-\d{1,18}|agr-[A-Za-z0-9_-]{1,40}-v\d{1,6}-(issued|signed))$")
MAX_ITEMS = 500
MAX_IDS = 500
MAX_BODY = 200_000  # characters of an email's content kept (MEDIUMTEXT holds far more); a longer one is cut, never refused
_MISSING = (1146, 1054)  # no such table / no such column: customer_notification.sql has not been run on this database
_reported_missing = set()
TABLE_MISSING = "The Notification Center is not set up on the portal database yet; LAS should send this again later."


def _clip(value, limit):
    value = re.sub(r"\s+", " ", str(value)).strip() if value is not None else ""
    return value[:limit] or None


def _iso(value):
    if isinstance(value, datetime):
        return value.strftime("%Y-%m-%dT%H:%M:%S")
    if isinstance(value, date):
        return value.isoformat()
    return str(value) if value else None


def _table_missing(err, where):
    """True when err is a missing customer_notification table or column; logged once at error level, then quietly."""
    if getattr(err, "errno", None) not in _MISSING:
        return False
    if where not in _reported_missing:
        _reported_missing.add(where)
        log.error("NOTIFICATION_CENTER_TABLE_MISSING (%s): %s. Run customer_notification.sql and customer_notification_attachment.sql "
                  "on the portal database; until then "
                  "LAS's pushes are answered 503 so its outbox keeps them and retries.", where, err)
    else:
        log.debug("NOTIFICATION_CENTER_TABLE_MISSING (%s): %s", where, err)
    return True


MAX_FILES = 10
MAX_FILE_BYTES = 5 * 1024 * 1024
MAX_FILES_BYTES = 15 * 1024 * 1024
_UNSAFE_NAME = re.compile(r'[\\/\x00-\x1f\x7f"<>:|?*]+')


def _files(value):
    """The push's PDFs as [(file_name, content_type, bytes)], or raises ValueError saying what is wrong with them."""
    if value is None:
        return []
    if not isinstance(value, list) or len(value) > MAX_FILES:
        raise ValueError(f"attachments must be a list of at most {MAX_FILES} files.")
    files, total = [], 0
    for item in value:
        if not isinstance(item, dict):
            raise ValueError("Each attachment is {file_name, content_type, content_base64}.")
        name = _UNSAFE_NAME.sub("_", str(item.get("file_name") or "")).strip()[:255]
        if not name:
            raise ValueError("Each attachment needs its file_name.")
        if str(item.get("content_type") or "").strip().lower() != "application/pdf":
            raise ValueError("Only PDF attachments are kept (content_type application/pdf).")
        try:
            content = base64.b64decode(str(item.get("content_base64") or ""), validate=True)
        except (binascii.Error, ValueError):
            raise ValueError(f"{name}: content_base64 is not base64.") from None
        if not content.startswith(b"%PDF-"):
            raise ValueError(f"{name} is not a PDF.")
        if len(content) > MAX_FILE_BYTES:
            raise ValueError(f"{name} is over {MAX_FILE_BYTES // (1024 * 1024)} MB.")
        total += len(content)
        if total > MAX_FILES_BYTES:
            raise ValueError(f"The attachments are over {MAX_FILES_BYTES // (1024 * 1024)} MB in all.")
        files.append((name, "application/pdf", content))
    return files


def _body(value):
    """The email's content as sent: kept whole (not whitespace-collapsed) up to MAX_BODY characters."""
    if value is None:
        return None
    body = str(value).replace("\x00", "").strip()
    return body[:MAX_BODY] or None


PLAIN_REFUND_KEYS = ("refund-requested:", "refund-paid:", "refund-forwarded:")
_REFUND_REF = re.compile(r"^[A-Za-z0-9][\w-]{0,39}$")
_RECEIPT_FIELDS = ("receiptNo", "receiptDate", "utrNo", "sanctionNo", "disbursementNo")
_RECEIPT_AMOUNTS = ("receiptAmount", "keptForDues", "refundAmount")
MAX_REFUND_RECEIPTS = 50


def _money(value, name, positive=False):
    try:
        amount = round(float(value), 2)
    except (TypeError, ValueError):
        raise ValueError(f"refund.{name} must be an amount.") from None
    if amount != amount or amount in (float("inf"), float("-inf")) or amount < 0 or (positive and amount == 0) or amount > 10**13:
        raise ValueError(f"refund.{name} must be {'more than 0' if positive else 'an amount of 0 or more'}.")
    return amount


def _refund(value, application_ref):
    """The push's refund record, cleaned, or raises ValueError saying what is wrong. Its ref is the notification's application_ref."""
    if not isinstance(value, dict):
        raise ValueError("A refund notification carries its refund record: refund = {ref, amount, date, approved_at, receipts}.")
    ref = str(value.get("ref") or "").strip()
    if not _REFUND_REF.match(ref) or ref != (application_ref or "").strip():
        raise ValueError("refund.ref is the refund request's id and must equal application_ref.")
    currency = str(value.get("currency") or "INR").strip().upper()
    if not re.fullmatch(r"[A-Z]{3}", currency):
        raise ValueError("refund.currency must be a 3-letter code.")
    raw = value.get("receipts")
    if not isinstance(raw, list) or not raw or len(raw) > MAX_REFUND_RECEIPTS or not all(isinstance(r, dict) for r in raw):
        raise ValueError(f"refund.receipts must be a list of 1 to {MAX_REFUND_RECEIPTS} receipts.")
    receipts = []
    for r in raw:
        row = {name: _clip(r.get(name), 40) or "" for name in _RECEIPT_FIELDS}
        row.update({name: _money(r.get(name) or 0, f"receipts.{name}") for name in _RECEIPT_AMOUNTS})
        receipts.append(row)
    try:
        approved_at = _sent_at(value.get("approved_at"))
        day = str(value.get("date") or "").strip()
        refund_date = date.fromisoformat(day[:10]) if day else None
    except ValueError:
        raise ValueError("refund.approved_at and refund.date must be ISO dates.") from None
    joined = lambda name: _clip(", ".join(str(x).strip() for x in value.get(name) or [] if str(x).strip()), 300)  # noqa: E731
    return {"ref": ref, "amount": _money(value.get("amount"), "amount", positive=True), "currency": currency, "date": refund_date,
            "approved_at": approved_at, "sanction_nos": joined("sanction_nos"), "drawdown_nos": joined("drawdown_nos"),
            "receipts": json.dumps(receipts, separators=(",", ":"))}


class _Db:
    def __enter__(self):
        self.conn = get_connection()
        self.cursor = self.conn.cursor(dictionary=True)
        return self.conn, self.cursor

    def __exit__(self, *exc):
        try:
            self.cursor.close()
        finally:
            self.conn.close()


# --- LAS pushes a communication ---------------------------------------------------------------------------------------

def _sent_at(value):
    if not value:
        return datetime.utcnow().replace(microsecond=0)
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        raise ValueError("sent_at must be an ISO date-time.") from None
    if parsed.tzinfo is not None:  # stored as UTC without a zone, like the database's CURRENT_TIMESTAMP
        parsed = parsed.astimezone(timezone.utc).replace(tzinfo=None)
    return parsed.replace(microsecond=0)


@las_bp.post("/notifications")
def receive():
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify({"error": "Request body must be JSON"}), 400
    portal_id = str(data.get("portal_id") or "").strip()
    source_key = str(data.get("source_key") or "").strip()
    kind = str(data.get("type") or "").strip().lower()
    subject = _clip(data.get("subject"), 300)
    doc_kind = str(data.get("doc_kind") or "").strip().lower() or None
    doc_id = str(data.get("doc_id") or "").strip() or None
    if not portal_id.isdigit():
        return jsonify({"error": "portal_id must be the portal customer's id."}), 400
    if not _KEY.match(source_key):
        return jsonify({"error": "source_key is required (letters, digits and . : / | - _ only, up to 160)."}), 400
    if kind not in TYPES:
        return jsonify({"error": f"type must be one of {', '.join(TYPES)}."}), 400
    if not subject:
        return jsonify({"error": "subject is required."}), 400
    if (doc_kind is None) != (doc_id is None) or (doc_kind and (doc_kind not in DOC_KINDS or not _DOC_ID.match(doc_id))):
        return jsonify({"error": "doc_kind (sanction | drawdown | invoice) and doc_id go together."}), 400
    try:
        sent_at = _sent_at(data.get("sent_at"))
    except ValueError as err:
        return jsonify({"error": str(err)}), 400
    raw_body = data.get("body")
    if raw_body is not None and not isinstance(raw_body, str):
        return jsonify({"error": "body must be the email's content as text or HTML."}), 400
    body = _body(raw_body)
    try:
        files = _files(data.get("attachments"))
    except ValueError as err:
        return jsonify({"error": str(err)}), 400
    if raw_body and len(raw_body.strip()) > MAX_BODY:
        log.warning("NOTIFICATION_BODY_CUT portal=%s key=%s: %s characters kept of %s", portal_id, source_key, MAX_BODY, len(raw_body))
    refund = None
    # A refund that was only requested or only paid (2026-11-23: refund-requested: / refund-paid:) is a notice with its PDF and no record: the
    # Refund screen lists approved refunds, which come with theirs; every other refund push is refused without its record, as before.
    if kind == "refund" and not (data.get("refund") is None and source_key.startswith(PLAIN_REFUND_KEYS)):
        try:
            refund = _refund(data.get("refund"), _clip(data.get("application_ref"), 40))
        except ValueError as err:
            return jsonify({"error": str(err)}), 400
    summary = _clip(data.get("summary"), 1000)
    if not summary and body:  # older LAS builds send a summary; a body alone still gives the list its one-line preview
        summary = _clip(safe_html.text_of(body) if safe_html.is_html(body) else body, 1000)

    try:
        with _Db() as (conn, cursor):
            cursor.execute("SELECT vendor_id FROM vendor WHERE vendor_id = %s", (int(portal_id),))
            if cursor.fetchone() is None:
                return jsonify({"error": f"No portal customer {portal_id}."}), 404
            try:
                cursor.execute(
                    "INSERT INTO customer_notification (vendor_id, source_key, type, subject, summary, body, sent_to, application_ref, "
                    "sanction_no, drawdown_no, doc_kind, doc_id, attachment, sent_at, sent_by) "
                    "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
                    (int(portal_id), source_key, kind, subject, summary, body, _clip(data.get("sent_to"), 200),
                     _clip(data.get("application_ref"), 40), _clip(data.get("sanction_no"), 40), _clip(data.get("drawdown_no"), 40),
                     doc_kind, doc_id, _clip(data.get("attachment"), 300), sent_at, _clip(data.get("sent_by"), 100)),
                )
                notification_id = cursor.lastrowid
                # The PDFs with the notification, in its transaction: a communication is never kept without them.
                for seq, (name, content_type, content) in enumerate(files, start=1):
                    cursor.execute(
                        "INSERT INTO customer_notification_attachment (notification_id, seq, file_name, content_type, size_bytes, "
                        "sha256, content) VALUES (%s, %s, %s, %s, %s, %s, %s)",
                        (notification_id, seq, name, content_type, len(content), hashlib.sha256(content).hexdigest(), content),
                    )
                if refund:  # the Refund screen's record, in the same transaction: never one without the other
                    cursor.execute(
                        "INSERT INTO customer_refund (vendor_id, notification_id, refund_ref, amount, currency, refund_date, approved_at, "
                        "status, sanction_nos, drawdown_nos, receipts_json) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
                        (int(portal_id), notification_id, refund["ref"], refund["amount"], refund["currency"], refund["date"],
                         refund["approved_at"], "Approved", refund["sanction_nos"], refund["drawdown_nos"], refund["receipts"]),
                    )
                conn.commit()
            except MySQLError as err:
                conn.rollback()
                if getattr(err, "errno", None) == 1062:
                    return jsonify({"duplicate": True}), 200
                raise
    except MySQLError as err:
        if _table_missing(err, "receive"):
            return jsonify({"error": TABLE_MISSING}), 503
        # Anything else on the database is passing too (a lost connection, a lock): 503 so LAS's outbox retries it.
        log.error("NOTIFICATION_NOT_KEPT portal=%s key=%s: %s", portal_id, source_key, err)
        return jsonify({"error": "The communication could not be kept right now; LAS should send it again later."}), 503
    log.info("NOTIFICATION_RECEIVED portal=%s type=%s key=%s files=%s", portal_id, kind, source_key, len(files))
    return jsonify({"id": f"comm-{notification_id}"}), 201


# --- the customer's list ----------------------------------------------------------------------------------------------

# The nine subsections of the Notification Center (2026-11-23), worked out here from what LAS sent, so every document lands in one place and
# only one: sanction (Sanction Memo), disbursement (Disbursement Memo), agreement, invoice, receipt, refund, limit = Limit Monitoring (the
# shortfall, collateral sales and additions), prepayment, closure. A notice of another kind (a plain email) has no subsection and shows only
# under All.
CATEGORIES = ("sanction", "disbursement", "agreement", "invoice", "receipt", "refund", "limit", "prepayment", "closure")


def _category(kind, source_key=None, doc_kind=None):
    # Sanction Memo and Disbursement Memo are kept apart (2026-11-23, nine subsections): a memo by the document it carries (doc_kind), else by its
    # key; the sanction events (pledge successful, a loan application's steps) sit with the Sanction Memo, the drawdown events (loan paid, a
    # drawdown's steps) with the Disbursement Memo. Agreement and Invoice have their own.
    # A refund told as a plain email (before refunds had their own notice type, 2026-11-20) is still a refund: its key says so.
    if str(source_key or "").startswith("refund"):
        return "refund"
    # The Limit Monitoring alert is an email by type; its key puts it where the shortfall notices already are (2026-11-24).
    if str(source_key or "").startswith(LIMIT_ALERT_KEY):
        return "limit"
    if kind == "memo":
        drawdown = doc_kind == "drawdown" or (doc_kind is None and str(source_key or "").startswith("drawdown"))
        return "disbursement" if drawdown else "sanction"
    if kind == "sanction":
        return "sanction"
    if kind == "drawdown":
        return "disbursement"
    if kind == "agreement":
        return "agreement"
    if kind == "invoice":
        return "invoice"
    if kind in ("receipt", "allocation"):
        return "receipt"
    if kind == "refund":
        return "refund"
    if kind == "closure":
        return "closure"
    if kind == "collateral":
        # A repayment by prepayment (portal-events.mjs collateral-repayment:) is the Prepayment subsection; the rest is Limit Monitoring.
        return "prepayment" if str(source_key or "").startswith("collateral-repayment") else "limit"
    return None


_STEP_KEY = re.compile(r"^(?:sanction|drawdown):[^:]*:([a-z_]+):")


def _step_of(row):
    """The workflow step a pushed sanction / drawdown notice tells (LAS portal-events.mjs: raised, updated, resubmitted, rejected,
    returned), read from its source key; None for any other notice. The bell leaves out its own item for a step LAS has pushed."""
    # The Maker's send of a refund request to the Checker (LAS portal-refunds.mjs): refund-forwarded:<company>-<request id>.
    if row.get("type") == "refund":
        return "forwarded" if str(row.get("source_key") or "").startswith("refund-forwarded:") else None
    if row.get("type") not in ("sanction", "drawdown"):
        return None
    found = _STEP_KEY.match(str(row.get("source_key") or ""))
    return found.group(1) if found else None


def _communication(row):
    document = {"kind": row["doc_kind"], "id": row["doc_id"]} if row.get("doc_kind") and row.get("doc_id") else None
    return {
        "id": f"comm-{row['notification_id']}", "type": row["type"], "subject": row["subject"], "summary": row.get("summary"),
        "at": _iso(row["sent_at"]), "sentTo": row.get("sent_to"), "applicationRef": row.get("application_ref"),
        "sanctionNo": row.get("sanction_no"), "drawdownNo": row.get("drawdown_no"), "attachment": row.get("attachment"),
        "document": document, "hasBody": bool(row.get("has_body")), "files": [], "link": _record_link(row), "source": "LAS",
        "category": _category(row["type"], row.get("source_key"), row.get("doc_kind")),
        "step": _step_of(row),
    }


def _files_of(vendor_id, notification_id=None):
    """{notification_id: [{index, fileName, size}]} of this customer's kept PDFs (no content); {} when they can't be read,
    so the list still loads (a communication then opens its document from LAS, as before files were kept)."""
    def reader(cursor):
        sql = ("SELECT a.notification_id, a.seq, a.file_name, a.size_bytes FROM customer_notification_attachment a "
               "JOIN customer_notification n ON n.notification_id = a.notification_id WHERE n.vendor_id = %s")
        params = [vendor_id]
        if notification_id is not None:
            sql += " AND a.notification_id = %s"
            params.append(notification_id)
        cursor.execute(sql + " ORDER BY a.notification_id, a.seq", tuple(params))
        return cursor.fetchall()

    rows, ok = customer_home._read("communication files", reader)
    found = {}
    for row in (rows or []) if ok else []:
        found.setdefault(row["notification_id"], []).append({"index": row["seq"], "fileName": row["file_name"], "size": row["size_bytes"]})
    return found


def _one_notice_per_agreement(rows):
    """The agreement rows the Notification Center lists (2026-11-26, human): once an agreement is signed its one notice is "signed", shown once;
    the "issued" notice of that same agreement version is dropped (it only asked for the signature just given). Until it is signed, "issued"
    is the one shown. Declined and withdrawn stay as they are."""
    signed = {(r["agreement_no"], r.get("version")) for r in rows if r["event_type"] == "signed"}
    seen, kept = set(), []
    for r in sorted(rows, key=lambda r: str(r["created_at"]), reverse=True):
        key = (r["agreement_no"], r.get("version"), r["event_type"])
        if r["event_type"] == "issued" and (r["agreement_no"], r.get("version")) in signed:
            continue
        if key in seen:
            continue
        seen.add(key)
        kept.append(r)
    return kept


def _agreement(row, stage):
    _, _, title = notifications_feed.AGREEMENT_EVENTS[row["event_type"]]
    to = "/agreement" if stage == auth.STAGE_AGREEMENT else "/agreements"
    return {
        "id": f"agr-{row['event_id']}", "type": "agreement", "subject": title.format(no=row["agreement_no"]),
        "summary": f"Version {row['version']}" if row.get("version") else None, "at": _iso(row["created_at"]), "sentTo": None,
        "applicationRef": None, "sanctionNo": None, "drawdownNo": None, "attachment": None, "document": None, "hasBody": False,
        "link": to, "source": "Portal", "category": "agreement",
    }


_COLUMNS = ("notification_id, source_key, type, subject, summary, sent_to, application_ref, sanction_no, drawdown_no, doc_kind, doc_id, "
            "attachment, sent_at, (body IS NOT NULL AND body <> '') AS has_body")


def _communications_reader(cursor, vendor_id):
    # Only ever this customer's own rows (vendor_id is the signed-in one's).
    try:
        cursor.execute(
            f"SELECT {_COLUMNS} FROM customer_notification WHERE vendor_id = %s ORDER BY sent_at DESC, notification_id DESC LIMIT %s",
            (vendor_id, MAX_ITEMS),
        )
    except MySQLError as err:
        _table_missing(err, "list")
        raise
    return cursor.fetchall()


def _content(body):
    """(content, format): a whole HTML page as sent ("document", shown in a sandboxed frame), sanitised HTML ("html"), or plain
    text as it was sent ("text")."""
    if not body:
        return None, None
    if safe_html.is_document(body):
        return body, "document"
    if safe_html.is_html(body):
        return safe_html.sanitise(body), "html"
    return body, "text"


@bp.get("/vendors/me/notification-center")
@auth.vendor_required()
def my_notifications():
    vendor_id, stage = g.vendor["vendor_id"], g.vendor["stage"]
    items, unavailable = [], []

    communications, ok = customer_home._read("communications", lambda cursor: _communications_reader(cursor, vendor_id))
    if ok:
        files = _files_of(vendor_id) if communications else {}
        for row in communications:
            item = _communication(row)
            item["files"] = files.get(row["notification_id"], [])
            items.append(item)
    else:
        unavailable.append("communications")

    agreements, ok = customer_home._read("agreements", lambda cursor: notifications_feed._agreement_reader(cursor, vendor_id))
    if ok:
        items += [_agreement(row, stage) for row in _one_notice_per_agreement(agreements) if row["event_type"] in notifications_feed.AGREEMENT_EVENTS]
    else:
        unavailable.append("agreements")

    read = notifications_feed._read_ids(vendor_id)
    for item in items:
        item["read"] = read is not None and item["id"] in read
    items.sort(key=lambda item: item["at"] or "", reverse=True)

    counts = {kind: sum(1 for item in items if item["type"] == kind) for kind in TYPES}
    unread = sum(1 for item in items if not item["read"])
    category_counts = {c: sum(1 for item in items if item["category"] == c) for c in CATEGORIES}
    category_unread = {c: sum(1 for item in items if item["category"] == c and not item["read"]) for c in CATEGORIES}
    kind = (request.args.get("type") or "").lower()
    if kind in TYPES:
        items = [item for item in items if item["type"] == kind]
    category = (request.args.get("category") or "").lower()
    if category in CATEGORIES:
        items = [item for item in items if item["category"] == category]
    if request.args.get("unread") in ("1", "true"):
        items = [item for item in items if not item["read"]]
    # The header's Notifications panel asks for the latest few (?limit=10): the newest first, `unread` still every unread one.
    if (request.args.get("limit") or "").isdigit() and 0 < int(request.args["limit"]) <= MAX_ITEMS:
        items = items[:int(request.args["limit"])]
    return jsonify({"items": items, "unread": unread, "counts": counts, "categoryCounts": category_counts, "categoryUnread": category_unread, "readState": read is not None, "unavailable": unavailable}), 200


@bp.get("/vendors/me/notification-center/<item_id>")
@auth.vendor_required()
def my_notification(item_id):
    vendor_id = g.vendor["vendor_id"]
    match = re.fullmatch(r"comm-(\d{1,18})", item_id or "")
    if not match:
        return jsonify({"error": "We couldn't find that notification."}), 404

    def reader(cursor):
        try:
            # vendor_id in the WHERE: another customer's id answers exactly as one that does not exist.
            cursor.execute(f"SELECT {_COLUMNS}, body FROM customer_notification WHERE notification_id = %s AND vendor_id = %s",
                           (int(match.group(1)), vendor_id))
        except MySQLError as err:
            _table_missing(err, "item")
            raise
        return cursor.fetchone()

    row, ok = customer_home._read("communications", reader)
    if not ok:
        return jsonify({"error": "Your notifications can't be loaded right now. Please try again."}), 503
    if row is None:
        return jsonify({"error": "We couldn't find that notification."}), 404
    item = _communication(row)
    item["files"] = _files_of(vendor_id, row["notification_id"]).get(row["notification_id"], [])
    item["body"], item["bodyFormat"] = _content(row.get("body"))
    read = notifications_feed._read_ids(vendor_id)
    item["read"] = read is not None and item["id"] in read
    return jsonify(item), 200


@bp.get("/vendors/me/notification-center/<item_id>/files/<int:index>")
@auth.vendor_required()
def my_notification_file(item_id, index):
    """One PDF LAS emailed with one of the customer's own communications, the very bytes sent; inline, or ?download=1."""
    vendor_id = g.vendor["vendor_id"]
    match = re.fullmatch(r"comm-(\d{1,18})", item_id or "")
    if not match:
        return jsonify({"error": "We couldn't find that document."}), 404

    def reader(cursor):
        # vendor_id in the WHERE: another customer's file answers exactly as one that does not exist.
        cursor.execute(
            "SELECT a.file_name, a.content_type, a.content FROM customer_notification_attachment a "
            "JOIN customer_notification n ON n.notification_id = a.notification_id "
            "WHERE a.notification_id = %s AND a.seq = %s AND n.vendor_id = %s",
            (int(match.group(1)), index, vendor_id),
        )
        return cursor.fetchone()

    row, ok = customer_home._read("communication files", reader)
    if not ok:
        return jsonify({"error": "This document can't be loaded right now. Please try again."}), 503
    if row is None:
        return jsonify({"error": "We couldn't find that document."}), 404
    name = row["file_name"] or f"document-{index}.pdf"
    ascii_name = re.sub(r"[^\w.-]+", "_", name)
    disposition = "attachment" if request.args.get("download") in ("1", "true") else "inline"
    log.info("NOTIFICATION_FILE_SERVED vendor=%s item=%s file=%s %s", vendor_id, item_id, index, disposition)
    return Response(bytes(row["content"]), status=200, mimetype="application/pdf", headers={
        "Content-Disposition": f"{disposition}; filename=\"{ascii_name}\"; filename*=UTF-8''{quote(name)}",
        "Cache-Control": "private, no-store",
        "X-Content-Type-Options": "nosniff",
    })


@bp.post("/vendors/me/notification-center/read")
@auth.vendor_required()
def mark_read():
    vendor_id = g.vendor["vendor_id"]
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify({"error": "Request body must be JSON"}), 400
    if data.get("all") is True:
        communications, _ = customer_home._read("communications", lambda cursor: _communications_reader(cursor, vendor_id))
        agreements, _ = customer_home._read("agreements", lambda cursor: notifications_feed._agreement_reader(cursor, vendor_id))
        ids = [f"comm-{row['notification_id']}" for row in communications or []] + [f"agr-{row['event_id']}" for row in agreements or []]
    else:
        ids = data.get("ids")
        if not isinstance(ids, list) or not ids or len(ids) > MAX_IDS or not all(isinstance(i, str) and _ID.match(i) for i in ids):
            return jsonify({"error": "ids must be a list of notification ids."}), 400
    if not ids:
        return jsonify({"marked": 0}), 200
    # Only ids that are this customer's own are marked, so a guessed id never marks (or reveals) another customer's item.
    own = _own_ids(vendor_id, ids)
    marked = 0
    with _Db() as (conn, cursor):
        try:
            for notification_id in own:
                cursor.execute("SELECT 1 FROM customer_notification_read WHERE vendor_id = %s AND notification_id = %s", (vendor_id, notification_id))
                if cursor.fetchone() is None:
                    cursor.execute("INSERT INTO customer_notification_read (vendor_id, notification_id) VALUES (%s, %s)", (vendor_id, notification_id))
                    marked += 1
            conn.commit()
        except MySQLError as err:
            conn.rollback()
            log.warning("NOTIFICATION_CENTER_READ_FAILED vendor=%s: %s", vendor_id, err)
            return jsonify({"error": "Your notifications can't be marked as read right now."}), 503
    return jsonify({"marked": marked}), 200


def _own_ids(vendor_id, ids):
    comm = [int(i.split("-", 1)[1]) for i in ids if i.startswith("comm-")]
    agr = [i.split("-", 1)[1] for i in ids if i.startswith("agr-")]
    own = set()
    if comm:
        def reader(cursor):
            cursor.execute(
                f"SELECT notification_id FROM customer_notification WHERE vendor_id = %s AND notification_id IN ({', '.join(['%s'] * len(comm))})",
                (vendor_id, *comm),
            )
            return cursor.fetchall()
        rows, _ = customer_home._read("communications", reader)
        own |= {f"comm-{row['notification_id']}" for row in rows or []}
    if agr:
        rows, _ = customer_home._read("agreements", lambda cursor: notifications_feed._agreement_reader(cursor, vendor_id))
        own |= {f"agr-{row['event_id']}" for row in rows or [] if row["event_id"] in agr}
    return sorted(own)
