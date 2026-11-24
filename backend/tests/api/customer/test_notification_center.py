"""The Notification Center (notification_center.py, safe_html.py, customer_journey.py's documents) on a throwaway SQLite
database, with LAS stubbed. Test data only, in the shape of LAS's push contract, never presented as live.

* receive: the 2026-11-16 fields (body, application_ref, invoice documents), a repeated or concurrent push kept once, an
  unknown customer refused with no row, a missing table answered 503 (logged once at error level), the body cap;
* the sanitiser: script, style, iframe, on* attributes and javascript: links never come back;
* list and item: only the signed-in customer's own rows, filters, the sanitised body; read marks only for own ids;
* documents: kind invoice, view inline vs ?download=1, another customer's document refused by the LAS stand-in;
* no portal route uploads, edits, replaces or deletes a LAS memo or invoice.
"""
import logging
import pathlib
import re
import sqlite3
import threading

import pytest
import requests

from portal.services import agreement_hold, central_agreements
from portal.integrations import las_central
import app as portal
from portal.api.customer import profile  # noqa: E402
from conftest import APP_MODULES, patch_app  # noqa: E402,F401
from portal.core import auth
from portal.api.customer import customer_home
from portal.api.customer import customer_journey
from portal.api.customer import notification_center
from portal.api.customer import notifications_feed
from portal.core import safe_html
from portal.core import sqlite_db

KEY = "test-las-key"
JOURNEY_KEY = "test-journey-key"
PROFILE = ", ".join(f"{f} TEXT" for f in profile.PROFILE_FIELDS if f not in ("vendor_legal_name",))
NOTIFICATION_TABLE = """
CREATE TABLE customer_notification (notification_id INTEGER PRIMARY KEY AUTOINCREMENT, vendor_id INTEGER NOT NULL, source_key TEXT NOT NULL,
  type TEXT NOT NULL, subject TEXT NOT NULL, summary TEXT, body TEXT, sent_to TEXT, application_ref TEXT, sanction_no TEXT, drawdown_no TEXT,
  doc_kind TEXT, doc_id TEXT, attachment TEXT, sent_at DATETIME NOT NULL, sent_by TEXT, created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
  UNIQUE (vendor_id, source_key));
"""
SCHEMA = f"""
CREATE TABLE vendor (vendor_id INTEGER PRIMARY KEY, email TEXT, name TEXT, vendor_legal_name TEXT, status TEXT, submission_round INTEGER,
  source TEXT, sap_vendor TEXT, {PROFILE});
CREATE TABLE audit_log (id INTEGER PRIMARY KEY AUTOINCREMENT, entity_type TEXT, entity_id TEXT, action TEXT, actor TEXT, before_value TEXT,
  after_value TEXT, created_at DATETIME DEFAULT CURRENT_TIMESTAMP);
{NOTIFICATION_TABLE}
CREATE TABLE customer_notification_attachment (attachment_id INTEGER PRIMARY KEY AUTOINCREMENT, notification_id INTEGER NOT NULL,
  seq INTEGER NOT NULL, file_name TEXT NOT NULL, content_type TEXT NOT NULL, size_bytes INTEGER NOT NULL, sha256 TEXT NOT NULL,
  content BLOB NOT NULL, created_at DATETIME DEFAULT CURRENT_TIMESTAMP, UNIQUE (notification_id, seq));
CREATE TABLE customer_notification_read (vendor_id INTEGER NOT NULL, notification_id TEXT NOT NULL,
  read_at DATETIME DEFAULT CURRENT_TIMESTAMP, PRIMARY KEY (vendor_id, notification_id));
CREATE TABLE vendor_agreement (agreement_id INTEGER PRIMARY KEY, agreement_no TEXT, vendor_id INTEGER, version INTEGER, status TEXT,
  terms_json TEXT, expires_at DATETIME, signed_at DATETIME, declined_at DATETIME);
CREATE TABLE agreement_event (event_id INTEGER PRIMARY KEY, agreement_id INTEGER, event_type TEXT, actor TEXT, detail TEXT, ip TEXT,
  created_at DATETIME);
INSERT INTO vendor (vendor_id, email, vendor_legal_name, status, submission_round, source)
  VALUES (84, 'a@x.test', 'Osprey Ltd', 'active', 1, 'self_service'), (86, 'b@x.test', 'Kestrel Ltd', 'active', 1, 'self_service');
INSERT INTO vendor_agreement VALUES (1, 'AGR-1', 84, 2, 'signed', '{{}}', NULL, '2026-11-01 10:00:00', NULL);
INSERT INTO agreement_event VALUES (5, 1, 'signed', 'vendor', NULL, NULL, '2026-11-01 10:00:00');
"""

EMAIL = {
    "portal_id": 84, "source_key": "email:sanction-created:1000-55", "type": "email", "subject": "Your sanction SN-77 has been created",
    "summary": "Sanction SN-77 for INR 25,00,000 has been created.",
    "body": '<p>Dear Osprey Ltd,</p><p>Your sanction <b>SN-77</b> is created.<script>alert(1)</script></p>'
            '<img src=x onerror="alert(2)"><a href="javascript:alert(3)">click</a> <a href="https://las.test/s/1">details</a>',
    "sent_to": "a@x.test", "application_ref": "1000-55", "sanction_no": "SN-77", "drawdown_no": None, "doc_kind": None, "doc_id": None,
    "attachment": None, "sent_at": "2026-11-16T05:00:00Z", "sent_by": "las.checker",
}
MEMO = {"portal_id": 84, "source_key": "sanction-memo:1000-55", "type": "memo", "subject": "Sanction Memo SN-77",
        "sanction_no": "SN-77", "application_ref": "1000-55", "doc_kind": "sanction", "doc_id": "1000-55",
        "attachment": "Sanction_Memo_SN-77.pdf", "sent_at": "2026-11-16T06:00:00Z"}
INVOICE = {"portal_id": 84, "source_key": "invoice:inv-10", "type": "invoice", "subject": "Interest invoice for October 2026",
           "body": "Please find your interest invoice attached.\nThank you.", "drawdown_no": "DD-501", "sanction_no": "SN-77",
           "doc_kind": "invoice", "doc_id": "aW52LTEw", "attachment": "Invoice_Oct_2026.pdf", "sent_at": "2026-11-16T07:00:00Z"}
# An older LAS build: no body, no application_ref.
OLD_BUILD = {"portal_id": 84, "source_key": "email:customer-created:84", "type": "email", "subject": "Welcome: your customer account is created",
             "summary": "Customer 100440 created.", "sent_to": "a@x.test", "sent_at": "2026-11-15T09:00:00Z"}


@pytest.fixture
def client(tmp_path, monkeypatch):
    path = tmp_path / "nc.db"
    db = sqlite3.connect(path)
    db.executescript(SCHEMA)
    db.close()

    def connect():
        return sqlite_db.Connection(path)

    for module in (auth, customer_home, notifications_feed, notification_center, *APP_MODULES):
        monkeypatch.setattr(module, "get_connection", connect)
    monkeypatch.setattr(notification_center, "_reported_missing", set())
    # Customer 84's signed agreement, as LAS Central reports it (the portal stores no agreements).
    signed = [{"agreement_id": "A-1", "reference": "AGR-1", "version": 2, "status": "signed", "issued_at": None,
               "signed": {"signed_at": "2026-11-01T04:30:00Z"}}]
    monkeypatch.setattr(las_central, "list_agreements", lambda vid: {"items": signed if int(vid) == 84 else []})
    central_agreements._cache.clear()
    monkeypatch.setenv("LAS_INTEGRATION_KEY", KEY)
    c = portal.app.test_client()
    c.path = path
    return c


def customer(vendor_id):
    return {"Authorization": f"Bearer {auth.issue_token(vendor_id, 'x@x.test')}"}


def push(client, payload, c=None):
    return (c or client).post("/las/notifications", json=payload, headers={"X-LAS-Key": KEY})


def rows(client, sql="SELECT * FROM customer_notification ORDER BY notification_id", *params):
    conn = sqlite3.connect(client.path)
    conn.row_factory = sqlite3.Row
    try:
        return [dict(r) for r in conn.execute(sql, params).fetchall()]
    finally:
        conn.close()


def execute(client, sql):
    conn = sqlite3.connect(client.path)
    conn.executescript(sql)
    conn.close()


# --- receive ----------------------------------------------------------------------------------------------------------

def test_push_keeps_every_contract_field_for_the_right_customer(client):
    r = push(client, EMAIL)
    assert r.status_code == 201 and re.fullmatch(r"comm-\d+", r.get_json()["id"])
    row = rows(client)[0]
    assert (row["vendor_id"], row["type"], row["application_ref"], row["sanction_no"], row["sent_by"]) == (84, "email", "1000-55", "SN-77", "las.checker")
    assert row["body"] == EMAIL["body"]  # kept as sent; sanitised every time it is returned
    assert row["sent_at"] == "2026-11-16 05:00:00"
    assert push(client, INVOICE).status_code == 201
    assert (rows(client)[1]["doc_kind"], rows(client)[1]["doc_id"]) == ("invoice", "aW52LTEw")
    # An older LAS build's push (no body, no application_ref) still works.
    assert push(client, OLD_BUILD).status_code == 201
    assert (rows(client)[2]["body"], rows(client)[2]["application_ref"]) == (None, None)


def test_push_checks_its_fields(client):
    assert client.post("/las/notifications", json=EMAIL).status_code == 401
    for bad in ({"type": "sms"}, {"source_key": "bad key!"}, {"source_key": "k" * 161}, {"subject": ""},
                {"doc_kind": "invoice", "doc_id": None}, {"doc_kind": "agreement", "doc_id": "1"}, {"body": {"html": "x"}},
                {"sent_at": "yesterday"}, {"portal_id": "PORTAL-84"}):
        assert push(client, {**EMAIL, **bad}).status_code == 400, bad
    assert rows(client) == []


def test_unknown_portal_id_is_refused_with_no_row(client):
    r = push(client, {**EMAIL, "portal_id": 999})
    assert r.status_code == 404
    assert rows(client) == []


def test_repeated_push_is_kept_once_but_the_same_key_for_another_customer_is_its_own(client):
    assert push(client, MEMO).status_code == 201
    again = push(client, {**MEMO, "subject": "changed"})
    assert (again.status_code, again.get_json()) == (200, {"duplicate": True})
    assert [r["subject"] for r in rows(client)] == ["Sanction Memo SN-77"]
    assert push(client, {**MEMO, "portal_id": 86}).status_code == 201
    assert len(rows(client)) == 2


def test_concurrent_double_push_is_kept_once(client):
    barrier, answers = threading.Barrier(4), []

    def send():
        c = portal.app.test_client()
        barrier.wait()
        r = push(client, MEMO, c)
        answers.append((r.status_code, r.get_json()))

    threads = [threading.Thread(target=send) for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(30)
    assert sorted(code for code, _ in answers) == [200, 200, 200, 201]
    assert all(body == {"duplicate": True} for code, body in answers if code == 200)
    assert len(rows(client)) == 1


def test_missing_table_answers_503_and_is_logged_once(client, caplog):
    execute(client, "DROP TABLE customer_notification;")
    caplog.set_level(logging.DEBUG, logger=notification_center.log.name)
    for _ in range(3):
        r = push(client, EMAIL)
        assert r.status_code == 503 and "not set up" in r.get_json()["error"]
    errors = [rec for rec in caplog.records if rec.name == notification_center.log.name and rec.levelno == logging.ERROR]
    assert len(errors) == 1 and "customer_notification.sql" in errors[0].getMessage()
    # The customer's list says the LAS messages are unavailable, not that there are none.
    mine = client.get("/vendors/me/notification-center", headers=customer(84))
    assert mine.status_code == 200 and mine.get_json()["unavailable"] == ["communications"]


def test_table_without_the_new_columns_answers_503(client):
    execute(client, """DROP TABLE customer_notification;
        CREATE TABLE customer_notification (notification_id INTEGER PRIMARY KEY AUTOINCREMENT, vendor_id INTEGER NOT NULL,
          source_key TEXT NOT NULL, type TEXT NOT NULL, subject TEXT NOT NULL, summary TEXT, sent_to TEXT, sanction_no TEXT,
          drawdown_no TEXT, doc_kind TEXT, doc_id TEXT, attachment TEXT, sent_at DATETIME NOT NULL, sent_by TEXT,
          UNIQUE (vendor_id, source_key));""")
    assert push(client, EMAIL).status_code == 503


def test_body_is_capped_and_a_body_alone_gives_the_summary(client):
    long_body = "x" * (notification_center.MAX_BODY + 50_000)
    assert push(client, {**OLD_BUILD, "summary": None, "body": long_body}).status_code == 201
    row = rows(client)[0]
    assert len(row["body"]) == notification_center.MAX_BODY
    assert len(row["summary"]) == 1000
    assert push(client, {**EMAIL, "source_key": "k2", "summary": None}).status_code == 201
    summary = rows(client)[1]["summary"]
    assert summary.startswith("Dear Osprey Ltd, Your sanction SN-77 is created.") and "alert" not in summary


# --- the sanitiser ----------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("dirty, clean", [
    ("<p>Hi<script>alert(1)</script></p>", "<p>Hi</p>"),
    ("<p>a</p><script src='https://evil.test/x.js'></script>", "<p>a</p>"),
    ('<img src=x onerror="alert(1)">', ""),
    ('<p onclick="alert(1)" style="position:fixed" class="x">t</p>', "<p>t</p>"),
    ('<a href="javascript:alert(1)">x</a>', "<a>x</a>"),
    ('<a href="JaVaScRiPt:alert(1)">x</a>', "<a>x</a>"),
    ('<a href="java&#x09;script:alert(1)">x</a>', "<a>x</a>"),
    ('<a href=" javascript:alert(1)">x</a>', "<a>x</a>"),
    ('<a href="data:text/html;base64,PHNjcmlwdD4=">x</a>', "<a>x</a>"),
    ('<a href="/relative">x</a>', "<a>x</a>"),
    ('<a href="https://las.test/a?b=1&c=2" onmouseover="x">x</a>',
     '<a href="https://las.test/a?b=1&amp;c=2" target="_blank" rel="noopener noreferrer nofollow">x</a>'),
    ('<a href="mailto:help@las.test">mail</a>', '<a href="mailto:help@las.test" target="_blank" rel="noopener noreferrer nofollow">mail</a>'),
    ("<style>body{display:none}</style><p>x</p>", "<p>x</p>"),
    ('<iframe src="https://evil.test">inside</iframe>ok', "ok"),
    ("<svg><script>alert(1)</script><circle onload=alert(1) /></svg>ok", "ok"),
    ("<!-- secret --><p>x</p>", "<p>x</p>"),
    ("<b>bold <i>both</b> after", "<b>bold <i>both</i></b> after"),
    ('<table><tr><td colspan="2" rowspan="x" width="9">c</td></tr></table>', '<table><tr><td colspan="2">c</td></tr></table>'),
    ("<h1>a</h1><h5>b</h5><font color=red>c</font>", "<h1>a</h1>bc"),
    ("&lt;script&gt;alert(1)&lt;/script&gt;", "&lt;script&gt;alert(1)&lt;/script&gt;"),
    ("<div><span>x</span><br/><br></div>", "<div><span>x</span><br><br></div>"),
    ("<form action=x><input value=1><button>go</button></form>", "go"),
    ('<p title="&quot;><script>alert(1)</script>">x</p>', "<p>x</p>"),
    ("<scr<script>ipt>alert(1)</script>", "ipt&gt;alert(1)"),
])
def test_sanitiser(dirty, clean):
    out = safe_html.sanitise(dirty)
    assert out == clean
    assert "<script" not in out.lower() and "javascript:" not in out.lower() and not re.search(r"\son\w+\s*=", out)


def test_a_whole_page_is_told_from_a_fragment():
    page = '<!DOCTYPE html><html><head><style>td{border:1px solid #ccc}</style></head><body><p>Hi</p></body></html>'
    assert safe_html.is_document(page) and safe_html.is_document("  <html lang='en'><body>x</body></html>")
    assert safe_html.is_document("<!-- sent by LAS -->\n<!doctype html><html></html>")
    assert not safe_html.is_document("<p>Dear customer</p><b>x</b>")
    assert not safe_html.is_document("Dear customer,\nyour <html> note")
    assert not safe_html.is_document("")


def test_item_returns_a_whole_page_as_sent_for_a_sandboxed_frame(client):
    page = '<!doctype html><html><head><style>td{border:1px solid #ccc}</style></head><body><table><tr><td>Sanction No.</td><td>100134</td></tr></table></body></html>'
    memo_id = push(client, {**EMAIL, "source_key": "email:page:1", "body": page}).get_json()["id"]
    item = client.get(f"/vendors/me/notification-center/{memo_id}", headers=customer(84)).get_json()
    assert item["bodyFormat"] == "document"
    assert item["body"] == page  # kept as sent: its own <style> is what the frame needs
    # A fragment is still sanitised, whatever else changes.
    fragment_id = push(client, {**EMAIL, "source_key": "email:fragment:1"}).get_json()["id"]
    fragment = client.get(f"/vendors/me/notification-center/{fragment_id}", headers=customer(84)).get_json()
    assert fragment["bodyFormat"] == "html" and "<script" not in fragment["body"]


def test_plain_text_is_told_from_html():
    assert safe_html.is_html("<p>x</p>") and safe_html.is_html("Hello<br>there") and safe_html.is_html("<!DOCTYPE html><html>")
    assert not safe_html.is_html("Dear customer,\nyour limit is < 5 crore and > 1 crore.")
    assert not safe_html.is_html("when x<y and z>w")


# --- the customer's list and one item ---------------------------------------------------------------------------------

def test_list_is_only_the_customers_own_with_references_and_filters(client):
    for payload in (EMAIL, MEMO, INVOICE, OLD_BUILD):
        assert push(client, payload).status_code == 201
    assert push(client, {**EMAIL, "portal_id": 86, "source_key": "other", "subject": "Kestrel's own"}).status_code == 201

    mine = client.get("/vendors/me/notification-center", headers=customer(84)).get_json()
    subjects = [i["subject"] for i in mine["items"]]
    assert "Kestrel's own" not in subjects and len(subjects) == 5  # four from LAS and the agreement event
    assert mine["counts"] == {"memo": 1, "invoice": 1, "email": 2, "agreement": 1, "receipt": 0, "allocation": 0, "drawdown": 0, "sanction": 0, "collateral": 0, "refund": 0, "closure": 0}
    assert mine["unread"] == 5
    email = next(i for i in mine["items"] if i["subject"] == EMAIL["subject"])
    assert (email["applicationRef"], email["sanctionNo"], email["drawdownNo"], email["hasBody"]) == ("1000-55", "SN-77", None, True)
    assert "body" not in email  # the content comes with the item, not the list
    invoice = next(i for i in mine["items"] if i["type"] == "invoice")
    assert invoice["document"] == {"kind": "invoice", "id": "aW52LTEw"} and invoice["attachment"] == "Invoice_Oct_2026.pdf"
    assert next(i for i in mine["items"] if i["subject"] == OLD_BUILD["subject"])["hasBody"] is False
    assert [i["type"] for i in client.get("/vendors/me/notification-center?type=invoice", headers=customer(84)).get_json()["items"]] == ["invoice"]
    assert [i["type"] for i in client.get("/vendors/me/notification-center?type=email", headers=customer(84)).get_json()["items"]] == ["email", "email"]

    theirs = client.get("/vendors/me/notification-center", headers=customer(86)).get_json()
    assert [i["subject"] for i in theirs["items"]] == ["Kestrel's own"]


def test_item_returns_the_sanitised_body_and_only_to_its_customer(client):
    email_id = push(client, EMAIL).get_json()["id"]
    invoice_id = push(client, INVOICE).get_json()["id"]
    r = client.get(f"/vendors/me/notification-center/{email_id}", headers=customer(84))
    assert r.status_code == 200
    item = r.get_json()
    assert item["bodyFormat"] == "html" and item["applicationRef"] == "1000-55"
    assert item["body"].startswith("<p>Dear Osprey Ltd,</p><p>Your sanction <b>SN-77</b> is created.</p>")
    for unsafe in ("<script", "onerror", "javascript:", "<img", "alert("):
        assert unsafe not in item["body"]
    assert '<a href="https://las.test/s/1"' in item["body"]
    text = client.get(f"/vendors/me/notification-center/{invoice_id}", headers=customer(84)).get_json()
    assert (text["bodyFormat"], text["body"]) == ("text", INVOICE["body"])

    # Another customer, a bogus id or an agreement id: not found, exactly as an id that does not exist.
    assert client.get(f"/vendors/me/notification-center/{email_id}", headers=customer(86)).status_code == 404
    assert client.get("/vendors/me/notification-center/comm-99999", headers=customer(84)).status_code == 404
    assert client.get("/vendors/me/notification-center/agr-5", headers=customer(84)).status_code == 404
    assert client.get(f"/vendors/me/notification-center/{email_id}").status_code == 401


def test_read_marks_only_own_ids(client):
    mine = push(client, EMAIL).get_json()["id"]
    theirs = push(client, {**EMAIL, "portal_id": 86}).get_json()["id"]
    r = client.post("/vendors/me/notification-center/read", json={"ids": [mine, theirs]}, headers=customer(84))
    assert r.get_json() == {"marked": 1}
    assert rows(client, "SELECT vendor_id, notification_id FROM customer_notification_read") == [{"vendor_id": 84, "notification_id": mine}]
    # Kestrel's item is still unread for Kestrel; marking all marks only their own.
    assert client.get("/vendors/me/notification-center", headers=customer(86)).get_json()["unread"] == 1
    assert client.post("/vendors/me/notification-center/read", json={"all": True}, headers=customer(86)).get_json() == {"marked": 1}
    assert {r["vendor_id"] for r in rows(client, "SELECT vendor_id FROM customer_notification_read")} == {84, 86}
    assert client.get(f"/vendors/me/notification-center/{mine}", headers=customer(84)).get_json()["read"] is True


# --- documents (view and download through the signed-in customer's own id) --------------------------------------------

class FakePdf:
    def __init__(self, status, content_type="application/pdf", disposition=None):
        self.status_code = status
        self.headers = {"Content-Type": content_type, "Content-Length": "8"}
        if disposition:
            self.headers["Content-Disposition"] = disposition
        self.text = ""
        self.closed = False

    def iter_content(self, chunk_size):
        yield b"%PDF-1.4"

    def close(self):
        self.closed = True


@pytest.fixture
def las_documents(monkeypatch):
    """LAS stand-in: answers a document only for the customer it belongs to (invoice aW52LTEw and memo 1000-55 are 84's)."""
    monkeypatch.setenv("LAS_API_URL", "http://las.test")
    # The developer's .env names a deployed LAS as the fallback: a miss here must not reach it from a test run.
    monkeypatch.setenv("LAS_API_URL_FALLBACK", "")
    monkeypatch.setenv("PORTAL_JOURNEY_KEY", JOURNEY_KEY)
    calls = []
    owned = {("invoice", "aW52LTEw"): 84, ("sanction", "1000-55"): 84}

    def get(url, headers=None, params=None, **kwargs):
        calls.append({"url": url, "params": params, "key": headers.get("X-Portal-Key")})
        kind, doc_id = url.rsplit("/", 2)[-2:]
        if owned.get((kind, doc_id)) == int(params["portalId"]):
            return FakePdf(200, disposition=f'inline; filename="{kind}_{doc_id}.pdf"')
        return FakePdf(404, "application/json")

    monkeypatch.setattr(requests, "get", get)
    return calls


def test_invoice_document_views_inline_and_downloads_as_attachment(client, las_documents):
    view = client.get("/vendors/me/loans/documents/invoice/aW52LTEw", headers=customer(84))
    assert view.status_code == 200 and view.mimetype == "application/pdf" and view.data == b"%PDF-1.4"
    assert view.headers["Content-Disposition"] == 'inline; filename="invoice_aW52LTEw.pdf"'
    assert view.headers["Cache-Control"] == "private, no-store"
    download = client.get("/vendors/me/loans/documents/invoice/aW52LTEw?download=1", headers=customer(84))
    assert download.status_code == 200 and download.headers["Content-Disposition"] == 'attachment; filename="invoice_aW52LTEw.pdf"'
    assert all(c["url"] == "http://las.test/api/customer-portal/documents/invoice/aW52LTEw" and c["params"] == {"portalId": 84}
               and c["key"] == JOURNEY_KEY for c in las_documents)


def test_another_customers_document_is_refused(client, las_documents):
    r = client.get("/vendors/me/loans/documents/invoice/aW52LTEw", headers=customer(86))
    assert r.status_code == 404 and r.get_json()["error"] == customer_journey.NOT_FOUND
    # Asked with the signed-in customer's own id, never one from the request.
    r = client.get("/vendors/me/loans/documents/sanction/1000-55?portalId=84", headers=customer(86))
    assert r.status_code == 404
    assert [c["params"] for c in las_documents] == [{"portalId": 86}, {"portalId": 86}]
    # Kinds other than the three LAS documents never reach LAS.
    assert client.get("/vendors/me/loans/documents/agreement/1", headers=customer(84)).status_code == 404
    assert client.get("/vendors/me/loans/documents/invoice/..%2Fx", headers=customer(84)).status_code == 404
    assert len(las_documents) == 2


def test_las_file_name_is_cleaned():
    assert customer_journey._file_name('inline; filename="../../evil\r\n.pdf"', "invoice", "x") == "evil_.pdf"
    assert customer_journey._file_name(None, "sanction", "1000-55") == "sanction_1000-55.pdf"
    assert customer_journey._file_name("attachment; filename=Invoice Oct", "invoice", "x") == "Invoice_Oct.pdf"


# --- no portal route writes a LAS memo or invoice ---------------------------------------------------------------------

WRITES = {"POST", "PUT", "PATCH", "DELETE"}
# The only writes on these modules' routes: marking Notification Center items read.
ALLOWED_WRITES = {"notification_center.mark_read"}
# The portal's own vendor invoice routes (/invoices: the supplier invoices a vendor uploads into the portal's `invoices` table,
# keyed by an integer id) are not LAS documents and never call LAS; they are checked below by their source.
PORTAL_INVOICE_ROUTES = {"/invoices/ocr", "/invoices/<int:invoice_id>/replace", "/invoices/<int:invoice_id>/replace-preview"}


def test_no_portal_route_uploads_edits_replaces_or_deletes_a_las_document():
    rules = list(portal.app.url_map.iter_rules())
    for rule in rules:
        methods = rule.methods & WRITES
        if not methods:
            continue
        path = rule.rule.lower()
        assert rule.endpoint.split(".")[0] not in ("customer_journey", "customer_documents") or not methods, rule
        if rule.endpoint.startswith("notification_center.") or rule.endpoint.startswith("las_notifications."):
            assert rule.endpoint in ALLOWED_WRITES | {"las_notifications.receive"}, rule
            continue
        assert not re.search(r"loans/documents|las-documents|memo|notification-center/(?!read$)", path), rule
        if "invoice" in path:
            assert rule.rule in PORTAL_INVOICE_ROUTES, f"{rule.rule} writes invoices: LAS invoices are view and download only"

    # The LAS document routes the customer has are read-only.
    documents = [r for r in rules if "loans/documents" in r.rule or "las-documents" in r.rule]
    assert documents and all(not (r.methods & WRITES) for r in documents)
    # The portal's own invoice write routes never call LAS, and nothing calls LAS's document API with a write.
    package = pathlib.Path(portal.__file__).parent / "portal"
    sources = {p.name: p.read_text(encoding="utf-8") for p in package.rglob("*.py")}
    for name, source in sources.items():
        assert not re.search(r"requests\.(post|put|patch|delete)\([^)]*documents", source), name
        assert not re.search(r"_las_(post|put)\(\s*f?[\"'][^\"']*(documents|invoice|memo)", source), name
    assert "customer_journey" not in "".join(re.findall(r"def (?:replace_invoice|preview_replacement_invoice|upload_invoice_for_ocr)\(.*?\n(?=@bp|\Z)",
                                                        sources["invoices.py"], re.S))


# --- the PDFs as emailed (2026-11-17) -----------------------------------------------------------------------------------

PDF = b"%PDF-1.4\n1 0 obj << /Type /Catalog >> endobj\ntrailer << /Root 1 0 R >>\n%%EOF\n"


def pdf_file(name="Sanction_Memo_SN-77.pdf", content=PDF):
    import base64
    return {"file_name": name, "content_type": "application/pdf", "content_base64": base64.b64encode(content).decode()}


def test_push_keeps_the_emailed_pdfs_with_the_notification(client):
    import hashlib
    r = push(client, {**MEMO, "attachments": [pdf_file(), pdf_file("Annex.pdf", PDF + b"annex")]})
    assert r.status_code == 201
    kept = rows(client, "SELECT * FROM customer_notification_attachment ORDER BY seq")
    assert [(k["seq"], k["file_name"], k["size_bytes"]) for k in kept] == [(1, "Sanction_Memo_SN-77.pdf", len(PDF)), (2, "Annex.pdf", len(PDF) + 5)]
    assert bytes(kept[0]["content"]) == PDF and kept[0]["sha256"] == hashlib.sha256(PDF).hexdigest()
    item_id = r.get_json()["id"]

    # The list and the item name the files (never their content); the file is the very bytes sent.
    listed = client.get("/vendors/me/notification-center", headers=customer(84)).get_json()["items"]
    memo = next(i for i in listed if i["id"] == item_id)
    assert memo["files"] == [{"index": 1, "fileName": "Sanction_Memo_SN-77.pdf", "size": len(PDF)},
                             {"index": 2, "fileName": "Annex.pdf", "size": len(PDF) + 5}]
    assert client.get(f"/vendors/me/notification-center/{item_id}", headers=customer(84)).get_json()["files"] == memo["files"]
    view = client.get(f"/vendors/me/notification-center/{item_id}/files/1", headers=customer(84))
    assert view.status_code == 200 and view.data == PDF and view.mimetype == "application/pdf"
    assert view.headers["Content-Disposition"].startswith('inline; filename="Sanction_Memo_SN-77.pdf"')
    assert view.headers["Cache-Control"] == "private, no-store" and view.headers["X-Content-Type-Options"] == "nosniff"
    saved = client.get(f"/vendors/me/notification-center/{item_id}/files/2?download=1", headers=customer(84))
    assert saved.headers["Content-Disposition"].startswith('attachment; filename="Annex.pdf"')

    # Another customer, a file that is not there, a signed-out caller: never the file.
    assert client.get(f"/vendors/me/notification-center/{item_id}/files/1", headers=customer(86)).status_code == 404
    assert client.get(f"/vendors/me/notification-center/{item_id}/files/3", headers=customer(84)).status_code == 404
    assert client.get(f"/vendors/me/notification-center/agr-5/files/1", headers=customer(84)).status_code == 404
    assert client.get(f"/vendors/me/notification-center/{item_id}/files/1").status_code == 401
    # A push without files is as before: no files, and its memo opens from LAS (document).
    assert push(client, EMAIL).status_code == 201
    email = next(i for i in client.get("/vendors/me/notification-center", headers=customer(84)).get_json()["items"] if i["subject"] == EMAIL["subject"])
    assert email["files"] == []


def test_a_repeated_push_keeps_its_files_once(client):
    assert push(client, {**MEMO, "attachments": [pdf_file()]}).status_code == 201
    assert push(client, {**MEMO, "attachments": [pdf_file()]}).get_json() == {"duplicate": True}
    assert len(rows(client, "SELECT * FROM customer_notification_attachment")) == 1


@pytest.mark.parametrize("attachments", [
    "x", [pdf_file()] * (notification_center.MAX_FILES + 1), ["x"], [{**pdf_file(), "file_name": ""}],
    [{**pdf_file(), "content_type": "text/html"}], [{**pdf_file(), "content_base64": "not base64!"}],
    [pdf_file(content=b"<html>not a pdf</html>")], [pdf_file(content=PDF + b"x" * notification_center.MAX_FILE_BYTES)],
])
def test_attachments_are_checked_and_nothing_is_kept_when_wrong(client, attachments):
    r = push(client, {**MEMO, "attachments": attachments})
    assert r.status_code == 400, r.get_json()
    assert rows(client) == [] and rows(client, "SELECT * FROM customer_notification_attachment") == []


def test_file_names_are_made_safe():
    files = notification_center._files([pdf_file(r'..\..//evil"name<>.pdf')])
    assert files[0][0] == ".._.._evil_name_.pdf"  # no path separator or quote is left


def test_missing_attachment_table_answers_503_with_no_notification_kept(client, caplog):
    execute(client, "DROP TABLE customer_notification_attachment;")
    caplog.set_level(logging.DEBUG, logger=notification_center.log.name)
    r = push(client, {**MEMO, "attachments": [pdf_file()]})
    assert r.status_code == 503 and "not set up" in r.get_json()["error"]
    assert rows(client) == [], "never a communication without its PDF: LAS's outbox sends it again"
    assert "customer_notification_attachment.sql" in next(rec.getMessage() for rec in caplog.records if rec.levelno == logging.ERROR)
    # A push without files still goes, and the list still loads (no files named).
    assert push(client, EMAIL).status_code == 201
    mine = client.get("/vendors/me/notification-center", headers=customer(84)).get_json()
    assert mine["unavailable"] == [] and mine["items"][0]["files"] == []


# --- receipt and allocation notices (2026-11-19) -----------------------------------------------------------------------

RECEIPT = {"portal_id": 84, "source_key": "receipt:1000-30000005:approved:k1", "type": "receipt",
           "subject": "Receipt 30000005: payment of Rs.25,000.00 approved", "summary": "Receipt 30000005 has been approved.",
           "body": "Receipt No.: 30000005\nAmount: Rs.25,000.00\nPayment reference / UTR: UTR123", "sanction_no": "SN-77",
           "drawdown_no": "DD-501", "sent_at": "2026-11-19T05:00:00Z", "sent_by": "las.maker"}
ALLOCATION = {**RECEIPT, "source_key": "allocation:1000-30000005:A9", "type": "allocation",
              "subject": "Receipt 30000005: Rs.25,000.00 allocated to your dues"}


def test_receipt_and_allocation_notices_are_kept_listed_and_only_for_their_customer(client):
    assert push(client, RECEIPT).status_code == 201
    assert push(client, ALLOCATION).status_code == 201
    # The next event on the same receipt (its own key) is a notice of its own; the same event told again is the duplicate.
    assert push(client, {**RECEIPT, "source_key": "receipt:1000-30000005:updated:k2"}).status_code == 201
    again = push(client, RECEIPT)
    assert again.status_code == 200 and again.get_json() == {"duplicate": True}
    assert [r["type"] for r in rows(client)] == ["receipt", "allocation", "receipt"]

    body = client.get("/vendors/me/notification-center", headers=customer(84)).get_json()
    assert (body["counts"]["receipt"], body["counts"]["allocation"]) == (2, 1)
    receipts = client.get("/vendors/me/notification-center?type=receipt", headers=customer(84)).get_json()["items"]
    assert {i["link"] for i in receipts} == {"/payments?receipt=30000005"} and {i["source"] for i in receipts} == {"LAS"}
    assert receipts[0]["sanctionNo"] == "SN-77" and receipts[0]["drawdownNo"] == "DD-501"
    assert client.get("/vendors/me/notification-center?type=allocation", headers=customer(84)).get_json()["items"][0]["link"] == "/payments?receipt=30000005"
    # Another customer sees none of it, and cannot open it by id.
    other = client.get("/vendors/me/notification-center", headers=customer(86)).get_json()
    assert not [i for i in other["items"] if i["type"] in ("receipt", "allocation")]
    first_id = rows(client)[0]["notification_id"]
    assert client.get(f"/vendors/me/notification-center/comm-{first_id}", headers=customer(86)).status_code == 404


def test_an_invoice_notice_now_leads_to_the_invoice_screen(client):
    push(client, INVOICE)
    item = client.get("/vendors/me/notification-center?type=invoice", headers=customer(84)).get_json()["items"][0]
    assert item["link"] == "/invoices?invoice=aW52LTEw" and item["document"] == {"kind": "invoice", "id": "aW52LTEw"}


# --- one list, newest first; every notification opens its own record (2026-11-19) ---------------------------------------------

def link_of(client, payload, vendor=84):
    pushed = push(client, payload)
    assert pushed.status_code == 201, pushed.get_json()
    items = client.get("/vendors/me/notification-center", headers=customer(vendor)).get_json()["items"]
    return next(i for i in items if i["id"] == pushed.get_json()["id"])["link"]


def test_every_kind_of_notification_opens_its_own_record(client):
    base = {"portal_id": 84, "subject": "x", "sent_at": "2026-11-19T05:00:00Z"}
    cases = [
        ({"type": "receipt", "source_key": "receipt:1000-30000005:approved:a"}, "/payments?receipt=30000005"),
        ({"type": "allocation", "source_key": "allocation:1000-30000005:A9"}, "/payments?receipt=30000005"),
        ({"type": "invoice", "source_key": "invoice:1", "doc_kind": "invoice", "doc_id": "aW52LTEw"}, "/invoices?invoice=aW52LTEw"),
        ({"type": "drawdown", "source_key": "drawdown:9990-10000257:raised:a", "application_ref": "9990-10000257"}, "/drawdowns?request=9990-10000257"),
        ({"type": "memo", "source_key": "drawdown-approved:9990-10000257", "doc_kind": "drawdown", "doc_id": "9990-10000257"}, "/drawdowns?request=9990-10000257"),
        ({"type": "sanction", "source_key": "sanction:9990-10000254:raised:a", "application_ref": "9990-10000254"}, "/loans?sanction=9990-10000254"),
        ({"type": "memo", "source_key": "sanction-approved:9990-10000249", "doc_kind": "sanction", "doc_id": "9990-10000249"}, "/loans?sanction=9990-10000249"),
        ({"type": "collateral", "source_key": "collateral-shortfall:e1:Initial:2026-11-19", "sanction_no": "100132"}, "/loans?focus=collateral&sanction_no=100132"),
        ({"type": "collateral", "source_key": "collateral-sale:100132:SR1:initiated", "sanction_no": "100132"}, "/loans?focus=collateral&sanction_no=100132"),
        ({"type": "closure", "source_key": "closure:1000-7", "application_ref": "CR-ABCD1234"}, "/loan-closure?request=CR-ABCD1234"),
        ({"type": "closure", "source_key": "closure:1000-8", "application_ref": "CLS-1000-8"}, "/loan-closure?request=CLS-1000-8"),
        ({"type": "closure", "source_key": "closure:nameless"}, "/loan-closure"),
        ({"type": "email", "source_key": "email:welcome"}, "/home"),
        ({"type": "email", "source_key": "email:cr", "application_ref": "1000-55"}, "/loans?sanction=1000-55"),
        # A record LAS did not name still opens the right page, never a broken link.
        ({"type": "receipt", "source_key": "receipt:no-number-here"}, "/payments"),
        ({"type": "drawdown", "source_key": "drawdown:nameless:a"}, "/drawdowns"),
        ({"type": "collateral", "source_key": "collateral-addition:none:a"}, "/loans?focus=collateral"),
    ]
    for extra, expected in cases:
        assert link_of(client, {**base, **extra}) == expected, extra


def test_a_link_is_only_built_from_safe_fields(client):
    base = {"portal_id": 84, "subject": "x", "sent_at": "2026-11-19T05:00:00Z", "type": "drawdown", "source_key": "drawdown:x:a"}
    # The push already refuses a doc_id that is not word characters; an application_ref with a path or script is dropped from the link.
    assert link_of(client, {**base, "application_ref": "../../admin?x=1"}) == "/drawdowns"
    assert link_of(client, {**base, "source_key": "drawdown:y:a", "application_ref": "<script>"}) == "/drawdowns"


def test_the_list_is_one_newest_first_and_the_panel_takes_the_latest_ten(client):
    for n in range(14):
        push(client, {**INVOICE, "type": "email", "doc_kind": None, "doc_id": None, "source_key": f"email:n{n}", "subject": f"Notice {n}",
                      "sent_at": f"2026-11-1{n % 10}T0{n % 10}:00:00Z" if n < 10 else f"2026-11-2{n - 10}T05:00:00Z"})
    body = client.get("/vendors/me/notification-center", headers=customer(84)).get_json()
    stamps = [i["at"] for i in body["items"]]
    assert stamps == sorted(stamps, reverse=True)  # newest first, one list
    latest = client.get("/vendors/me/notification-center?limit=10", headers=customer(84)).get_json()
    assert [i["id"] for i in latest["items"]] == [i["id"] for i in body["items"][:10]] and len(latest["items"]) == 10
    assert latest["unread"] == body["unread"]  # the count is every unread one, not the ten
    # A bad limit is ignored, not an error.
    assert len(client.get("/vendors/me/notification-center?limit=abc", headers=customer(84)).get_json()["items"]) == len(body["items"])


def test_a_new_notification_is_at_the_top_and_unread_then_read_marks_keep_the_history(client):
    push(client, {**EMAIL, "source_key": "email:first", "sent_at": "2026-11-18T05:00:00Z"})
    before = client.get("/vendors/me/notification-center", headers=customer(84)).get_json()
    push(client, {**RECEIPT, "source_key": "receipt:1000-30000009:approved:z", "sent_at": "2026-11-19T09:00:00Z"})
    after = client.get("/vendors/me/notification-center", headers=customer(84)).get_json()
    assert after["items"][0]["subject"] == RECEIPT["subject"] and after["items"][0]["read"] is False
    assert after["unread"] == before["unread"] + 1 and len(after["items"]) == len(before["items"]) + 1  # history kept
    marked = client.post("/vendors/me/notification-center/read", json={"ids": [after["items"][0]["id"]]}, headers=customer(84))
    assert marked.get_json() == {"marked": 1}
    now = client.get("/vendors/me/notification-center", headers=customer(84)).get_json()
    assert now["unread"] == after["unread"] - 1 and now["items"][0]["read"] is True


def test_loan_closure_notices_are_kept_once_with_their_pdfs_and_only_for_their_customer(client):
    """2026-11-23: the checker's approval, a rejection with its reason, and the closure documents as emailed (type closure)."""
    approved = {"portal_id": 84, "type": "closure", "source_key": "closure-approved:1000-CR-ABCD1234", "application_ref": "CR-ABCD1234",
                "subject": "Loan closure request for Facility 9 has been approved", "body": "Sanction No.: 9", "sanction_no": "9", "sent_at": "2026-11-23T05:00:00Z"}
    rejected = {**approved, "source_key": "closure-rejected:1000-CR-ABCD1234", "subject": "Loan closure request for Facility 9 was not approved",
                "summary": "Your loan closure request for Facility 9 was not approved. Reason: Collateral is still pledged."}
    assert push(client, approved).status_code == 201
    assert push(client, approved).get_json() == {"duplicate": True}
    assert push(client, rejected).status_code == 201  # the next step on the same request is its own
    mine = client.get("/vendors/me/notification-center", headers=customer(84)).get_json()["items"]
    closures = [i for i in mine if i["type"] == "closure"]
    assert len(closures) == 2 and all(i["link"] == "/loan-closure?request=CR-ABCD1234" for i in closures)
    assert [i for i in closures if "Collateral is still pledged" in i["summary"]]
    assert not [i for i in client.get("/vendors/me/notification-center", headers=customer(86)).get_json()["items"] if i["type"] == "closure"]
    assert client.get(f"/vendors/me/notification-center/{closures[0]['id']}", headers=customer(86)).status_code == 404
    assert push(client, {**approved, "type": "closures"}).status_code == 400


def test_collateral_notices_are_kept_once_per_key_and_only_for_their_customer(client):
    notice = {"portal_id": 84, "type": "collateral", "source_key": "collateral-sale:100132:SR1:initiated", "subject": "Collateral sale initiated on Sanction 100132",
              "body": "Sanction No.: 100132\nReference: SR1\nStatus: Initiated", "sanction_no": "100132", "sent_at": "2026-11-19T05:00:00Z"}
    assert push(client, notice).status_code == 201
    assert push(client, notice).get_json() == {"duplicate": True}
    assert push(client, {**notice, "source_key": "collateral-sale:100132:SR1:approved"}).status_code == 201  # the next step is its own
    mine = client.get("/vendors/me/notification-center", headers=customer(84)).get_json()["items"]
    assert [i["type"] for i in mine].count("collateral") == 2
    other = client.get("/vendors/me/notification-center", headers=customer(86)).get_json()["items"]
    assert not [i for i in other if i["type"] == "collateral"]
    first = next(i for i in mine if i["type"] == "collateral")
    assert client.get(f"/vendors/me/notification-center/{first['id']}", headers=customer(86)).status_code == 404
    assert client.post("/vendors/me/notification-center/read", json={"ids": [first["id"]]}, headers=customer(86)).get_json() == {"marked": 0}


def test_every_notification_lands_in_exactly_one_of_the_nine_subsections(client):
    """2026-11-23: sanction (Sanction Memo), disbursement (Disbursement Memo), agreement, invoice, receipt, refund, limit (Limit Monitoring),
    prepayment, closure, worked out from what LAS sent and never mixed; a plain email has none and shows only under All. Counts and unread counts
    are per subsection, and the Sanction and Disbursement memos are kept apart."""
    base = {"portal_id": 84, "subject": "x", "sent_at": "2026-11-23T05:00:00Z"}
    cases = [  # (source_key, type, extra fields, expected category)
        ("sanction-approved:1000-55", "memo", {"doc_kind": "sanction", "doc_id": "1000-55"}, "sanction"),
        ("pledge-successful:1000-55", "sanction", {}, "sanction"),
        ("drawdown-approved:1000-77", "memo", {"doc_kind": "drawdown", "doc_id": "1000-77"}, "disbursement"),
        ("drawdown-paid:1000-77", "drawdown", {}, "disbursement"),
        ("agreement-offered:A1", "agreement", {}, "agreement"),
        ("invoice:1", "invoice", {"doc_kind": "invoice", "doc_id": "aW52LTEw"}, "invoice"),
        ("receipt:1000-30000005:approved:a", "receipt", {}, "receipt"),
        ("allocation:1000-30000005:A1", "allocation", {}, "receipt"),
        ("refund-requested:1000-RF-1", "refund", {}, "refund"),
        ("collateral-shortfall:e1:Initial:2026-11-23", "collateral", {}, "limit"),
        ("collateral-sale:100132:SR1:initiated", "collateral", {}, "limit"),
        ("collateral-addition:100132:added:a", "collateral", {}, "limit"),
        ("collateral-repayment:100132:PP-1:initiated", "collateral", {}, "prepayment"),
        ("collateral-repayment:100132:PP-1:performed", "collateral", {}, "prepayment"),
        ("closure-initiated:1000-7", "closure", {}, "closure"),
        ("closure-unpledged:1000-7", "closure", {}, "closure"),
        ("closure:1000-7", "closure", {}, "closure"),
        ("email:welcome", "email", {}, None),
    ]
    for key, kind, extra, _ in cases:
        assert push(client, {**base, "source_key": key, "type": kind, **extra}).status_code == 201, key
    body = client.get("/vendors/me/notification-center", headers=customer(84)).get_json()
    # The fixture's own signed agreement (agr-5) is an Agreement item too.
    assert {c: sum(1 for _, _, _, cat in cases if cat == c) for c in notification_center.CATEGORIES} == {
        "sanction": 2, "disbursement": 2, "agreement": 1, "invoice": 1, "receipt": 2, "refund": 1, "limit": 3, "prepayment": 2, "closure": 3}
    assert body["categoryCounts"] == {"sanction": 2, "disbursement": 2, "agreement": 2, "invoice": 1, "receipt": 2, "refund": 1, "limit": 3, "prepayment": 2, "closure": 3}
    assert body["categoryUnread"] == body["categoryCounts"]
    for category, count in body["categoryCounts"].items():
        filtered = client.get(f"/vendors/me/notification-center?category={category}", headers=customer(84)).get_json()["items"]
        assert len(filtered) == count and all(i["category"] == category for i in filtered), category
        assert [i["at"] for i in filtered] == sorted((i["at"] for i in filtered), reverse=True), category
    # A sanction memo is never among the disbursement ones, and the other way round.
    sanction = client.get("/vendors/me/notification-center?category=sanction", headers=customer(84)).get_json()["items"]
    assert not [i for i in sanction if i["document"] and i["document"]["kind"] == "drawdown"]
    # Another customer sees none of them, and an unknown category filters nothing out.
    assert client.get("/vendors/me/notification-center?category=receipt", headers=customer(86)).get_json()["items"] == []
    assert len(client.get("/vendors/me/notification-center?category=bogus", headers=customer(84)).get_json()["items"]) == len(cases) + 1  # + agr-5


def test_an_older_refund_email_is_filed_under_refund_and_opens_the_refund_screen(client):
    """Refunds approved before 2026-11-20 were pushed as type email keyed refund:<company>-<receipts>:<date>, with their PDF and no record."""
    old = {"portal_id": 84, "type": "email", "source_key": "refund:9990-10000105:2026-11-18", "subject": "Refund from receipt 10000105 - Refund Details attached",
           "sent_at": "2026-11-18T16:40:04Z", "attachment": "Refund_Details_Receipt_10000105.pdf"}
    assert push(client, old).status_code == 201
    items = client.get("/vendors/me/notification-center?category=refund", headers=customer(84)).get_json()["items"]
    assert [(i["type"], i["category"], i["link"]) for i in items] == [("email", "refund", "/refunds")]
    assert notification_center._category("email", "refund:9990-1:2026-11-18") == "refund"
    assert notification_center._category("email", "email:welcome") is None


def test_a_limit_monitoring_alert_is_in_the_limit_tab_and_opens_its_sanctions_collateral(client):
    """LAS's Limit Monitoring alert is an email keyed limit-alert:<id> with its sanction; the shortfall notice is type collateral. Both are the
    Limit Monitoring subsection, both open the sanction's collateral view; a plain email is in no subsection."""
    alert = {"portal_id": 84, "type": "email", "source_key": "limit-alert:LMA-1", "subject": "Limit alert: facility 9990-100442",
             "summary": "Limit alert for facility 9990-100442 (Sanction 100442): the outstanding is above the updated maximum loan amount.",
             "body": "<p>The outstanding balance is above the updated maximum loan amount.</p>", "sanction_no": "100442", "sent_at": "2026-11-24T09:00:00Z"}
    shortfall = {"portal_id": 84, "type": "collateral", "source_key": "collateral-shortfall:E1:initial:2026-11-23", "subject": "Collateral Shortfall Notice",
                 "sanction_no": "100442", "sent_at": "2026-11-23T09:00:00Z"}
    plain = {"portal_id": 84, "type": "email", "source_key": "email:welcome", "subject": "Welcome", "sent_at": "2026-11-22T09:00:00Z"}
    for notice in (alert, shortfall, plain):
        assert push(client, notice).status_code == 201
    items = client.get("/vendors/me/notification-center?category=limit", headers=customer(84)).get_json()["items"]
    assert [(i["subject"], i["category"], i["link"]) for i in items] == [
        ("Limit alert: facility 9990-100442", "limit", "/loans?focus=collateral&sanction_no=100442"),
        ("Collateral Shortfall Notice", "limit", "/loans?focus=collateral&sanction_no=100442"),
    ]
    assert items[0]["hasBody"] is True
    assert notification_center._category("email", "limit-alert:x") == "limit"
    assert notification_center._category("email", "email:welcome") is None


def test_a_memo_with_no_document_kind_is_told_apart_by_its_key():
    assert notification_center._category("memo", "drawdown-approved:1000-77", None) == "disbursement"
    assert notification_center._category("memo", "sanction-approved:1000-55", None) == "sanction"
    assert notification_center._category("memo", "x", "drawdown") == "disbursement"
    assert notification_center._category("email", "email:x", None) is None
