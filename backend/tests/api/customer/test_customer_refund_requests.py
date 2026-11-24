"""Refund requests (customer_refund_requests.py) on a real throwaway SQLite database, with LAS stubbed (test data in the shape of
LAS's contract, never live): options and requests are read from LAS for the signed-in customer; a request is shape-checked and
sent to LAS (POST) with the signed-in customer's portalId, never the body's; LAS's 400 / 409 words reach the customer; LAS down ->
503 on a send, unavailable on a read. The portal keeps no refund request table."""
import json
import sqlite3
from types import SimpleNamespace

import pytest
import requests

from portal.services import agreement_hold
import app as portal
from conftest import APP_MODULES  # noqa: E402,F401
from portal.core import auth
from portal.integrations import las_client
from portal.api.customer import customer_refund_requests
from portal.core import sqlite_db

JOURNEY_KEY = "test-journey-key"
SCHEMA = """
CREATE TABLE vendor (vendor_id INTEGER PRIMARY KEY, email TEXT, name TEXT, vendor_legal_name TEXT, status TEXT, submission_round INTEGER);
CREATE TABLE audit_log (id INTEGER PRIMARY KEY AUTOINCREMENT, entity_type TEXT, entity_id TEXT, action TEXT, actor TEXT, before_value TEXT,
  after_value TEXT, created_at DATETIME DEFAULT CURRENT_TIMESTAMP);
CREATE TABLE vendor_agreement (agreement_id INTEGER PRIMARY KEY, agreement_no TEXT, vendor_id INTEGER, version INTEGER, status TEXT,
  terms_json TEXT, expires_at DATETIME, signed_at DATETIME, declined_at DATETIME);
CREATE TABLE agreement_event (event_id INTEGER PRIMARY KEY, agreement_id INTEGER, event_type TEXT, actor TEXT, detail TEXT, ip TEXT,
  created_at DATETIME);
INSERT INTO vendor (vendor_id, email, vendor_legal_name, status, submission_round)
  VALUES (84, 'a@x.test', 'Osprey Ltd', 'active', 1), (86, 'b@x.test', 'Kestrel Ltd', 'active', 1), (90, 'c@x.test', 'New Ltd', 'submitted', 1);
INSERT INTO vendor_agreement VALUES (1, 'AGR-1', 84, 2, 'signed', '{}', NULL, '2026-11-01 10:00:00', NULL);
INSERT INTO agreement_event VALUES (5, 1, 'signed', 'vendor', NULL, NULL, '2026-11-01 10:00:00');
"""
RECEIPT = {"receiptId": "r1", "srNo": "R-901", "date": "2026-11-10", "utrNo": "UTR1", "sanctionNo": "100451", "disbursementNo": "700001",
           "amount": 5000.0, "dues": 4000.0, "excess": 1000.0, "currency": "INR", "open": False}
OPTIONS = {"receipts": [RECEIPT], "asOf": "2026-11-20T10:00:00"}
REQ = {"id": "RR-1", "status": "Requested", "source": "customer", "amount": 600.0, "currency": "INR", "requestedAt": "2026-11-20T10:00:00",
       "lines": [{"receiptId": "r1", "srNo": "R-901", "amount": 600.0}], "remark": "", "history": [{"at": "2026-11-20T10:00:00", "action": "Requested"}]}
BODY = {"lines": [{"receiptId": "r1", "amount": 600}], "note": "Please refund"}


@pytest.fixture
def client(tmp_path, monkeypatch):
    path = tmp_path / "rr.db"
    db = sqlite3.connect(path)
    db.executescript(SCHEMA)
    db.close()

    def connect():
        return sqlite_db.Connection(path)

    for module in (auth, customer_refund_requests, *APP_MODULES):
        monkeypatch.setattr(module, "get_connection", connect)
    c = portal.app.test_client()
    c.path = path
    return c


class FakeResponse:
    def __init__(self, status, body=None, text=None):
        self.status_code = status
        self._body = body
        self.headers = {"Content-Type": "application/json" if body is not None else "text/html"}
        self.text = text if text is not None else json.dumps(body)

    def json(self):
        if self._body is None:
            raise ValueError("not JSON")
        return self._body


@pytest.fixture
def las_api(monkeypatch):
    monkeypatch.setenv("LAS_API_URL", "http://las.test/")
    monkeypatch.setenv("PORTAL_JOURNEY_KEY", JOURNEY_KEY)
    fake = SimpleNamespace(calls=[], options=FakeResponse(200, OPTIONS), list=FakeResponse(200, {"requests": [REQ]}),
                           post=FakeResponse(201, {"request": REQ}))

    def answer(method):
        def call(url, **kwargs):
            fake.calls.append({"method": method, "url": url, **kwargs})
            reply = fake.post if method == "post" else (fake.options if url.endswith("/refund-options") else fake.list)
            if isinstance(reply, Exception):
                raise reply
            return reply
        return call

    las_client.reset()
    for method in ("get", "post"):
        monkeypatch.setattr(las_client.requests, method, answer(method))
    return fake


@pytest.fixture(autouse=True)
def signed_customer(monkeypatch):
    monkeypatch.setattr(agreement_hold, "has_signed", lambda vendor_id: True)
    monkeypatch.setattr(agreement_hold, "state_for", lambda vendor_id, status, today=None: ({"on_hold": False, "reason": None}, None))


def customer(vendor_id):
    return {"Authorization": f"Bearer {auth.issue_token(vendor_id, 'x@x.test')}"}


def sends(fake):
    return [c for c in fake.calls if c["method"] == "post"]


def audits(client):
    conn = sqlite3.connect(client.path)
    try:
        return conn.execute("SELECT entity_id, action, actor FROM audit_log WHERE entity_type = 'refund_request'").fetchall()
    finally:
        conn.close()


# --- reads ------------------------------------------------------------------------------------------------------------

def test_options_are_read_from_las_for_the_signed_in_customer_only(client, las_api):
    r = client.get("/vendors/me/refund-options?portalId=86", headers=customer(84))
    assert r.status_code == 200
    assert r.get_json() == {"receipts": [RECEIPT], "asOf": OPTIONS["asOf"], "notAvailable": [], "unavailable": False}
    [call] = las_api.calls
    assert call["url"] == "http://las.test/api/customer-portal/refund-options" and call["params"] == {"portalId": 84}
    assert call["headers"] == {"X-Portal-Key": JOURNEY_KEY}


def test_requests_are_read_from_las_for_the_signed_in_customer_only(client, las_api):
    r = client.get("/vendors/me/refund-requests?portalId=84", headers=customer(86))
    assert r.status_code == 200 and r.get_json() == {"requests": [REQ], "unavailable": False}
    [call] = las_api.calls
    assert call["url"] == "http://las.test/api/customer-portal/refund-requests" and call["params"] == {"portalId": 86}


@pytest.mark.parametrize("reply", [
    requests.ConnectionError("connection refused"),
    FakeResponse(503, {"error": "SAP is not reachable."}),
    FakeResponse(200, None, text="<html>not json</html>"),
    FakeResponse(200, {"items": []}),
    FakeResponse(401, {"error": "Invalid or missing X-Portal-Key."}),
])
def test_reads_when_las_is_unreachable_say_so_and_never_pass_for_empty(client, las_api, reply):
    las_api.options = las_api.list = reply
    r = client.get("/vendors/me/refund-requests", headers=customer(84))
    assert (r.status_code, r.get_json()) == (200, {"requests": [], "unavailable": True})
    r = client.get("/vendors/me/refund-options", headers=customer(84))
    assert (r.status_code, r.get_json()) == (200, {"receipts": [], "asOf": None, "notAvailable": [], "unavailable": True})


def test_reads_when_las_is_not_set_up_say_unavailable(client, las_api, monkeypatch):
    monkeypatch.delenv("PORTAL_JOURNEY_KEY")
    assert client.get("/vendors/me/refund-requests", headers=customer(84)).get_json()["unavailable"] is True
    assert client.get("/vendors/me/refund-options", headers=customer(84)).get_json()["unavailable"] is True
    assert las_api.calls == []


def test_auth_is_required_and_only_active_customers(client, las_api):
    for method, path in (("get", "/vendors/me/refund-options"), ("get", "/vendors/me/refund-requests"), ("post", "/vendors/me/refund-requests")):
        assert getattr(client, method)(path).status_code == 401
        assert getattr(client, method)(path, headers=customer(90)).status_code == 403
    assert las_api.calls == []


# --- submit -----------------------------------------------------------------------------------------------------------

def test_submit_sends_the_checked_lines_for_the_signed_in_customer_never_the_bodys_portal_id(client, las_api):
    r = client.post("/vendors/me/refund-requests", json={**BODY, "portalId": 86, "stray": "x"}, headers=customer(84))
    assert r.status_code == 201 and r.get_json() == {"request": REQ}
    [call] = sends(las_api)
    assert call["url"] == "http://las.test/api/customer-portal/refund-requests"
    assert call["json"] == {"lines": [{"receiptId": "r1", "amount": 600.0}], "note": "Please refund", "portalId": 84}
    assert call["headers"] == {"X-Portal-Key": JOURNEY_KEY}
    assert audits(client) == [("RR-1", "submitted_to_las", "customer")]


def test_submit_without_a_note_sends_none_and_strips_control_characters(client, las_api):
    assert client.post("/vendors/me/refund-requests", json={"lines": BODY["lines"]}, headers=customer(84)).status_code == 201
    assert "note" not in sends(las_api)[0]["json"]
    r = client.post("/vendors/me/refund-requests", json={**BODY, "note": "  a\x00b\x07c\x1b  d  "}, headers=customer(84))
    assert r.status_code == 201 and sends(las_api)[1]["json"]["note"] == "abc d"


@pytest.mark.parametrize("body", [
    None, [], "x", {}, {"lines": []}, {"lines": "r1"}, {"lines": ["r1"]},
    {"lines": [{"amount": 5}]},
    {"lines": [{"receiptId": "", "amount": 5}]},
    {"lines": [{"receiptId": "  ", "amount": 5}]},
    {"lines": [{"receiptId": 7, "amount": 5}]},
    {"lines": [{"receiptId": "x" * 61, "amount": 5}]},
    {"lines": [{"receiptId": "r1"}]},
    {"lines": [{"receiptId": "r1", "amount": 0}]},
    {"lines": [{"receiptId": "r1", "amount": -5}]},
    {"lines": [{"receiptId": "r1", "amount": "abc"}]},
    {"lines": [{"receiptId": "r1", "amount": True}]},
    {"lines": [{"receiptId": "r1", "amount": None}]},
    {"lines": [{"receiptId": "r1", "amount": "NaN"}]},
    {"lines": [{"receiptId": "r1", "amount": "Infinity"}]},
    {"lines": [{"receiptId": "r1", "amount": 10.123}]},
    {"lines": [{"receiptId": "r1", "amount": 5}, {"receiptId": "r1", "amount": 6}]},
    {"lines": [{"receiptId": f"r{i}", "amount": 1} for i in range(51)]},
    {"lines": [{"receiptId": "r1", "amount": 5}], "note": "x" * 501},
    {"lines": [{"receiptId": "r1", "amount": 5}], "note": 12},
])
def test_submit_refuses_a_malformed_request_with_a_plain_message_and_never_calls_las(client, las_api, body):
    r = client.post("/vendors/me/refund-requests", json=body, headers=customer(84))
    assert r.status_code == 400 and isinstance(r.get_json()["error"], str) and r.get_json()["error"].endswith(".")
    assert las_api.calls == [] and audits(client) == []


def test_submit_accepts_fifty_lines_and_two_decimals(client, las_api):
    lines = [{"receiptId": f"r{i}", "amount": "10.50"} for i in range(50)]
    assert client.post("/vendors/me/refund-requests", json={"lines": lines}, headers=customer(84)).status_code == 201
    assert len(sends(las_api)[0]["json"]["lines"]) == 50


@pytest.mark.parametrize("status", [400, 409])
def test_las_refusal_words_reach_the_customer_with_their_status(client, las_api, status):
    las_api.post = FakeResponse(status, {"error": "Receipt R-901 can be refunded up to ₹500.00."})
    r = client.post("/vendors/me/refund-requests", json=BODY, headers=customer(84))
    assert r.status_code == status and r.get_json() == {"error": "Receipt R-901 can be refunded up to ₹500.00."}
    assert audits(client) == []


def test_las_refusal_without_words_gets_a_plain_fallback(client, las_api):
    las_api.post = FakeResponse(409, None, text="")
    r = client.post("/vendors/me/refund-requests", json=BODY, headers=customer(84))
    assert r.status_code == 409 and r.get_json()["error"] == customer_refund_requests.REFUSED[409]


@pytest.mark.parametrize("reply", [
    requests.ConnectionError("connection refused"),
    FakeResponse(500, {"error": "boom: internal detail"}),
    FakeResponse(401, {"error": "Invalid or missing X-Portal-Key."}),
    FakeResponse(502, None, text="<html>bad gateway</html>"),
])
def test_submit_when_las_is_unreachable_or_fails_is_503_without_internals(client, las_api, reply):
    las_api.post = reply
    r = client.post("/vendors/me/refund-requests", json=BODY, headers=customer(84))
    assert r.status_code == 503 and r.get_json() == {"error": customer_refund_requests.SEND_FAILED}
    assert audits(client) == []


def test_the_existing_refunds_route_is_untouched(client, las_api):
    assert client.get("/vendors/me/refunds").status_code == 401
