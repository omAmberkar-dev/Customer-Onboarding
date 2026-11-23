"""The Refund screen's backend (customer_refunds.py) and LAS's refund push (notification_center.py, type refund), on a throwaway
SQLite database with LAS stubbed. Test data only, in the shape of LAS's push contract, never presented as live.

* push: the refund record, its notification and its PDF are kept together, once; a refund push without a valid record is refused
  with nothing kept; a repeated approval (same notification key, or the same refund id under another key) is a duplicate;
* list and PDF: only the signed-in customer's own refunds and files, another customer's answer as if absent; a refund without its
  PDF is still listed (pdf null) and its PDF route says so; an unreadable table is `unavailable`, never an empty list;
* the notification opens its refund on the screen (/refunds?refund=<id>).
"""
import base64
import hashlib
import sqlite3

import pytest

import app as portal
from portal.api.customer import customer_home, notification_center, notifications_feed
from portal.core import auth, sqlite_db
from portal.integrations import las_central
from portal.services import central_agreements
from conftest import APP_MODULES  # noqa: E402,F401
from test_notification_center import KEY, SCHEMA, customer, execute, push, rows  # noqa: E402

REFUND_TABLE = """
CREATE TABLE customer_refund (refund_id INTEGER PRIMARY KEY AUTOINCREMENT, vendor_id INTEGER NOT NULL, notification_id INTEGER NOT NULL,
  refund_ref TEXT NOT NULL, amount NUMERIC NOT NULL, currency TEXT NOT NULL DEFAULT 'INR', refund_date DATE, approved_at DATETIME NOT NULL,
  status TEXT NOT NULL DEFAULT 'Approved', sanction_nos TEXT, drawdown_nos TEXT, receipts_json TEXT, created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
  UNIQUE (vendor_id, refund_ref), UNIQUE (notification_id));
"""
PDF = b"%PDF-1.4\n1 0 obj << /Type /Catalog >> endobj\ntrailer << /Root 1 0 R >>\n%%EOF\n"
NAME = "Refund_Details_700000121_2026-11-20.pdf"
RECORD = {
    "ref": "RF-1A2B3C4D", "amount": 1000, "currency": "INR", "date": "2026-11-20", "approved_at": "2026-11-20T09:30:00Z",
    "sanction_nos": ["100451"], "drawdown_nos": ["70000001"],
    "receipts": [
        {"receiptNo": "R-901", "receiptDate": "2026-11-10", "utrNo": "UTR1", "sanctionNo": "100451", "disbursementNo": "70000001",
         "receiptAmount": 5000, "keptForDues": 4000, "refundAmount": 600},
        {"receiptNo": "R-902", "receiptDate": "2026-11-11", "utrNo": "UTR2", "sanctionNo": "100451", "disbursementNo": "70000001",
         "receiptAmount": 900, "keptForDues": 500, "refundAmount": 400},
    ],
}


def refund_push(**over):
    body = {
        "portal_id": 84, "source_key": "refund:1000-RF-1A2B3C4D", "type": "refund", "subject": "Refund from 2 receipts – Refund Details attached",
        "summary": "Refund of ₹1,000.00 from 2 receipts.", "application_ref": "RF-1A2B3C4D", "sanction_no": "100451", "drawdown_no": "70000001",
        "attachment": NAME, "sent_at": "2026-11-20T09:31:00Z", "sent_by": "las.checker", "refund": RECORD,
        "attachments": [{"file_name": NAME, "content_type": "application/pdf", "content_base64": base64.b64encode(PDF).decode()}],
    }
    return {**body, **over}


@pytest.fixture
def client(tmp_path, monkeypatch):
    path = tmp_path / "refunds.db"
    db = sqlite3.connect(path)
    db.executescript(SCHEMA + REFUND_TABLE)
    db.close()

    def connect():
        return sqlite_db.Connection(path)

    for module in (auth, customer_home, notifications_feed, notification_center, *APP_MODULES):
        monkeypatch.setattr(module, "get_connection", connect)
    monkeypatch.setattr(notification_center, "_reported_missing", set())
    monkeypatch.setattr(las_central, "list_agreements", lambda vid: {"items": []})
    central_agreements._cache.clear()
    monkeypatch.setenv("LAS_INTEGRATION_KEY", KEY)
    c = portal.app.test_client()
    c.path = path
    return c


def refunds_of(client):
    return rows(client, "SELECT * FROM customer_refund ORDER BY refund_id")


# --- LAS's push -------------------------------------------------------------------------------------------------------

def test_refund_push_keeps_the_record_the_notification_and_the_pdf_together(client):
    r = push(client, refund_push())
    assert r.status_code == 201
    [note] = rows(client)
    assert (note["type"], note["application_ref"], note["vendor_id"]) == ("refund", "RF-1A2B3C4D", 84)
    [kept] = refunds_of(client)
    assert (kept["vendor_id"], kept["refund_ref"], kept["amount"], kept["currency"], kept["status"]) == (84, "RF-1A2B3C4D", 1000, "INR", "Approved")
    assert (kept["sanction_nos"], kept["drawdown_nos"], kept["refund_date"], kept["approved_at"]) == ("100451", "70000001", "2026-11-20", "2026-11-20 09:30:00")
    assert kept["notification_id"] == note["notification_id"]
    [file] = rows(client, "SELECT * FROM customer_notification_attachment")
    assert (file["file_name"], file["sha256"]) == (NAME, hashlib.sha256(PDF).hexdigest()) and bytes(file["content"]) == PDF


def test_a_refund_push_without_a_valid_record_is_refused_and_nothing_is_kept(client):
    bad_records = [
        None, "RF-1A2B3C4D", {**RECORD, "ref": "RF-OTHER"}, {**RECORD, "ref": ""}, {**RECORD, "amount": 0}, {**RECORD, "amount": -5},
        {**RECORD, "amount": "lots"}, {**RECORD, "receipts": []}, {**RECORD, "receipts": ["R-901"]}, {**RECORD, "currency": "RUPEES"},
        {**RECORD, "approved_at": "yesterday"}, {**RECORD, "receipts": [{**RECORD["receipts"][0], "refundAmount": -1}]},
    ]
    for bad in bad_records:
        assert push(client, refund_push(refund=bad)).status_code == 400, bad
    assert push(client, {k: v for k, v in refund_push().items() if k != "refund"}).status_code == 400
    assert rows(client) == [] and refunds_of(client) == []


def test_the_same_approval_told_twice_is_kept_once(client):
    assert push(client, refund_push()).status_code == 201
    again = push(client, refund_push())
    assert (again.status_code, again.get_json()) == (200, {"duplicate": True})
    # The same refund under another notification key is still the same refund: no second notification is left behind.
    other = push(client, refund_push(source_key="refund:1000-RF-1A2B3C4D-retry"))
    assert (other.status_code, other.get_json()) == (200, {"duplicate": True})
    assert len(rows(client)) == 1 and len(refunds_of(client)) == 1
    assert len(rows(client, "SELECT * FROM customer_notification_attachment")) == 1
    # Another customer's refund may carry any id of its own.
    assert push(client, refund_push(portal_id=86, source_key="refund:1000-RF-1A2B3C4D-86")).status_code == 201
    assert len(refunds_of(client)) == 2


def test_the_notification_opens_its_refund_on_the_screen(client):
    push(client, refund_push())
    items = client.get("/vendors/me/notification-center", headers=customer(84)).get_json()["items"]
    [item] = [i for i in items if i["type"] == "refund"]
    assert item["link"] == "/refunds?refund=RF-1A2B3C4D"
    assert item["files"][0]["fileName"] == NAME


# --- the customer's screen --------------------------------------------------------------------------------------------

def test_the_list_is_the_signed_in_customers_own(client):
    push(client, refund_push())
    push(client, refund_push(portal_id=86, source_key="k86", application_ref="RF-OTHER99", refund={**RECORD, "ref": "RF-OTHER99", "amount": 77}))
    mine = client.get("/vendors/me/refunds", headers=customer(84)).get_json()
    assert mine["unavailable"] is False
    [r] = mine["refunds"]
    assert (r["id"], r["refundNo"], r["amount"], r["currency"], r["status"]) == ("RF-1A2B3C4D", "RF-1A2B3C4D", 1000, "INR", "Approved")
    assert (r["sanctionNos"], r["drawdownNos"], r["refundDate"], r["approvedAt"]) == (["100451"], ["70000001"], "2026-11-20", "2026-11-20T09:30:00")
    assert [x["receiptNo"] for x in r["receipts"]] == ["R-901", "R-902"] and r["receipts"][0]["refundAmount"] == 600
    assert r["pdf"] == {"fileName": NAME, "size": len(PDF)}
    theirs = client.get("/vendors/me/refunds", headers=customer(86)).get_json()["refunds"]
    assert [x["id"] for x in theirs] == ["RF-OTHER99"] and theirs[0]["amount"] == 77
    assert client.get("/vendors/me/refunds").status_code == 401


def test_the_newest_approval_comes_first(client):
    push(client, refund_push())
    push(client, refund_push(source_key="k2", application_ref="RF-LATER001", refund={**RECORD, "ref": "RF-LATER001", "approved_at": "2026-11-21T10:00:00Z"}))
    ids = [r["id"] for r in client.get("/vendors/me/refunds", headers=customer(84)).get_json()["refunds"]]
    assert ids == ["RF-LATER001", "RF-1A2B3C4D"]


def test_the_pdf_is_served_to_its_customer_only(client):
    push(client, refund_push())
    view = client.get("/vendors/me/refunds/RF-1A2B3C4D/pdf", headers=customer(84))
    assert view.status_code == 200 and view.mimetype == "application/pdf" and view.data == PDF
    assert view.headers["Content-Disposition"].startswith("inline")
    save = client.get("/vendors/me/refunds/RF-1A2B3C4D/pdf?download=1", headers=customer(84))
    assert save.headers["Content-Disposition"].startswith("attachment") and NAME in save.headers["Content-Disposition"]
    assert save.headers["Cache-Control"] == "private, no-store"
    # Another customer's request is answered exactly as one for a refund that does not exist.
    other = client.get("/vendors/me/refunds/RF-1A2B3C4D/pdf", headers=customer(86))
    missing = client.get("/vendors/me/refunds/RF-NOSUCH00/pdf", headers=customer(86))
    assert (other.status_code, other.get_json()) == (missing.status_code, missing.get_json()) == (404, {"error": "We couldn't find that refund."})
    assert client.get("/vendors/me/refunds/RF-1A2B3C4D/pdf").status_code == 401
    assert client.get("/vendors/me/refunds/bad%20ref/pdf", headers=customer(84)).status_code == 404


def test_a_refund_without_its_pdf_is_still_listed_and_says_so(client):
    push(client, refund_push(attachments=None))
    [r] = client.get("/vendors/me/refunds", headers=customer(84)).get_json()["refunds"]
    assert r["id"] == "RF-1A2B3C4D" and r["pdf"] is None
    gone = client.get("/vendors/me/refunds/RF-1A2B3C4D/pdf", headers=customer(84))
    assert gone.status_code == 404 and "isn't available" in gone.get_json()["error"]


def test_an_unreadable_table_is_unavailable_not_an_empty_list(client):
    execute(client, "DROP TABLE customer_refund;")
    r = client.get("/vendors/me/refunds", headers=customer(84))
    assert r.status_code == 200 and r.get_json() == {"refunds": [], "unavailable": True}
    # LAS's push is told to try again, so its outbox keeps the refund.
    assert push(client, refund_push()).status_code == 503
    assert rows(client) == []
    pdf = client.get("/vendors/me/refunds/RF-1A2B3C4D/pdf", headers=customer(84))
    assert pdf.status_code == 503


def test_a_refund_requested_or_paid_is_a_notice_with_its_pdf_and_no_record(client):
    """2026-11-23: LAS tells the Notification Center when a refund is asked for and when it is paid, each with its own PDF. Neither is an approved
    refund, so neither is a record on the Refund screen; both open /refunds?refund=<RF id>. Any other refund push still needs its record."""
    asked = {k: v for k, v in refund_push().items() if k != "refund"}
    asked.update(source_key="refund-requested:1000-RF-1A2B3C4D", subject="Refund request RF-1A2B3C4D for Rs.600.00", attachment="Refund_Request_RF-1A2B3C4D.pdf")
    asked["attachments"][0]["file_name"] = "Refund_Request_RF-1A2B3C4D.pdf"
    assert push(client, asked).status_code == 201
    assert push(client, asked).get_json() == {"duplicate": True}
    paid = {**asked, "source_key": "refund-paid:1000-RF-1A2B3C4D", "subject": "Refund RF-1A2B3C4D paid: Rs.600.00"}
    assert push(client, paid).status_code == 201  # the next step of the same refund is its own notice
    assert refunds_of(client) == [], "no refund record: the Refund screen lists approved refunds only"
    items = client.get("/vendors/me/notification-center", headers=customer(84)).get_json()["items"]
    mine = [i for i in items if i["type"] == "refund"]
    assert len(mine) == 2 and all(i["link"] == "/refunds?refund=RF-1A2B3C4D" for i in mine)
    assert [f["fileName"] for f in mine[0]["files"]] == ["Refund_Request_RF-1A2B3C4D.pdf"]
    # Any other key without a record is refused as before.
    assert push(client, {**asked, "source_key": "refund:1000-RF-X"}).status_code == 400
    assert push(client, {**asked, "source_key": "k-no-record"}).status_code == 400
