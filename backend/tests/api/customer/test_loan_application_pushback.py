"""Pushback to Customer on a loan application (loan_applications.py): LAS's maker or checker returned it, LAS lists it with `pushback`
{status, round, remarks, items}, and the customer corrects and resubmits it as the same application (PUT). LAS stubbed, in the shape of
its contract (integrations/portal-loan-pushback.mjs). Only the fields LAS's items name can be changed; each must be corrected or confirmed;
the rest of the application goes back exactly as LAS holds it; LAS's words reach the customer."""
import json
import sqlite3
from types import SimpleNamespace

import pytest

import app as portal
from conftest import APP_MODULES
from portal.core import auth, sqlite_db
from portal.api.customer import loan_applications
from portal.integrations import las_client
from portal.services import agreement_hold

JOURNEY_KEY = "test-journey-key"
SCHEMA = """
CREATE TABLE vendor (vendor_id INTEGER PRIMARY KEY, email TEXT, name TEXT, vendor_legal_name TEXT, status TEXT, submission_round INTEGER);
CREATE TABLE audit_log (id INTEGER PRIMARY KEY AUTOINCREMENT, entity_type TEXT, entity_id TEXT, action TEXT, actor TEXT, before_value TEXT,
  after_value TEXT, created_at DATETIME DEFAULT CURRENT_TIMESTAMP);
INSERT INTO vendor (vendor_id, email, vendor_legal_name, status, submission_round) VALUES (84, 'a@x.test', 'Osprey Ltd', 'active', 1);
"""
KEY = "9990-10000278"
PUSHBACK = {"status": "Returned to Customer", "round": 1, "returnedAt": "2026-11-25T05:00:00Z", "remarks": "Please correct the amount.",
            "items": [{"field_key": "requestedAmount", "label": "Loan amount", "remark": "Does not match the securities"}]}
APP = {"id": KEY, "status": "01", "statusText": "Returned to Customer", "requestedAmount": 500000, "currency": "INR", "tenureMonths": 12,
       "startDate": "2027-01-10", "purpose": "Working capital", "collateral": [{"security_name": "ABC Ltd", "isin": "INE002A01018", "quantity": "10"}],
       "remarks": "Original remark", "pushback": PUSHBACK}


class FakeResponse:
    def __init__(self, status, body=None):
        self.status_code = status
        self._body = body
        self.headers = {"Content-Type": "application/json"}
        self.text = json.dumps(body)

    def json(self):
        return self._body


@pytest.fixture
def client(tmp_path, monkeypatch):
    path = tmp_path / "lp.db"
    db = sqlite3.connect(path)
    db.executescript(SCHEMA)
    db.close()
    for module in (auth, loan_applications, *APP_MODULES):
        monkeypatch.setattr(module, "get_connection", lambda: sqlite_db.Connection(path))
    monkeypatch.setattr(agreement_hold, "has_signed", lambda vendor_id: True)
    monkeypatch.setattr(agreement_hold, "state_for", lambda vendor_id, status, today=None: ({"on_hold": False, "reason": None}, None))
    c = portal.app.test_client()
    c.path = path
    return c


@pytest.fixture
def las(monkeypatch):
    monkeypatch.setenv("LAS_API_URL", "http://las.test/")
    monkeypatch.setenv("PORTAL_JOURNEY_KEY", JOURNEY_KEY)
    fake = SimpleNamespace(calls=[], listing=[APP], put=FakeResponse(200, {"application": {**APP, "pushback": {**PUSHBACK, "status": "Resubmitted by Customer"},
                                                                                          "statusText": "Resubmitted by Customer"}}))

    def get(url, **kwargs):
        fake.calls.append({"method": "get", "url": url, **kwargs})
        return FakeResponse(200, {"applications": fake.listing})

    def put(url, **kwargs):
        fake.calls.append({"method": "put", "url": url, **kwargs})
        return fake.put

    las_client.reset()
    monkeypatch.setattr(las_client.requests, "get", get)
    monkeypatch.setattr(las_client.requests, "put", put)
    return fake


def headers():
    return {"Authorization": f"Bearer {auth.issue_token(84, 'a@x.test')}"}


def resubmit(client, body, key=KEY):
    return client.put(f"/vendors/me/loan-applications/{key}", headers=headers(), json=body)


def puts(las):
    return [c for c in las.calls if c["method"] == "put"]


def test_the_list_keeps_las_status_words_and_the_pushback(client, las):
    body = client.get("/vendors/me/loan-applications", headers=headers()).get_json()
    app = body["applications"][0]
    assert app["statusText"] == "Returned to Customer" and app["pushback"] == PUSHBACK


def test_a_correction_sends_only_what_las_asked_about_and_leaves_the_rest_as_it_was(client, las):
    r = resubmit(client, {"changes": {"requestedAmount": "6,00,000"}})
    assert r.status_code == 200, r.get_json()
    sent = puts(las)[0]
    assert sent["url"].endswith(f"/api/customer-portal/loan-applications/{KEY}")
    assert sent["json"] == {"portalId": 84, "currency": "INR", "requestedAmount": 600000.0, "tenureMonths": 12, "startDate": "2027-01-10",
                            "purpose": "Working capital", "collateral": APP["collateral"], "remarks": "Original remark"}
    rows = sqlite3.connect(client.path).execute("SELECT entity_id, action, actor FROM audit_log WHERE entity_type = 'loan_application'").fetchall()
    assert rows == [(KEY, "resubmitted_to_las", "customer")]


def test_a_field_las_did_not_ask_about_is_refused_and_nothing_is_sent(client, las):
    r = resubmit(client, {"changes": {"requestedAmount": 600000, "purpose": "Something else"}})
    assert r.status_code == 400 and "Purpose" in r.get_json()["error"]
    assert puts(las) == []


def test_every_asked_field_must_be_corrected_or_confirmed(client, las):
    assert resubmit(client, {"changes": {}}).status_code == 400
    assert resubmit(client, {"changes": {"requestedAmount": 500000}}).status_code == 400  # the same value is not a correction
    assert puts(las) == []
    assert resubmit(client, {"changes": {}, "confirmed": ["requestedAmount"]}).status_code == 200  # right as it is
    assert puts(las)[0]["json"]["requestedAmount"] == 500000


def test_an_invalid_value_is_refused_in_plain_words(client, las):
    r = resubmit(client, {"changes": {"requestedAmount": "-5"}})
    assert r.status_code == 400 and "amount" in r.get_json()["error"].lower()
    assert puts(las) == []


def test_an_application_not_returned_to_the_customer_cannot_be_resubmitted(client, las):
    las.listing = [{**APP, "pushback": {**PUSHBACK, "status": "Resubmitted by Customer"}}]
    assert resubmit(client, {"changes": {"requestedAmount": 600000}}).status_code == 409
    las.listing = [{k: v for k, v in APP.items() if k != "pushback"}]
    assert resubmit(client, {"changes": {"requestedAmount": 600000}}).status_code == 409
    assert puts(las) == []


def test_another_customers_application_or_a_bad_key_is_not_found(client, las):
    las.listing = []
    assert resubmit(client, {"changes": {"requestedAmount": 600000}}).status_code == 404
    assert resubmit(client, {"changes": {}}, key="not a key").status_code == 404
    assert puts(las) == []


def test_las_words_reach_the_customer_and_las_down_is_a_503(client, las):
    las.put = FakeResponse(409, {"error": "This application is not waiting for your correction."})
    r = resubmit(client, {"changes": {"requestedAmount": 600000}})
    assert (r.status_code, r.get_json()["error"]) == (409, "This application is not waiting for your correction.")
    las.put = FakeResponse(500, {"error": "boom"})
    assert resubmit(client, {"changes": {"requestedAmount": 600000}}).status_code == 503
