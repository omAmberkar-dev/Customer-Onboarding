"""Loan Closure requests (customer_loan_closure.py) on a real throwaway SQLite database, with LAS stubbed (test data in the shape of
LAS's contract, never live): the options and requests are read from LAS for the signed-in customer; a request is shape-checked and sent to
LAS (POST) with the signed-in customer's portalId, never the body's; LAS's 400 / 409 words reach the customer; LAS down -> 503 on a send,
unavailable on a read. The portal keeps no closure request table; an approved request lists the closure PDFs kept in the customer's own
Notification Center (and never another customer's)."""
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
from portal.api.customer import customer_home, customer_loan_closure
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
CREATE TABLE customer_notification (notification_id INTEGER PRIMARY KEY, vendor_id INTEGER, type TEXT, application_ref TEXT);
CREATE TABLE customer_notification_attachment (notification_id INTEGER, seq INTEGER, file_name TEXT, size_bytes INTEGER);
INSERT INTO vendor (vendor_id, email, vendor_legal_name, status, submission_round)
  VALUES (84, 'a@x.test', 'Osprey Ltd', 'active', 1), (86, 'b@x.test', 'Kestrel Ltd', 'active', 1), (90, 'c@x.test', 'New Ltd', 'submitted', 1);
INSERT INTO vendor_agreement VALUES (1, 'AGR-1', 84, 2, 'signed', '{}', NULL, '2026-11-01 10:00:00', NULL);
INSERT INTO agreement_event VALUES (5, 1, 'signed', 'vendor', NULL, NULL, '2026-11-01 10:00:00');
INSERT INTO customer_notification VALUES (1, 84, 'closure', 'CR-AAAA1111'), (2, 84, 'closure', 'CR-AAAA1111'), (3, 86, 'closure', 'CR-AAAA1111'),
  (4, 84, 'email', 'CR-AAAA1111');
INSERT INTO customer_notification_attachment VALUES (2, 1, 'Loan_Closure_Letter.pdf', 1200), (2, 2, 'No_Dues_Certificate.pdf', 900),
  (3, 1, 'Other_Customers.pdf', 5), (4, 1, 'Not_A_Closure.pdf', 7);
"""
FACILITY = {"facilityId": "1000-5", "sanctionNo": "9", "companyCode": "1000", "amount": 500000.0, "currency": "INR", "startDate": "2026-01-01",
            "endDate": "2028-01-01", "eligible": True, "reason": "", "openRequestId": ""}
OPTIONS = {"facilities": [FACILITY]}
REQ = {"id": "CR-AAAA1111", "status": "Pending with Maker", "stage": "With Your Relationship Manager", "source": "customer", "facilityId": "1000-5",
       "sanctionNo": "9", "amount": 500000.0, "currency": "INR", "requestedAt": "2026-11-23T10:00:00", "note": "", "remark": "", "closedOn": "",
       "approvedOn": "", "history": [{"at": "2026-11-23T10:00:00", "action": "Request submitted"}]}
BODY = {"facilityId": "1000-5", "note": "Please close this loan"}


@pytest.fixture
def client(tmp_path, monkeypatch):
    path = tmp_path / "lc.db"
    db = sqlite3.connect(path)
    db.executescript(SCHEMA)
    db.close()

    def connect():
        return sqlite_db.Connection(path)

    for module in (auth, customer_home, customer_loan_closure, *APP_MODULES):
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
            reply = fake.post if method == "post" else (fake.options if url.endswith("/closure-options") else fake.list)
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
        return conn.execute("SELECT entity_id, action, actor FROM audit_log WHERE entity_type = 'loan_closure_request'").fetchall()
    finally:
        conn.close()


# --- reads ------------------------------------------------------------------------------------------------------------

def test_options_are_read_from_las_for_the_signed_in_customer_only(client, las_api):
    r = client.get("/vendors/me/loan-closure/options?portalId=86", headers=customer(84))
    assert r.status_code == 200 and r.get_json() == {"facilities": [FACILITY], "unavailable": False}
    [call] = las_api.calls
    assert call["url"] == "http://las.test/api/customer-portal/closure-options" and call["params"] == {"portalId": 84}
    assert call["headers"] == {"X-Portal-Key": JOURNEY_KEY}


def test_requests_are_read_from_las_for_the_signed_in_customer_only(client, las_api):
    r = client.get("/vendors/me/loan-closure/requests?portalId=84", headers=customer(86))
    assert r.status_code == 200 and r.get_json() == {"requests": [{**REQ, "documents": []}], "unavailable": False}
    [call] = las_api.calls
    assert call["url"] == "http://las.test/api/customer-portal/closure-requests" and call["params"] == {"portalId": 86}


def test_an_approved_request_lists_only_this_customers_closure_pdfs(client, las_api):
    las_api.list = FakeResponse(200, {"requests": [{**REQ, "status": "Approved"}, {**REQ, "id": "CR-NONE0000", "status": "Approved"}]})
    mine, none = client.get("/vendors/me/loan-closure/requests", headers=customer(84)).get_json()["requests"]
    assert mine["documents"] == [
        {"index": 1, "fileName": "Loan_Closure_Letter.pdf", "size": 1200, "notificationId": "comm-2"},
        {"index": 2, "fileName": "No_Dues_Certificate.pdf", "size": 900, "notificationId": "comm-2"},
    ]
    assert none["documents"] == []
    # Customer 86 has a notification under the same reference: only its own file shows, never customer 84's.
    other = client.get("/vendors/me/loan-closure/requests", headers=customer(86)).get_json()["requests"]
    assert [d["fileName"] for d in other[0]["documents"]] == ["Other_Customers.pdf"]


def test_a_request_not_yet_approved_shows_no_documents_and_reads_no_database(client, las_api, monkeypatch):
    monkeypatch.setattr(customer_loan_closure, "_documents_by_request", lambda vendor_id: pytest.fail("not needed before approval"))
    r = client.get("/vendors/me/loan-closure/requests", headers=customer(84))
    assert r.get_json()["requests"][0]["documents"] == []


@pytest.mark.parametrize("reply", [
    requests.ConnectionError("connection refused"),
    FakeResponse(503, {"error": "SAP is not reachable."}),
    FakeResponse(200, None, text="<html>not json</html>"),
    FakeResponse(200, {"items": []}),
    FakeResponse(401, {"error": "Invalid or missing X-Portal-Key."}),
])
def test_reads_when_las_is_unreachable_or_answers_badly_say_unavailable(client, las_api, reply):
    las_api.options = las_api.list = reply
    r = client.get("/vendors/me/loan-closure/requests", headers=customer(84))
    assert (r.status_code, r.get_json()) == (200, {"requests": [], "unavailable": True})
    r = client.get("/vendors/me/loan-closure/options", headers=customer(84))
    assert (r.status_code, r.get_json()) == (200, {"facilities": [], "unavailable": True})


def test_auth_is_required_and_only_active_customers(client, las_api):
    for method, path in (("get", "/vendors/me/loan-closure/options"), ("get", "/vendors/me/loan-closure/requests"), ("post", "/vendors/me/loan-closure/requests")):
        assert getattr(client, method)(path).status_code == 401
        assert getattr(client, method)(path, headers=customer(90)).status_code == 403
    assert las_api.calls == []


# --- submit -----------------------------------------------------------------------------------------------------------

def test_submit_sends_the_checked_facility_for_the_signed_in_customer_never_the_bodys_portal_id(client, las_api):
    r = client.post("/vendors/me/loan-closure/requests", json={**BODY, "portalId": 86, "stray": "x"}, headers=customer(84))
    assert r.status_code == 201 and r.get_json() == {"request": {**REQ, "documents": []}}
    [call] = sends(las_api)
    assert call["url"] == "http://las.test/api/customer-portal/closure-requests"
    assert call["json"] == {"facilityId": "1000-5", "note": "Please close this loan", "portalId": 84}
    assert call["headers"] == {"X-Portal-Key": JOURNEY_KEY}
    assert audits(client) == [("CR-AAAA1111", "submitted_to_las", "customer")]


def test_submit_without_a_note_sends_none_and_strips_control_characters(client, las_api):
    assert client.post("/vendors/me/loan-closure/requests", json={"facilityId": "1000-5"}, headers=customer(84)).status_code == 201
    assert "note" not in sends(las_api)[0]["json"]
    r = client.post("/vendors/me/loan-closure/requests", json={**BODY, "note": "  a\x00b\x07c\x1b  d\n e  "}, headers=customer(84))
    assert r.status_code == 201 and sends(las_api)[1]["json"]["note"] == "abc d e"


@pytest.mark.parametrize("body", [
    None, [], "x", {}, {"facilityId": ""}, {"facilityId": "  "}, {"facilityId": 5}, {"facilityId": None}, {"facilityId": "1000/5"},
    {"facilityId": "x" * 41}, {"facilityId": "1000-5", "note": "x" * 201}, {"facilityId": "1000-5", "note": 12},
])
def test_submit_refuses_a_malformed_request_with_a_plain_message_and_never_calls_las(client, las_api, body):
    r = client.post("/vendors/me/loan-closure/requests", json=body, headers=customer(84))
    assert r.status_code == 400 and isinstance(r.get_json()["error"], str) and r.get_json()["error"].endswith(".")
    assert las_api.calls == [] and audits(client) == []


@pytest.mark.parametrize("status", [400, 409])
def test_las_refusal_words_reach_the_customer_with_their_status(client, las_api, status):
    said = "Dues are still payable on this loan. Please clear them before asking for it to be closed."
    las_api.post = FakeResponse(status, {"error": said})
    r = client.post("/vendors/me/loan-closure/requests", json=BODY, headers=customer(84))
    assert r.status_code == status and r.get_json() == {"error": said}
    assert audits(client) == []


def test_las_refusal_without_words_gets_a_plain_fallback(client, las_api):
    las_api.post = FakeResponse(409, None, text="")
    r = client.post("/vendors/me/loan-closure/requests", json=BODY, headers=customer(84))
    assert r.status_code == 409 and r.get_json()["error"] == customer_loan_closure.REFUSED[409]


@pytest.mark.parametrize("reply", [
    requests.ConnectionError("connection refused"),
    FakeResponse(500, {"error": "boom: internal detail"}),
    FakeResponse(401, {"error": "Invalid or missing X-Portal-Key."}),
    FakeResponse(503, {"error": "Your loan closure details cannot be loaded right now."}),
    FakeResponse(502, None, text="<html>bad gateway</html>"),
])
def test_submit_when_las_is_unreachable_or_fails_is_503_without_internals(client, las_api, reply):
    las_api.post = reply
    r = client.post("/vendors/me/loan-closure/requests", json=BODY, headers=customer(84))
    assert r.status_code == 503 and r.get_json() == {"error": customer_loan_closure.SEND_FAILED}
    assert audits(client) == []


def test_there_is_no_route_to_change_or_cancel_a_request_from_the_portal(client, las_api):
    for method in ("put", "patch", "delete"):
        assert getattr(client, method)("/vendors/me/loan-closure/requests/CR-AAAA1111", headers=customer(84)).status_code in (404, 405)
