"""The Notification Center: every communication sent to the customer, in one place.

Two sources, one list:
  * Communications (T033, written by LAS when it e-mails the customer a Sanction Memo, a Drawdown Memo, an invoice or another notice).
    The portal never copies them: each is read from SAP for the signed-in customer's own CustomerId (services/sap_loans.py). Their PDFs
    are the attachment rows (T034) whose bytes sit in SAP DMS and are read through GetContent.
  * Agreements (central_agreements.py): issued, signed... as the header bell reads them (notifications_feed.py).
Which ones the customer has read are the read marks in SAP (T035), shared with the bell (ids "comm-<n>" and "agr-<event>").

    GET  /vendors/me/notification-center                       {items, unread, counts, ...}, newest first; ?limit=10 for the latest ten;
                                                               ?type=...&category=...&unread=1 to filter
    GET  /vendors/me/notification-center/<id>                  one of the customer's own communications with its content (sanitised)
    GET  /vendors/me/notification-center/<id>/files/<n>        one of its PDFs as emailed; ?download=1 to save it
    POST /vendors/me/notification-center/read                  {ids: [...]} or {all: true}

There is no push route any more: LAS does not send communications to the portal, it writes them to SAP.

A communication's HTML body is sanitised (safe_html.py, a strict allowlist) every time it is returned, never trusted as stored.
A loan closure, refund and sanction notice opens the screen of its record (see _record_link). Reads that fail are named in
`unavailable`; the page still shows what it could read.

PROVISIONAL (not read from live SAP): the T033/T034/T035 property names are in services/sap_loans.py (P_COMM, P_COMM_ATT, P_COMM_READ).
"""
import logging
import os
import re
import threading
import time
from datetime import datetime
from urllib.parse import quote

from flask import Blueprint, Response, g, jsonify, request, stream_with_context

from portal.core import auth
from portal.api.customer import customer_home, notifications_feed
from portal.core import safe_html
from portal.integrations import sap_client
from portal.services import central_agreements, sap_loans

log = logging.getLogger(__name__)

bp = Blueprint("notification_center", __name__)

TYPES = ("memo", "invoice", "email", "agreement", "receipt", "allocation", "drawdown", "sanction", "collateral", "refund", "closure")

# Where a notification takes the customer: the screen and the very record. LAS names the record in fields it already sends: a memo's
# doc_kind / doc_id and a drawdown's or sanction's application_ref are the journey's own ids, an invoice's doc_id is the invoice's id on
# the Invoice screen, a receipt's or allocation's number is in its source_key (receipt:<company>-<receipt no.>:...).
_RECEIPT_KEY = re.compile(r"^(?:receipt|allocation):[A-Za-z0-9]+-(\d{1,12}):")
_REF = re.compile(r"^[\w-]{1,200}$")
# The source key of LAS's Limit Monitoring alert (an email: the outstanding is above the updated maximum loan amount).
LIMIT_ALERT_KEY = "limit-alert:"
_ID = re.compile(r"^(comm-(?:\d{1,18}|[0-9a-fA-F-]{32,36})|agr-[A-Za-z0-9_-]{1,40}-v\d{1,6}-(issued|signed))$")
MAX_ITEMS = 500
MAX_IDS = 500
UNAVAILABLE = "Your notifications can't be loaded right now. Please try again."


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
    # A Limit Monitoring alert opens the same collateral view as a shortfall notice.
    if kind == "collateral" or str(row.get("source_key") or "").startswith(LIMIT_ALERT_KEY):
        sanction = row.get("sanction_no")
        return "/loans?focus=collateral" + (f"&sanction_no={safe(sanction)}" if sanction and _REF.match(str(sanction)) else "")
    # Any other email: its application, when it names one, else the dashboard.
    return with_ref("/loans", "sanction", ref) if ref else "/home"


def _iso(value):
    if isinstance(value, datetime):
        return value.strftime("%Y-%m-%dT%H:%M:%S")
    return str(value) if value else None


# The nine subsections of the Notification Center: sanction (Sanction Memo), disbursement (Disbursement Memo), agreement, invoice,
# receipt, refund, limit = Limit Monitoring (the shortfall, collateral sales and additions), prepayment, closure.
CATEGORIES = ("sanction", "disbursement", "agreement", "invoice", "receipt", "refund", "limit", "prepayment", "closure")


def _category(kind, source_key=None, doc_kind=None):
    if str(source_key or "").startswith("refund"):
        return "refund"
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
        return "prepayment" if str(source_key or "").startswith("collateral-repayment") else "limit"
    return None


_STEP_KEY = re.compile(r"^(?:sanction|drawdown):[^:]*:([a-z_]+):")


def _step_of(row):
    """The workflow step a notice tells (raised, updated, resubmitted, rejected, returned), read from its source key; None otherwise."""
    if row.get("type") == "refund":
        return "forwarded" if str(row.get("source_key") or "").startswith("refund-forwarded:") else None
    if row.get("type") not in ("sanction", "drawdown"):
        return None
    found = _STEP_KEY.match(str(row.get("source_key") or ""))
    return found.group(1) if found else None


def _from_sap(row):
    """One T033 row as the shape the list is built from (SAP property names live in sap_loans.P_COMM)."""
    p = sap_loans.P_COMM
    sent = central_agreements.local(central_agreements.when(row.get(p["sent_at"])))
    return {
        "notification_id": row.get(p["id"]), "source_key": row.get(p["source_key"]), "type": row.get(p["type"]),
        "subject": row.get(p["subject"]), "summary": row.get(p["summary"]), "sent_to": row.get(p["sent_to"]),
        "application_ref": row.get(p["application_ref"]), "sanction_no": row.get(p["sanction_no"]),
        "drawdown_no": row.get(p["drawdown_no"]), "doc_kind": row.get(p["doc_kind"]), "doc_id": row.get(p["doc_id"]),
        "attachment": row.get(p["attachment"]), "sent_at": sent, "has_body": bool(row.get(p["body"]) or row.get(p["body_format"])),
        "body": row.get(p["body"]),
    }


def _communication(row):
    document = {"kind": row["doc_kind"], "id": row["doc_id"]} if row.get("doc_kind") and row.get("doc_id") else None
    return {
        "id": f"comm-{row['notification_id']}", "type": row["type"], "subject": row["subject"], "summary": row.get("summary"),
        "at": _iso(row["sent_at"]), "sentTo": row.get("sent_to"), "applicationRef": row.get("application_ref"),
        "sanctionNo": row.get("sanction_no"), "drawdownNo": row.get("drawdown_no"), "attachment": row.get("attachment"),
        "document": document, "hasBody": bool(row.get("has_body")), "files": [], "link": _record_link(row), "source": "LAS",
        "category": _category(row["type"], row.get("source_key"), row.get("doc_kind")), "step": _step_of(row),
    }


def _files_of(vendor_id, comm_id=None):
    """{notification_id: [{index, fileName, size}]} of this customer's communications' PDFs (no content). {} when SAP cannot say."""
    try:
        found = {}
        for att in sap_loans.comm_attachments(vendor_id, comm_id):
            p = sap_loans.P_COMM_ATT
            found.setdefault(str(att.get(p["comm"])), []).append(
                {"index": int(att.get(p["seq"]) or 0), "fileName": att.get(p["file_name"]), "size": att.get(p["size"])})
        return found
    except sap_client.SapError as err:
        log.warning("NOTIFICATION_FILES_UNAVAILABLE vendor=%s: %s", vendor_id, err.code)
        return {}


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


def _communications(vendor_id, limit=MAX_ITEMS):
    """This customer's communications, newest first (raises sap_client.SapError)."""
    return [_from_sap(r) for r in sap_loans.comm_rows(vendor_id, orderby=f"{sap_loans.P_COMM['sent_at']} desc", top=limit)]


@bp.get("/vendors/me/notification-center")
@auth.vendor_required()
def my_notifications():
    vendor_id, stage = g.vendor["vendor_id"], g.vendor["stage"]
    items, unavailable = [], []

    communications, ok = customer_home._read("communications", lambda: _communications(vendor_id))
    if ok:
        files = _files_of(vendor_id) if communications else {}
        for row in communications:
            item = _communication(row)
            item["files"] = files.get(str(row["notification_id"]), [])
            items.append(item)
    else:
        unavailable.append("communications")

    agreements, ok = customer_home._read("agreements", lambda: notifications_feed._agreement_reader(vendor_id))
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
    if (request.args.get("limit") or "").isdigit() and 0 < int(request.args["limit"]) <= MAX_ITEMS:
        items = items[:int(request.args["limit"])]
    return jsonify({"items": items, "unread": unread, "counts": counts, "categoryCounts": category_counts,
                    "categoryUnread": category_unread, "readState": read is not None, "unavailable": unavailable}), 200


def _one(vendor_id, comm_id):
    """This customer's communication (T033) by its number, or None. Another customer's number answers as one that does not exist."""
    rows = sap_loans.comm_rows(vendor_id, f"{sap_loans.P_COMM['id']} eq {sap_loans.q(str(comm_id))}", top=1)
    return _from_sap(rows[0]) if rows else None


@bp.get("/vendors/me/notification-center/<item_id>")
@auth.vendor_required()
def my_notification(item_id):
    vendor_id = g.vendor["vendor_id"]
    match = re.fullmatch(r"comm-(\d{1,18}|[0-9a-fA-F-]{32,36})", item_id or "")
    if not match:
        return jsonify({"error": "We couldn't find that notification."}), 404
    row, ok = customer_home._read("communications", lambda: _one(vendor_id, match.group(1)))
    if not ok:
        return jsonify({"error": UNAVAILABLE}), 503
    if row is None:
        return jsonify({"error": "We couldn't find that notification."}), 404
    item = _communication(row)
    item["files"] = _files_of(vendor_id, match.group(1)).get(match.group(1), [])
    item["body"], item["bodyFormat"] = _content(row.get("body"))
    read = notifications_feed._read_ids(vendor_id)
    item["read"] = read is not None and item["id"] in read
    return jsonify(item), 200


@bp.get("/vendors/me/notification-center/<item_id>/files/<int:index>")
@auth.vendor_required()
def my_notification_file(item_id, index):
    """One PDF LAS emailed with one of the customer's own communications, the very bytes sent (read from SAP DMS); inline, or ?download=1."""
    vendor_id = g.vendor["vendor_id"]
    match = re.fullmatch(r"comm-(\d{1,18}|[0-9a-fA-F-]{32,36})", item_id or "")
    if not match:
        return jsonify({"error": "We couldn't find that document."}), 404
    try:
        # The attachment must be one of this customer's own T034 rows: looked up by customer and communication, never by number alone.
        # SAP's Seq is a number text ("001"), so compare as numbers: the list gives index = int(Seq).
        found = [a for a in sap_loans.comm_attachments(vendor_id, match.group(1))
                 if int(a.get(sap_loans.P_COMM_ATT["seq"]) or 0) == index]
        if not found:
            return jsonify({"error": "We couldn't find that document."}), 404
        att = found[0]
        content, mime, name = sap_loans.dms_content("comm_att", att.get(sap_loans.P_COMM_ATT["doc_number"]),
                                                    att.get(sap_loans.P_COMM_ATT["doc_version"]) or "00")
    except sap_client.SapError as err:
        if err.code == "NOT_FOUND":
            return jsonify({"error": "We couldn't find that document."}), 404
        log.warning("NOTIFICATION_FILE_UNAVAILABLE vendor=%s item=%s: %s", vendor_id, item_id, err.code)
        return jsonify({"error": "This document can't be loaded right now. Please try again."}), 503
    except Exception:
        # Never a bare 500 page: the cause goes to the log with its traceback, the customer gets a readable answer.
        log.exception("NOTIFICATION_FILE_FAILED vendor=%s item=%s file=%s", vendor_id, item_id, index)
        return jsonify({"error": "This document can't be loaded right now. Please try again."}), 503
    name = att.get(sap_loans.P_COMM_ATT["file_name"]) or name or f"document-{index}.pdf"
    ascii_name = re.sub(r"[^\w.-]+", "_", name)
    disposition = "attachment" if request.args.get("download") in ("1", "true") else "inline"
    log.info("NOTIFICATION_FILE_SERVED vendor=%s item=%s file=%s %s", vendor_id, item_id, index, disposition)
    return Response(content, status=200, mimetype="application/pdf", headers={
        "Content-Disposition": f"{disposition}; filename=\"{ascii_name}\"; filename*=UTF-8''{quote(name)}",
        "Cache-Control": "private, no-store",
        "X-Content-Type-Options": "nosniff",
    })


def _own_ids(vendor_id, ids):
    """The ids (of those asked) that are this customer's own: communications by their number, agreement events from central_agreements."""
    own = set()
    comm = [i.split("-", 1)[1] for i in ids if i.startswith("comm-")]
    if comm:
        clause = " or ".join(f"{sap_loans.P_COMM['id']} eq {sap_loans.q(c)}" for c in comm)
        for row in sap_loans.comm_rows(vendor_id, clause, top=len(comm)):
            own.add(f"comm-{row.get(sap_loans.P_COMM['id'])}")
    if any(i.startswith("agr-") for i in ids):
        for row in notifications_feed._agreement_reader(vendor_id):
            own.add(f"agr-{row['event_id']}")
    return sorted(own & set(ids))


@bp.post("/vendors/me/notification-center/read")
@auth.vendor_required()
def mark_read():
    vendor_id = g.vendor["vendor_id"]
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify({"error": "Request body must be JSON"}), 400
    if data.get("all") is True:
        communications, _ = customer_home._read("communications", lambda: _communications(vendor_id))
        agreements, _ = customer_home._read("agreements", lambda: notifications_feed._agreement_reader(vendor_id))
        ids = [f"comm-{row['notification_id']}" for row in communications or []] + [f"agr-{row['event_id']}" for row in agreements or []]
    else:
        ids = data.get("ids")
        if not isinstance(ids, list) or not ids or len(ids) > MAX_IDS or not all(isinstance(i, str) and _ID.match(i) for i in ids):
            return jsonify({"error": "ids must be a list of notification ids."}), 400
    if not ids:
        return jsonify({"marked": 0}), 200
    # Only ids that are this customer's own are marked, so a guessed id never marks (or reveals) another customer's item.
    try:
        own = _own_ids(vendor_id, list(dict.fromkeys(ids)))
        already = notifications_feed._read_ids(vendor_id)
        if already is None:
            return jsonify({"error": "Read status can't be saved right now."}), 503
        new = [i for i in own if i not in already]
        notifications_feed._mark_read(vendor_id, new)
    except sap_client.SapError as err:
        log.warning("NOTIFICATION_CENTER_READ_FAILED vendor=%s: %s", vendor_id, err.code)
        return jsonify({"error": "Your notifications can't be marked as read right now."}), 503
    return jsonify({"marked": len(new)}), 200


# --- live: one stream per open browser (2026-12-07) ----------------------------------------------------------------------------------
# Every STREAM_EVERY seconds the server reads the newest few notices from SAP and sends "event: change" only when one is new or its
# mail status moved; the browser then reloads the list at once. A stream ends after STREAM_SECONDS (the sign-in is checked again on
# reconnect). Above MAX_STREAMS open per process it is refused (503) and the browser keeps polling. Each stream holds one server thread.
STREAM_EVERY = 5
STREAM_SECONDS = 600
HEARTBEAT_EVERY = 20
MAX_STREAMS = int(os.getenv("NOTIFICATION_STREAMS", "20"))
_stream_lock = threading.Lock()
_open_streams = 0


def _take_stream():
    global _open_streams
    with _stream_lock:
        if _open_streams >= MAX_STREAMS:
            return False
        _open_streams += 1
        return True


def _give_stream():
    global _open_streams
    with _stream_lock:
        _open_streams = max(0, _open_streams - 1)


def _marker(vendor_id):
    """What the customer's newest notices are now: (id, sent time, mail status) of the five newest. Changes when one is added or moves."""
    p = sap_loans.P_COMM
    rows = sap_loans.comm_rows(vendor_id, top=5, orderby=f"{p['sent_at']} desc")
    return tuple((r.get(p["id"]), r.get(p["sent_at"]), r.get(p["mail_status"])) for r in rows)


@bp.get("/vendors/me/notification-center/stream")
@auth.vendor_required()
def stream():
    vendor_id = g.vendor["vendor_id"]
    if not _take_stream():
        return jsonify({"error": "Live updates are busy. Checking again shortly."}), 503

    def events():
        try:
            last, quiet = None, 0
            started = time.monotonic()
            yield "retry: 5000\n\n"
            while time.monotonic() - started < STREAM_SECONDS:
                try:
                    marker = _marker(vendor_id)
                except sap_client.SapError as err:
                    log.warning("NOTIFICATION_STREAM_UNAVAILABLE vendor=%s: %s", vendor_id, err.code)
                    marker = None
                if marker is not None:
                    # The first reading is only the starting point; a later one that differs means something arrived or moved.
                    if last is not None and marker != last:
                        yield "event: change\ndata: {}\n\n"
                    last = marker
                quiet += STREAM_EVERY
                if quiet >= HEARTBEAT_EVERY:
                    yield ": keep-alive\n\n"
                    quiet = 0
                time.sleep(STREAM_EVERY)
            yield "event: reconnect\ndata: {}\n\n"
        finally:
            _give_stream()

    return Response(stream_with_context(events()), mimetype="text/event-stream",
                    headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})
