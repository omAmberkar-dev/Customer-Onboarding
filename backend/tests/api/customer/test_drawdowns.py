"""Loans & Drawdown (drawdowns.py) on a real throwaway SQLite database, with LAS stubbed (test data in the shape of LAS's
contract, never live): the customer's drawdown options and drawdowns are read from LAS; a request is shape-checked
against LAS's own fields and sent to LAS (POST), a returned one corrected and resubmitted as the same request (PUT).
portalId is always the signed-in customer's; LAS's 400 / 404 / 409 / 422 words reach the customer; LAS down -> 503 on a
send, lasUnavailable on a read. The portal keeps no drawdown table."""
import json
import pathlib
import sqlite3
from types import SimpleNamespace

import pytest
import requests

from portal.services import agreement_hold
import app as portal
from portal.integrations import shared_services  # noqa: E402
from conftest import APP_MODULES, patch_app  # noqa: E402,F401
from portal.core import auth
from portal.api.customer import customer_journey
from portal.integrations import las_central, las_client
from portal.api.customer import drawdowns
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
FIELDS = [
    {"key": "drawdownProduct", "label": "Product Type", "type": "select", "required": True},
    {"key": "startDate", "label": "Drawdown start date", "type": "date", "required": True},
    {"key": "endDate", "label": "Drawdown end date", "type": "date", "required": True},
    {"key": "amount", "label": "Drawdown amount (₹)", "type": "amount", "required": True},
    {"key": "interestCategory", "label": "Interest category", "type": "select", "required": True},
    {"key": "rate", "label": "Interest rate (%)", "type": "percent", "required": True},
    {"key": "frequency", "label": "Frequency", "type": "select", "required": True},
    {"key": "repaymentType", "label": "Principal repayment type", "type": "select", "required": True},
    {"key": "repaymentFreq", "label": "Principal repayment frequency", "type": "select", "required": False},
]
SANCTION = {"id": "PRP-1", "sanctionNo": "100411", "productType": None, "currency": "INR", "sanctionedAmount": 5000000,
            "drawnAmount": 1000000, "availableAmount": 4000000, "startDate": "2026-10-01", "endDate": "2027-09-30",
            "drawable": True, "blockReason": ""}
OPTIONS = {"sanctions": [SANCTION], "choices": {"interestCategories": [{"key": "1", "label": "Fixed"}]},
           "defaults": {"interestCategory": "1", "frequency": "01"}, "fields": FIELDS}
REQUEST = {"sanctionId": "PRP-1", "drawdownProduct": "CREDIT_LINE_REGULAR", "startDate": "2026-11-20", "endDate": "2027-05-20",
           "amount": "2,50,000", "interestCategory": "1", "rate": "9.5", "frequency": "01", "repaymentType": "02"}
DD = {"id": "REQ-7", "sanctionId": "PRP-1", "sanctionNo": "100411", "amount": 250000, "currency": "INR", "startDate": "2026-11-20",
      "endDate": "2027-05-20", "terms": {}, "status": "01", "statusText": "Pending", "stage": "maker", "returnRemark": "",
      "decisionRemark": "", "transactionNo": "", "submittedAt": "2026-11-16T05:00:00Z", "round": 1, "source": "portal"}


@pytest.fixture
def client(tmp_path, monkeypatch):
    path = tmp_path / "dd.db"
    db = sqlite3.connect(path)
    db.executescript(SCHEMA)
    db.close()

    def connect():
        return sqlite_db.Connection(path)

    for module in (auth, drawdowns, *APP_MODULES):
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
    """requests.get / post / put stand in for LAS. `get` answers by path (options or the list); each call is recorded."""
    monkeypatch.setenv("LAS_API_URL", "http://las.test/")
    monkeypatch.setenv("PORTAL_JOURNEY_KEY", JOURNEY_KEY)
    fake = SimpleNamespace(calls=[], options=FakeResponse(200, OPTIONS), list=FakeResponse(200, {"drawdowns": [DD]}),
                           post=FakeResponse(201, {"drawdown": DD}), put=FakeResponse(200, {"drawdown": {**DD, "round": 2}}))

    def answer(method):
        def call(url, **kwargs):
            fake.calls.append({"method": method, "url": url, **kwargs})
            reply = getattr(fake, method) if method != "get" else (fake.options if url.endswith("/options") else fake.list)
            if isinstance(reply, Exception):
                raise reply
            return reply
        return call

    las_client.reset()
    for method in ("get", "post", "put"):
        monkeypatch.setattr(las_client.requests, method, answer(method))
    return fake


@pytest.fixture(autouse=True)
def signed_customer(monkeypatch):
    """Every drawdown write first checks the agreement with LAS Central (agreement_hold.signed_guard / write_guard). These
    tests are about drawdowns, so the customer is signed and in force and Central is never called. The guard itself is
    tested by test_submit_needs_a_signed_agreement_and_central_answering."""
    monkeypatch.setattr(agreement_hold, "has_signed", lambda vendor_id: True)
    monkeypatch.setattr(agreement_hold, "state_for", lambda vendor_id, status, today=None: ({"on_hold": False, "reason": None}, None))


def customer(vendor_id):
    return {"Authorization": f"Bearer {auth.issue_token(vendor_id, 'x@x.test')}"}


def audits(client):
    conn = sqlite3.connect(client.path)
    conn.row_factory = sqlite3.Row
    try:
        return [dict(r) for r in conn.execute("SELECT entity_id, action, actor, after_value FROM audit_log WHERE entity_type = 'drawdown_request'")]
    finally:
        conn.close()


def sends(fake):
    return [c for c in fake.calls if c["method"] in ("post", "put")]


# --- reads ------------------------------------------------------------------------------------------------------------

def test_options_are_read_from_las_for_the_signed_in_customer(client, las_api):
    r = client.get("/vendors/me/drawdowns/options?portalId=86", headers=customer(84))
    assert r.status_code == 200
    assert r.get_json() == {**OPTIONS, "lasUnavailable": False}
    [call] = las_api.calls
    assert call["url"] == "http://las.test/api/customer-portal/drawdowns/options" and call["params"] == {"portalId": 84}
    assert call["headers"] == {"X-Portal-Key": JOURNEY_KEY}


def test_list_is_read_from_las_with_las_statuses(client, las_api):
    las_api.list = FakeResponse(200, {"drawdowns": [
        DD, {**DD, "id": "REQ-8", "status": 4, "statusText": "", "stage": "returned", "returnRemark": "Fix the rate"},
        {**DD, "id": "REQ-9", "status": "02", "transactionNo": "23000068", "source": "las"},
        {**DD, "id": "REQ-10", "status": "03", "decisionRemark": "Limit exceeded"}, "junk",
    ]})
    r = client.get("/vendors/me/drawdowns", headers=customer(86))
    body = r.get_json()
    assert r.status_code == 200 and body["lasUnavailable"] is False
    assert [(d["id"], d["status"], d["statusText"]) for d in body["drawdowns"]] == [
        ("REQ-7", "01", "Pending"), ("REQ-8", "04", "Returned for Correction"), ("REQ-9", "02", "Approved"), ("REQ-10", "03", "Rejected")]
    assert body["drawdowns"][1]["returnRemark"] == "Fix the rate" and body["drawdowns"][2]["source"] == "las"
    [call] = las_api.calls
    assert call["url"] == "http://las.test/api/customer-portal/drawdowns" and call["params"] == {"portalId": 86}


@pytest.mark.parametrize("reply", [
    requests.ConnectionError("connection refused"),
    FakeResponse(503, {"error": "SAP is not reachable."}),
    FakeResponse(200, None, text="<html>not json</html>"),
    FakeResponse(200, {"items": []}),
    FakeResponse(401, {"error": "Invalid or missing X-Portal-Key."}),
])
def test_reads_when_las_is_unreachable_still_render(client, las_api, reply):
    las_api.options = las_api.list = reply
    r = client.get("/vendors/me/drawdowns", headers=customer(84))
    assert (r.status_code, r.get_json()) == (200, {"drawdowns": [], "lasUnavailable": True})
    r = client.get("/vendors/me/drawdowns/options", headers=customer(84))
    assert (r.status_code, r.get_json()) == (200, {**drawdowns.EMPTY_OPTIONS, "lasUnavailable": True})


def test_reads_when_las_is_not_set_up_still_render(client, las_api, monkeypatch):
    monkeypatch.delenv("PORTAL_JOURNEY_KEY")
    assert client.get("/vendors/me/drawdowns", headers=customer(84)).get_json() == {"drawdowns": [], "lasUnavailable": True}
    assert client.get("/vendors/me/drawdowns/options", headers=customer(84)).get_json()["lasUnavailable"] is True
    assert las_api.calls == []


def test_only_signed_in_active_customers(client, las_api):
    assert client.get("/vendors/me/drawdowns").status_code == 401
    assert client.post("/vendors/me/drawdowns", json=REQUEST).status_code == 401
    assert client.get("/vendors/me/drawdowns", headers=customer(90)).status_code == 403
    assert client.put("/vendors/me/drawdowns/REQ-7", json=REQUEST, headers=customer(90)).status_code == 403
    assert las_api.calls == []


# --- submit -----------------------------------------------------------------------------------------------------------

def test_submit_passes_the_request_to_las_for_the_signed_in_customer_only(client, las_api):
    r = client.post("/vendors/me/drawdowns", json={**REQUEST, "portalId": 86, "stray": "x"}, headers=customer(84))
    assert (r.status_code, r.get_json()) == (201, {"drawdown": DD})
    [send] = sends(las_api)
    assert send["url"] == "http://las.test/api/customer-portal/drawdowns" and send["headers"] == {"X-Portal-Key": JOURNEY_KEY}
    # The interest rate is the LAS maker's: the customer's rate is neither checked nor sent.
    assert send["json"] == {
        "portalId": 84, "sanctionId": "PRP-1", "drawdownProduct": "CREDIT_LINE_REGULAR", "startDate": "2026-11-20",
        "endDate": "2027-05-20", "amount": 250000.0, "interestCategory": "1", "frequency": "01", "repaymentType": "02",
    }
    # The fields were LAS's own, read for the signed-in customer.
    assert las_api.calls[0]["params"] == {"portalId": 84}
    [audit] = audits(client)
    assert (audit["entity_id"], audit["action"], audit["actor"]) == ("REQ-7", "submitted_to_las", "customer")
    assert json.loads(audit["after_value"])["portal_id"] == 84


@pytest.mark.parametrize("changes, message", [
    ({"sanctionId": ""}, "Choose the sanction"),
    ({"amount": ""}, "Drawdown amount (₹) is required."),
    ({"amount": "0"}, "more than 0"),
    ({"amount": "abc"}, "must be a number"),
    ({"startDate": "20-11-2026"}, "as a date"),
    ({"endDate": "2026-11-01"}, "end date cannot be before"),
    ({"repaymentType": None}, "Principal repayment type is required."),
])
def test_invalid_requests_are_refused_before_las_is_sent_anything(client, las_api, changes, message):
    r = client.post("/vendors/me/drawdowns", json={**REQUEST, **changes}, headers=customer(84))
    assert r.status_code == 400 and message in r.get_json()["error"]
    assert sends(las_api) == []


def test_the_customers_rate_is_ignored_not_refused(client, las_api):
    # The rate is the LAS maker's (validate: MAKER_ONLY), so even a negative one neither fails the check nor is sent.
    r = client.post("/vendors/me/drawdowns", json={**REQUEST, "rate": "-1"}, headers=customer(84))
    assert r.status_code == 201
    assert "rate" not in sends(las_api)[0]["json"]


def test_submit_needs_a_signed_agreement_and_central_answering(client, las_api, monkeypatch):
    monkeypatch.setattr(agreement_hold, "has_signed", lambda vendor_id: False)
    r = client.post("/vendors/me/drawdowns", json=REQUEST, headers=customer(84))
    assert (r.status_code, r.get_json()["code"]) == (423, "agreement_unsigned")

    def central_down(vendor_id):
        raise las_central.CentralUnavailable("down")
    monkeypatch.setattr(agreement_hold, "has_signed", central_down)
    r = client.post("/vendors/me/drawdowns", json=REQUEST, headers=customer(84))
    assert (r.status_code, r.get_json()["code"]) == (503, "las_unavailable")
    assert las_api.calls == [] and audits(client) == []


@pytest.mark.parametrize("status, said", [
    (400, "Amount exceeds available drawing power, including pending requests."),
    (409, "A Term Loan permits one drawdown, and this sanction already has one."),
    (422, "Only an approved sanction can be drawn."),
])
def test_las_refusals_reach_the_customer_in_las_words(client, las_api, status, said):
    las_api.post = FakeResponse(status, {"error": said})
    r = client.post("/vendors/me/drawdowns", json=REQUEST, headers=customer(84))
    assert (r.status_code, r.get_json()) == (status, {"error": said})
    las_api.post = FakeResponse(status, {})
    r = client.post("/vendors/me/drawdowns", json=REQUEST, headers=customer(84))
    assert (r.status_code, r.get_json()) == (status, {"error": drawdowns.REFUSED[status]})
    assert audits(client) == []


@pytest.mark.parametrize("reply", [
    requests.ConnectionError("connection refused"),
    FakeResponse(503, {"error": "SAP is not reachable."}),
    FakeResponse(500, None, text="<html>boom</html>"),
    FakeResponse(401, {"error": "Invalid or missing X-Portal-Key."}),
])
def test_las_unreachable_on_submit_is_a_503_in_plain_words(client, las_api, reply):
    las_api.post = reply
    r = client.post("/vendors/me/drawdowns", json=REQUEST, headers=customer(84))
    assert (r.status_code, r.get_json()) == (503, {"error": drawdowns.SEND_FAILED})


def test_options_unreadable_on_submit_is_a_503_and_nothing_is_sent(client, las_api):
    las_api.options = requests.Timeout("timed out")
    r = client.post("/vendors/me/drawdowns", json=REQUEST, headers=customer(84))
    assert (r.status_code, r.get_json()) == (503, {"error": drawdowns.SEND_FAILED})
    assert sends(las_api) == []


def test_submit_is_refused_while_the_agreement_is_on_hold(client, las_api, monkeypatch):
    monkeypatch.setattr(agreement_hold, "state_for", lambda vendor_id, status: ({"on_hold": True, "reason": "expired"}, None))
    monkeypatch.setattr(agreement_hold, "hold_response", lambda hold: (shared_services.jsonify({"error": "on hold"}), 423))
    assert client.post("/vendors/me/drawdowns", json=REQUEST, headers=customer(84)).status_code == 423
    assert client.put("/vendors/me/drawdowns/REQ-7", json=REQUEST, headers=customer(84)).status_code == 423
    assert las_api.calls == []


# --- correct & resubmit -----------------------------------------------------------------------------------------------

def test_resubmit_puts_the_same_request_back_to_las(client, las_api):
    r = client.put("/vendors/me/drawdowns/REQ-7", json={**REQUEST, "portalId": 86, "amount": "300000"}, headers=customer(84))
    assert r.status_code == 200 and r.get_json()["drawdown"]["id"] == "REQ-7" and r.get_json()["drawdown"]["round"] == 2
    [send] = sends(las_api)
    assert send["method"] == "put" and send["url"] == "http://las.test/api/customer-portal/drawdowns/REQ-7"
    assert send["json"]["portalId"] == 84 and send["json"]["amount"] == 300000.0
    assert "sanctionId" not in send["json"]  # the request keeps its sanction
    [audit] = audits(client)
    assert (audit["entity_id"], audit["action"]) == ("REQ-7", "resubmitted_to_las")


def test_resubmit_refusals_pass_through(client, las_api):
    las_api.put = FakeResponse(409, {"error": "This drawdown is Pending, not returned for correction."})
    r = client.put("/vendors/me/drawdowns/REQ-7", json=REQUEST, headers=customer(84))
    assert (r.status_code, r.get_json()) == (409, {"error": "This drawdown is Pending, not returned for correction."})
    las_api.put = FakeResponse(409, {})
    assert client.put("/vendors/me/drawdowns/REQ-7", json=REQUEST, headers=customer(84)).get_json() == {"error": drawdowns.REFUSED_PUT[409]}
    las_api.put = FakeResponse(404, {"error": "Not found."})
    assert client.put("/vendors/me/drawdowns/REQ-7", json=REQUEST, headers=customer(84)).status_code == 404
    las_api.put = requests.ConnectionError("down")
    assert client.put("/vendors/me/drawdowns/REQ-7", json=REQUEST, headers=customer(84)).status_code == 503


def test_resubmit_checks_shape_and_the_id(client, las_api):
    r = client.put("/vendors/me/drawdowns/REQ-7", json={**REQUEST, "amount": "-5"}, headers=customer(84))
    assert r.status_code == 400 and "more than 0" in r.get_json()["error"]
    assert client.put("/vendors/me/drawdowns/bad%20id", json=REQUEST, headers=customer(84)).status_code == 404
    assert sends(las_api) == []


def test_the_portal_keeps_no_drawdown_table():
    source = pathlib.Path(drawdowns.__file__).read_text(encoding="utf-8")
    for sql in ("INSERT INTO", "CREATE TABLE", "UPDATE drawdown", "FROM drawdown"):
        assert sql not in source
