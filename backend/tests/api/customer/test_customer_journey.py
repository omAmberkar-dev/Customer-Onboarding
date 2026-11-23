"""My loans (customer_journey.py): the signed-in customer's journey and PDFs, read from a stand-in for LAS's customer
journey API. The key goes in X-Portal-Key and never to the browser, the portal id is always the signed-in customer's,
nothing is asked of LAS before onboarding is approved, PDFs stream through, and LAS's failures reach the customer only
as plain words."""
import json
import sqlite3
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

import pytest

import app as portal
from portal.core import auth
from portal.api.customer import customer_journey
from portal.core import sqlite_db

KEY = "test-journey-key"
PDF = b"%PDF-1.4\n" + b"x" * 200_000 + b"\n%%EOF"
JOURNEY = {"onboarded": True, "customerNo": "100440", "steps": [{"key": "onboarding", "state": "done"}],
           "sanctions": [{"id": "1000-11", "statusLabel": "Approved", "hasDocument": True}], "drawdowns": [], "invoices": [],
           "invoicesAvailable": True}


INVOICES = {"onboarded": True, "customerNo": "100440", "invoicesAvailable": True, "statusAvailable": True, "invoices": [
    {"id": "aW52LTEw", "invoiceNo": "FY:26-27/12", "invoiceDate": "2026-11-01", "kind": "Dues", "title": "Dues for Oct 2026",
     "month": "2026-10", "dueDate": "2026-10-31", "amount": 5000, "currency": "INR", "status": "overdue", "sanctionNo": "100411",
     "drawdownNo": "23000068", "hasDocument": True}]}

OWN_DOCUMENTS = {"/api/customer-portal/documents/sanction/1000-11", "/api/customer-portal/documents/drawdown/1000-501",
                 "/api/customer-portal/documents/invoice/aW52LTEw"}


class FakeLas(BaseHTTPRequestHandler):
    calls = []
    answer = None  # (status, content_type, body) overriding the default reply

    def do_GET(self):  # noqa: N802 - http.server's name
        url = urlparse(self.path)
        FakeLas.calls.append({"path": url.path, "query": parse_qs(url.query), "key": self.headers.get("X-Portal-Key")})
        if self.headers.get("X-Portal-Key") != KEY:
            return self._send(401, "application/json", json.dumps({"error": "Invalid or missing X-Portal-Key."}).encode())
        if FakeLas.answer:
            return self._send(*FakeLas.answer)
        portal_id = parse_qs(url.query).get("portalId", [""])[0]
        if url.path == "/api/customer-portal/journey":
            return self._send(200, "application/json", json.dumps(JOURNEY).encode())
        if url.path == "/api/customer-portal/invoices":
            return self._send(200, "application/json", json.dumps(INVOICES).encode())
        # LAS answers a document only for the customer it belongs to (here everything is portal 84's).
        if url.path in OWN_DOCUMENTS and portal_id == "84":
            return self._send(200, "application/pdf", PDF, {"Content-Disposition": 'inline; filename="Sanction_Memo_100411.pdf"'})
        return self._send(404, "application/json", json.dumps({"error": "Document not found."}).encode())

    def _send(self, status, content_type, body, headers=None):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        for name, value in (headers or {}).items():
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


@pytest.fixture(scope="module")
def las():
    server = ThreadingHTTPServer(("127.0.0.1", 0), FakeLas)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_address[1]}"
    server.shutdown()


@pytest.fixture
def client(tmp_path, monkeypatch, las):
    path = tmp_path / "journey.db"
    db = sqlite3.connect(path)
    db.executescript("""
        CREATE TABLE vendor (vendor_id INTEGER PRIMARY KEY, email TEXT, status TEXT, submission_round INTEGER);
        INSERT INTO vendor VALUES (84, 'c@x.test', 'active', 1), (85, 'd@x.test', 'Pending', 1), (86, 'e@x.test', 'active', 1);
    """)
    db.close()
    monkeypatch.setattr(auth, "get_connection", lambda: sqlite_db.Connection(path))
    monkeypatch.setenv("LAS_API_URL", las + "/")
    # The developer's .env names a deployed LAS as the fallback: a route the stand-in lacks must not reach it from a test run.
    monkeypatch.setenv("LAS_API_URL_FALLBACK", "")
    monkeypatch.setenv("PORTAL_JOURNEY_KEY", KEY)
    FakeLas.calls.clear()
    FakeLas.answer = None
    return portal.app.test_client()


def signed_in(vendor_id):
    return {"Authorization": f"Bearer {auth.issue_token(vendor_id, 'c@x.test')}"}


def test_sign_in_is_required(client):
    assert client.get("/vendors/me/loans").status_code == 401
    assert client.get("/vendors/me/loans/documents/sanction/1000-11").status_code == 401
    assert FakeLas.calls == []


def test_journey_is_the_signed_in_customers_with_the_key_server_side(client):
    r = client.get("/vendors/me/loans", headers=signed_in(84))
    assert r.status_code == 200
    assert r.get_json()["sanctions"][0]["statusLabel"] == "Approved" and r.get_json()["stage"] == "active"
    assert FakeLas.calls == [{"path": "/api/customer-portal/journey", "query": {"portalId": ["84"]}, "key": KEY}]
    assert KEY not in r.get_data(as_text=True)


def test_another_vendor_id_in_the_request_is_refused(client):
    # The portal id sent to LAS is the token's, never one the browser names.
    assert client.get("/vendors/me/loans?vendor_id=85", headers=signed_in(84)).status_code == 403
    assert FakeLas.calls == []


def test_before_onboarding_is_approved_there_is_an_empty_journey_and_no_call(client):
    r = client.get("/vendors/me/loans", headers=signed_in(85))
    assert r.status_code == 200
    assert r.get_json()["onboarded"] is False and r.get_json()["stage"] == "maker_review"
    assert client.get("/vendors/me/loans/documents/sanction/1000-11", headers=signed_in(85)).status_code == 403
    assert FakeLas.calls == []


def test_a_pdf_streams_through(client):
    r = client.get("/vendors/me/loans/documents/sanction/1000-11", headers=signed_in(84))
    assert r.status_code == 200 and r.mimetype == "application/pdf"
    assert r.headers["Content-Disposition"] == 'inline; filename="Sanction_Memo_100411.pdf"'
    assert r.headers["Cache-Control"] == "private, no-store"
    assert r.get_data() == PDF
    assert FakeLas.calls[-1]["query"] == {"portalId": ["84"]}


@pytest.mark.parametrize("path", ["/documents/sanction/1000-21", "/documents/receipt/1000-11", "/documents/sanction/..%2Fjourney"])
def test_a_document_that_is_not_theirs_is_not_found(client, path):
    r = client.get("/vendors/me/loans" + path, headers=signed_in(84))
    assert r.status_code == 404
    # A path that is not a document at all never reaches LAS; one that is, LAS refuses (not this customer's).
    assert all(call["path"].startswith("/api/customer-portal/documents/sanction/1000-21") for call in FakeLas.calls)


@pytest.mark.parametrize("setup", ["wrong_key", "no_url", "las_down", "las_failed", "not_a_pdf"])
def test_failures_reach_the_customer_in_plain_words(client, monkeypatch, setup):
    if setup == "wrong_key":
        monkeypatch.setenv("PORTAL_JOURNEY_KEY", "something-else")
    elif setup == "no_url":
        monkeypatch.delenv("LAS_API_URL")
    elif setup == "las_down":
        monkeypatch.setenv("LAS_API_URL", "http://127.0.0.1:9")
    elif setup == "las_failed":
        FakeLas.answer = (503, "application/json", json.dumps({"error": "SAP said: ZFS_LAS_WEB_T001 dump"}).encode())
    else:
        FakeLas.answer = (200, "text/html", b"<html>login</html>")
    for path in ("/vendors/me/loans", "/vendors/me/loans/documents/sanction/1000-11"):
        r = client.get(path, headers=signed_in(84))
        assert r.status_code == 503, (setup, path)
        assert r.get_json() == {"error": customer_journey.UNAVAILABLE}


def test_each_customer_is_asked_about_as_themselves(client):
    client.get("/vendors/me/loans", headers=signed_in(84))
    client.get("/vendors/me/loans?portalId=84", headers=signed_in(86))
    assert [call["query"]["portalId"] for call in FakeLas.calls] == [["84"], ["86"]]


@pytest.mark.parametrize("path", ["sanction/1000-11", "drawdown/1000-501", "invoice/aW52LTEw"])
def test_another_customers_sanction_drawdown_or_invoice_is_refused(client, path):
    # Portal 84's documents: 84 gets them, 86 asking for the same ids is refused (LAS checks them against 86's own loans).
    assert client.get(f"/vendors/me/loans/documents/{path}", headers=signed_in(84)).status_code == 200
    r = client.get(f"/vendors/me/loans/documents/{path}?portalId=84", headers=signed_in(86))
    assert r.status_code == 404 and r.get_json() == {"error": customer_journey.NOT_FOUND}
    assert FakeLas.calls[-1]["query"] == {"portalId": ["86"]}


# --- collateral (2026-11-16): LAS's new journey keys reach the customer exactly as LAS sent them -----------------------

LINE = {"lineNo": 1, "security": "Reliance Industries", "securityClass": "Equity", "isin": "INE002A01018", "quantity": 1000,
        "unitValue": 2500.5, "value": 2500500, "ltvPct": 50, "maxLoanAmount": 1250250, "currency": "INR",
        "pledgeStatus": "Pledged", "dealNo": "D-77"}
COLLATERAL = {
    "sanctions": [{"id": "1000-11", "statusLabel": "Approved", "hasDocument": True, "collateral": [LINE, {**LINE, "lineNo": 2, "pledgeStatus": ""}]}],
    "collateralSummary": {"currency": "INR", "totalValue": 2500500, "eligibleLoanAmount": 1250250, "sanctionedAmount": 1000000,
                          "outstanding": None, "ltvPct": None, "status": "Shortfall", "shortfallAmount": 12000.75, "asOf": "2026-11-15"},
    "collateralAvailable": False,
    "collateralRequests": [{"id": "CR-1", "type": "Top-up", "status": "Reversed", "createdAt": "2026-11-14T10:00:00Z", "lines": [LINE]}],
}


def test_collateral_keys_pass_through_unchanged(client):
    FakeLas.answer = (200, "application/json", json.dumps({**JOURNEY, **COLLATERAL}).encode())
    body = client.get("/vendors/me/loans", headers=signed_in(84)).get_json()
    for key, value in COLLATERAL.items():
        assert body[key] == value, key
    assert body["stage"] == "active"


def test_an_older_las_without_collateral_keys_still_answers(client):
    body = client.get("/vendors/me/loans", headers=signed_in(84)).get_json()
    assert body["sanctions"] == JOURNEY["sanctions"]
    assert not {"collateralSummary", "collateralAvailable", "collateralRequests"} & body.keys()


# --- the Invoice screen's LAS invoices (2026-11-19) --------------------------------------------------------------------

def test_las_invoices_are_the_signed_in_customers_with_the_key_server_side(client):
    r = client.get("/vendors/me/loans/invoices", headers=signed_in(84))
    assert r.status_code == 200
    body = r.get_json()
    assert body["invoices"][0]["invoiceNo"] == "FY:26-27/12" and body["invoices"][0]["status"] == "overdue" and body["stage"] == "active"
    assert FakeLas.calls == [{"path": "/api/customer-portal/invoices", "query": {"portalId": ["84"]}, "key": KEY}]
    assert KEY not in r.get_data(as_text=True)


def test_las_invoices_need_sign_in_and_never_take_another_customers_id(client):
    assert client.get("/vendors/me/loans/invoices").status_code == 401
    assert client.get("/vendors/me/loans/invoices?vendor_id=85", headers=signed_in(84)).status_code == 403
    assert FakeLas.calls == []


def test_before_onboarding_there_are_no_las_invoices_and_no_call(client):
    r = client.get("/vendors/me/loans/invoices", headers=signed_in(85))
    assert r.status_code == 200 and r.get_json()["invoices"] == [] and r.get_json()["onboarded"] is False
    assert FakeLas.calls == []


@pytest.mark.parametrize("answer", [(200, "application/json", b"not json"), (200, "application/json", b'{"onboarded": true}'),
                                    (503, "application/json", b'{"error": "SAP said no"}')])
def test_unreadable_las_invoices_are_a_plain_503(client, answer):
    FakeLas.answer = answer
    r = client.get("/vendors/me/loans/invoices", headers=signed_in(84))
    assert r.status_code == 503 and r.get_json()["error"] == customer_journey.UNAVAILABLE
    assert "SAP" not in r.get_data(as_text=True)
