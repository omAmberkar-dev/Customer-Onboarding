"""Whether LAS holds the Demat and Bank details a customer needs before they apply (customer_readiness.py), with LAS stubbed (test data
in the shape of LAS's contract, never live):

* GET /vendors/me/readiness is LAS's readiness for the signed-in customer (ready, missing, a pending request); LAS unreachable, without
  the route or answering nonsense -> 200 unavailable with both kinds ready (nothing is blocked on a guess);
* the sanction (las-sanctions, loan-applications) and drawdown submits are refused 409 (the shape of LAS's CUSTOMER_DETAILS_MISSING
  answer, with the kind) while LAS says missing, and go on when it says ready or says nothing is missing for this customer;
* POST /vendors/me/details-requests shape-checks with the onboarding form's rules, sends LAS the signed-in customer's portalId, passes
  LAS's 400 / 409 words through, answers 503 when LAS is unreachable, and never returns or logs the values (a bank account number).
"""
import json
import logging
import sqlite3
from types import SimpleNamespace

import pytest
import requests

import app as portal
from conftest import APP_MODULES  # noqa: F401
from portal.api.customer import customer_readiness as readiness_api, drawdowns, loan_applications
from portal.core import auth, sqlite_db
from portal.integrations import las_client, verification
from portal.services import agreement_hold, customer_readiness, demat
from test_drawdowns import DD, OPTIONS, REQUEST, SCHEMA
from test_portal_las_sync import APPLICATION, LAS_APP

JOURNEY_KEY = "test-journey-key"
DEMAT_MISSING = [{"key": "dp_id", "label": "DP ID"}, {"key": "bo_id", "label": "BO ID"}]
BANK_MISSING = [{"key": "bank_account_no", "label": "Account No"}, {"key": "ifsc_code", "label": "IFSC"}]
REQ = {"id": "DU-1", "status": "Requested", "requestedAt": "2026-11-21T10:00:00", "remark": ""}
READY = {"found": True, "demat": {"missing": [], "request": None}, "bank": {"missing": [], "request": None}}
DEMAT_BODY = {"kind": "demat", "values": {"dp_id": "in300214", "bo_id": "1234567890123456"}}
BANK_BODY = {"kind": "bank", "values": {"bank_account_no": "123456789012", "ifsc_code": "hdfc0001234", "bank_name": "HDFC Bank"}}
ACCOUNT = "123456789012"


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
def client(tmp_path, monkeypatch):
    path = tmp_path / "ready.db"
    db = sqlite3.connect(path)
    db.executescript(SCHEMA)
    db.execute("ALTER TABLE vendor ADD COLUMN pan TEXT")
    db.execute("UPDATE vendor SET pan = 'AAKCT1234Q' WHERE vendor_id = 84")
    db.commit()
    db.close()

    def connect():
        return sqlite_db.Connection(path)

    for module in (auth, readiness_api, drawdowns, loan_applications, *APP_MODULES):
        monkeypatch.setattr(module, "get_connection", connect)
    c = portal.app.test_client()
    c.path = path
    return c


@pytest.fixture
def las_api(monkeypatch):
    """requests.get / post / put stand in for LAS; `readiness` answers its readiness route, every call is recorded."""
    monkeypatch.setenv("LAS_API_URL", "http://las.test/")
    monkeypatch.setenv("LAS_API_URL_FALLBACK", "")
    monkeypatch.setenv("PORTAL_JOURNEY_KEY", JOURNEY_KEY)
    fake = SimpleNamespace(calls=[], readiness=FakeResponse(200, READY), options=FakeResponse(200, OPTIONS),
                           post=FakeResponse(201, {"request": REQ}), put=FakeResponse(200, {"drawdown": DD}))

    def answer(method):
        def call(url, **kwargs):
            fake.calls.append({"method": method, "url": url, **kwargs})
            if method == "get":
                reply = fake.readiness if url.endswith("/readiness") else fake.options
            elif url.endswith("/details-update-requests"):
                reply = fake.post
            elif method == "post" and url.endswith("/drawdowns"):
                reply = FakeResponse(201, {"drawdown": DD})
            elif method == "post" and url.endswith("/sanctions"):
                reply = FakeResponse(201, {"id": "S-1"})
            elif method == "post" and url.endswith("/loan-applications"):
                reply = FakeResponse(201, {"application": LAS_APP})
            else:
                reply = fake.put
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
    monkeypatch.setattr(agreement_hold, "has_signed", lambda vendor_id: True)
    monkeypatch.setattr(agreement_hold, "state_for", lambda vendor_id, status, today=None: ({"on_hold": False, "reason": None}, None))


def customer(vendor_id):
    return {"Authorization": f"Bearer {auth.issue_token(vendor_id, 'x@x.test')}"}


def lacks(demat=None, bank=None, found=True):
    return FakeResponse(200, {"found": found, "demat": {"missing": demat or [], "request": None}, "bank": {"missing": bank or [], "request": None}})


def posts(fake, suffix):
    return [c for c in fake.calls if c["method"] == "post" and c["url"].endswith(suffix)]


def audits(client):
    conn = sqlite3.connect(client.path)
    try:
        return conn.execute("SELECT entity_id, action, actor, after_value FROM audit_log WHERE entity_type = 'details_update_request'").fetchall()
    finally:
        conn.close()


# --- the readiness LAS holds ------------------------------------------------------------------------------------------------

def test_readiness_is_las_s_for_the_signed_in_customer_only(client, las_api):
    las_api.readiness = FakeResponse(200, {"found": True, "demat": {"missing": DEMAT_MISSING, "request": None},
                                           "bank": {"missing": [], "request": {**REQ, "status": "Applied"}}})
    r = client.get("/vendors/me/readiness?portalId=86", headers=customer(84))
    assert r.status_code == 200
    assert r.get_json() == {"demat": {"ready": False, "missing": DEMAT_MISSING, "request": None},
                            "bank": {"ready": True, "missing": [], "request": {**REQ, "status": "Applied"}}, "unavailable": False}
    [call] = las_api.calls
    assert call["url"] == "http://las.test/api/customer-portal/readiness" and call["params"] == {"portalId": 84}
    assert call["headers"] == {"X-Portal-Key": JOURNEY_KEY}


def test_a_pending_and_a_declined_request_are_passed_on(client, las_api):
    declined = {**REQ, "id": "DU-0", "status": "Declined", "remark": "The DP ID does not match your depository."}
    las_api.readiness = FakeResponse(200, {"found": True, "demat": {"missing": DEMAT_MISSING, "request": declined},
                                           "bank": {"missing": BANK_MISSING, "request": REQ}})
    body = client.get("/vendors/me/readiness", headers=customer(84)).get_json()
    assert body["demat"]["request"] == declined and body["bank"]["request"] == REQ
    assert body["demat"]["ready"] is False and body["bank"]["ready"] is False


def test_a_customer_las_does_not_hold_back_is_ready(client, las_api):
    las_api.readiness = FakeResponse(200, {"found": False})
    body = client.get("/vendors/me/readiness", headers=customer(84)).get_json()
    assert body == {"demat": {"ready": True, "missing": [], "request": None}, "bank": {"ready": True, "missing": [], "request": None},
                    "unavailable": False}


@pytest.mark.parametrize("reply", [
    requests.ConnectionError("connection refused"),
    FakeResponse(404, {"error": "Not found"}),
    FakeResponse(503, {"error": "SAP is not reachable."}),
    FakeResponse(200, None, text="<html>not json</html>"),
    FakeResponse(200, {"items": []}),
    FakeResponse(200, {"found": True, "demat": {"missing": "x"}, "bank": {}}),
])
def test_when_las_cannot_say_nothing_is_blocked(client, las_api, reply):
    las_api.readiness = reply
    r = client.get("/vendors/me/readiness", headers=customer(84))
    ready = {"ready": True, "missing": [], "request": None}
    assert (r.status_code, r.get_json()) == (200, {"demat": ready, "bank": ready, "unavailable": True})


def test_when_las_is_not_set_up_nothing_is_blocked(client, las_api, monkeypatch):
    monkeypatch.delenv("PORTAL_JOURNEY_KEY")
    r = client.get("/vendors/me/readiness", headers=customer(84))
    assert r.status_code == 200 and r.get_json()["unavailable"] is True and las_api.calls == []


def test_only_an_active_signed_in_customer_can_ask(client, las_api):
    assert client.get("/vendors/me/readiness").status_code == 401
    assert client.get("/vendors/me/readiness", headers=customer(90)).status_code == 403
    assert las_api.calls == []


def test_las_is_asked_once_for_the_guard_and_the_screen(client, las_api):
    las_api.readiness = lacks(demat=DEMAT_MISSING)
    client.get("/vendors/me/readiness", headers=customer(84))
    client.get("/vendors/me/readiness", headers=customer(84))
    client.post("/vendors/me/las-sanctions", json={"body": {"proposalAmount": "1"}}, headers=customer(84))
    assert len([c for c in las_api.calls if c["url"].endswith("/readiness")]) == 1
    client.get("/vendors/me/readiness", headers=customer(86))
    assert len([c for c in las_api.calls if c["url"].endswith("/readiness")]) == 2, "kept per customer"


def test_the_cache_expires(client, las_api, monkeypatch):
    now = [1000.0]
    monkeypatch.setattr(customer_readiness.time, "monotonic", lambda: now[0])
    client.get("/vendors/me/readiness", headers=customer(84))
    now[0] += customer_readiness.CACHE_SECONDS - 1
    client.get("/vendors/me/readiness", headers=customer(84))
    assert len(las_api.calls) == 1
    now[0] += 2
    client.get("/vendors/me/readiness", headers=customer(84))
    assert len(las_api.calls) == 2


def test_an_unreadable_answer_is_not_kept(client, las_api):
    las_api.readiness = FakeResponse(503, {"error": "down"})
    assert client.get("/vendors/me/readiness", headers=customer(84)).get_json()["unavailable"] is True
    las_api.readiness = lacks(demat=DEMAT_MISSING)
    assert client.get("/vendors/me/readiness", headers=customer(84)).get_json()["demat"]["ready"] is False


# --- the guards on the submits ----------------------------------------------------------------------------------------------

def expected_refusal(kind, missing):
    return {"error": customer_readiness.message(kind, missing), "details": {"code": "CUSTOMER_DETAILS_MISSING", "kind": kind, "missing": missing}}


def test_the_sanction_is_refused_while_demat_is_missing(client, las_api):
    las_api.readiness = lacks(demat=DEMAT_MISSING)
    r = client.post("/vendors/me/las-sanctions", json={"body": {"proposalAmount": "1000000"}}, headers=customer(84))
    assert (r.status_code, r.get_json()) == (409, expected_refusal("demat", DEMAT_MISSING))
    assert "DP ID and BO ID" in r.get_json()["error"]
    assert posts(las_api, "/sanctions") == []


def test_the_loan_application_is_refused_while_demat_is_missing(client, las_api):
    las_api.readiness = lacks(demat=DEMAT_MISSING)
    r = client.post("/vendors/me/loan-applications", json=APPLICATION, headers=customer(84))
    assert (r.status_code, r.get_json()) == (409, expected_refusal("demat", DEMAT_MISSING))
    assert posts(las_api, "/loan-applications") == []


def test_the_drawdown_is_refused_while_bank_is_missing_and_a_resubmit_too(client, las_api):
    las_api.readiness = lacks(bank=BANK_MISSING)
    r = client.post("/vendors/me/drawdowns", json=REQUEST, headers=customer(84))
    assert (r.status_code, r.get_json()) == (409, expected_refusal("bank", BANK_MISSING))
    r = client.put("/vendors/me/drawdowns/REQ-7", json=REQUEST, headers=customer(84))
    assert (r.status_code, r.get_json()) == (409, expected_refusal("bank", BANK_MISSING))
    assert [c for c in las_api.calls if c["method"] in ("post", "put")] == []


def test_a_request_waiting_with_las_is_said_in_the_refusal(client, las_api):
    las_api.readiness = FakeResponse(200, {"found": True, "demat": {"missing": DEMAT_MISSING, "request": REQ}, "bank": {"missing": [], "request": None}})
    r = client.post("/vendors/me/las-sanctions", json={"body": {"proposalAmount": "1"}}, headers=customer(84))
    assert r.status_code == 409 and "sent to LAS" in r.get_json()["error"] and r.get_json()["details"]["kind"] == "demat"


def test_demat_blocks_a_loan_only_and_bank_a_drawdown_only(client, las_api):
    las_api.readiness = lacks(demat=DEMAT_MISSING)
    assert client.post("/vendors/me/drawdowns", json=REQUEST, headers=customer(84)).status_code == 201
    las_api.calls.clear()
    customer_readiness.clear_cache()
    las_api.readiness = lacks(bank=BANK_MISSING)
    assert client.post("/vendors/me/las-sanctions", json={"body": {"proposalAmount": "1"}}, headers=customer(84)).status_code == 201
    assert client.post("/vendors/me/loan-applications", json=APPLICATION, headers=customer(84)).status_code == 201


def test_the_submits_go_on_when_las_says_ready_or_holds_nothing_back(client, las_api):
    for reply in (FakeResponse(200, READY), FakeResponse(200, {"found": False})):
        customer_readiness.clear_cache()
        las_api.readiness = reply
        assert client.post("/vendors/me/las-sanctions", json={"body": {"proposalAmount": "1"}}, headers=customer(84)).status_code == 201
        assert client.post("/vendors/me/drawdowns", json=REQUEST, headers=customer(84)).status_code == 201


@pytest.mark.parametrize("reply", [requests.ConnectionError("down"), FakeResponse(404, {"error": "no route"}), FakeResponse(200, {"x": 1})])
def test_the_submits_are_not_blocked_when_las_cannot_say(client, las_api, reply, caplog):
    las_api.readiness = reply
    with caplog.at_level(logging.INFO):
        assert client.post("/vendors/me/las-sanctions", json={"body": {"proposalAmount": "1"}}, headers=customer(84)).status_code == 201
        assert client.post("/vendors/me/drawdowns", json=REQUEST, headers=customer(84)).status_code == 201
    assert len(posts(las_api, "/sanctions")) == 1 and len(posts(las_api, "/drawdowns")) == 1


def test_a_malformed_application_is_refused_before_las_is_asked_anything(client, las_api):
    r = client.post("/vendors/me/loan-applications", json={**APPLICATION, "sanctionAmount": "abc"}, headers=customer(84))
    assert r.status_code == 400 and las_api.calls == []


# --- sending the details to LAS ---------------------------------------------------------------------------------------------

def test_a_demat_request_goes_to_las_with_the_signed_in_portal_id_only(client, las_api):
    r = client.post("/vendors/me/details-requests", json={**DEMAT_BODY, "portalId": 86}, headers=customer(84))
    assert (r.status_code, r.get_json()) == (201, {"request": {"id": "DU-1", "status": "Requested", "requestedAt": REQ["requestedAt"]}})
    [sent] = posts(las_api, "/details-update-requests")
    assert sent["url"] == "http://las.test/api/customer-portal/details-update-requests" and sent["headers"] == {"X-Portal-Key": JOURNEY_KEY}
    assert sent["json"] == {"portalId": 84, "kind": "demat", "values": {"dp_id": "IN300214", "bo_id": "1234567890123456"}}


def test_a_bank_request_goes_to_las_and_clears_the_cache(client, las_api):
    las_api.readiness = lacks(bank=BANK_MISSING)
    assert client.get("/vendors/me/readiness", headers=customer(84)).get_json()["bank"]["ready"] is False
    r = client.post("/vendors/me/details-requests", json=BANK_BODY, headers=customer(84))
    assert r.status_code == 201
    [sent] = posts(las_api, "/details-update-requests")
    assert sent["json"] == {"portalId": 84, "kind": "bank", "values": {"bank_account_no": ACCOUNT, "ifsc_code": "HDFC0001234", "bank_name": "HDFC Bank"}}
    las_api.readiness = FakeResponse(200, {"found": True, "demat": {"missing": [], "request": None}, "bank": {"missing": BANK_MISSING, "request": REQ}})
    assert client.get("/vendors/me/readiness", headers=customer(84)).get_json()["bank"]["request"] == REQ, "read again after the send"


@pytest.mark.parametrize("body, message", [
    (None, "JSON"),
    ({"values": {"dp_id": "IN300214"}}, "Demat or Bank"),
    ({"kind": "other", "values": {"dp_id": "IN300214"}}, "Demat or Bank"),
    ({"kind": "demat"}, "Enter the details"),
    ({"kind": "demat", "values": []}, "Enter the details"),
    ({"kind": "demat", "values": {}}, "at least one"),
    ({"kind": "demat", "values": {"dp_id": "  ", "bo_id": ""}}, "at least one"),
    ({"kind": "demat", "values": {"dp_id": "IN300214", "bank_name": "HDFC"}}, "do not belong"),
    ({"kind": "bank", "values": {"dp_id": "IN300214"}}, "do not belong"),
    ({"kind": "demat", "values": {"dp_id": 12345678}}, "text"),
    ({"kind": "demat", "values": {"dp_id": "IN30"}}, "DP ID"),
    ({"kind": "demat", "values": {"dp_id": "IN300214!"}}, "DP ID"),
    ({"kind": "demat", "values": {"bo_id": "1234"}}, "BO ID"),
    ({"kind": "demat", "values": {"demat_id": "ABC"}}, "Demat ID"),
    ({"kind": "demat", "values": {"depository": "BSE"}}, "CDSL or NSDL"),
    ({"kind": "demat", "values": {"dp_id": "A" * 300}}, "too long"),
    ({"kind": "bank", "values": {"bank_account_no": "12345"}}, "Account No"),
    ({"kind": "bank", "values": {"bank_account_no": "1234567890123456789"}}, "Account No"),
    ({"kind": "bank", "values": {"bank_account_no": "12345A7890"}}, "Account No"),
    ({"kind": "bank", "values": {"ifsc_code": "HDFC1001234"}}, "IFSC"),
    ({"kind": "bank", "values": {"bank_name": "B" * 101}}, "too long"),
])
def test_a_badly_shaped_request_is_refused_and_las_is_not_called(client, las_api, caplog, body, message):
    with caplog.at_level(logging.DEBUG):
        r = client.post("/vendors/me/details-requests", json=body, headers=customer(84))
    assert r.status_code == 400 and message in r.get_json()["error"]
    assert las_api.calls == []
    for value in ("12345A7890", "IN300214!"):
        assert value not in r.get_data(as_text=True)


def test_a_depository_and_ids_in_any_case_or_spacing_are_accepted(client, las_api):
    body = {"kind": "demat", "values": {"demat_id": "in30 0214 0000 0001", "depository": " nsdl "}}
    assert client.post("/vendors/me/details-requests", json=body, headers=customer(84)).status_code == 201
    assert posts(las_api, "/details-update-requests")[0]["json"]["values"] == {"demat_id": "IN30021400000001", "depository": "NSDL"}


@pytest.mark.parametrize("status, body, said", [
    (400, {"error": "The DP ID is not one LAS knows."}, "The DP ID is not one LAS knows."),
    (409, {"error": "Your Demat details are already with LAS's maker."}, "Your Demat details are already with LAS's maker."),
    (400, {}, readiness_api.REFUSED[400]),
    (409, None, readiness_api.REFUSED[409]),
])
def test_las_refusals_reach_the_customer_in_las_words(client, las_api, status, body, said):
    las_api.post = FakeResponse(status, body)
    r = client.post("/vendors/me/details-requests", json=DEMAT_BODY, headers=customer(84))
    assert (r.status_code, r.get_json()) == (status, {"error": said})
    assert audits(client) == []


@pytest.mark.parametrize("reply", [requests.ConnectionError("refused"), requests.Timeout("slow"), FakeResponse(500, {"error": "boom"}),
                                   FakeResponse(401, {"error": "Invalid or missing X-Portal-Key."}), FakeResponse(200, None, text="<html>")])
def test_las_unreachable_on_a_send_is_a_503_in_plain_words(client, las_api, reply):
    las_api.post = reply if isinstance(reply, Exception) or reply.status_code != 200 else FakeResponse(502, None, text="<html>")
    r = client.post("/vendors/me/details-requests", json=DEMAT_BODY, headers=customer(84))
    assert (r.status_code, r.get_json()) == (503, {"error": readiness_api.SEND_FAILED})


def test_las_not_set_up_on_a_send_is_a_503(client, las_api, monkeypatch):
    monkeypatch.delenv("PORTAL_JOURNEY_KEY")
    r = client.post("/vendors/me/details-requests", json=DEMAT_BODY, headers=customer(84))
    assert r.status_code == 503 and las_api.calls == []


def test_only_an_active_signed_in_customer_can_send(client, las_api):
    assert client.post("/vendors/me/details-requests", json=DEMAT_BODY).status_code == 401
    assert client.post("/vendors/me/details-requests", json=DEMAT_BODY, headers=customer(90)).status_code == 403
    assert las_api.calls == []


def test_a_customer_on_hold_cannot_send(client, las_api, monkeypatch):
    monkeypatch.setattr(agreement_hold, "state_for", lambda vendor_id, status, today=None: ({"on_hold": True, "reason": "expired"}, None))
    r = client.post("/vendors/me/details-requests", json=DEMAT_BODY, headers=customer(84))
    assert r.status_code == 423 and las_api.calls == []


def test_the_values_are_never_returned_audited_or_logged(client, las_api, caplog):
    las_api.post = FakeResponse(201, {"request": {**REQ, "values": {"bank_account_no": ACCOUNT}}})  # LAS echoing the values
    with caplog.at_level(logging.DEBUG):
        r = client.post("/vendors/me/details-requests", json=BANK_BODY, headers=customer(84))
        las_api.post = FakeResponse(500, {"error": f"cannot save {ACCOUNT}"})
        client.post("/vendors/me/details-requests", json=BANK_BODY, headers=customer(84))
    assert r.status_code == 201 and r.get_json() == {"request": {"id": "DU-1", "status": "Requested", "requestedAt": REQ["requestedAt"]}}
    assert ACCOUNT not in r.get_data(as_text=True)
    [(entity_id, action, actor, after)] = audits(client)
    assert (entity_id, action, actor) == ("DU-1", "submitted_to_las", "customer")
    detail = json.loads(after)
    assert detail["kind"] == "bank" and detail["fields"] == ["bank_account_no", "bank_name", "ifsc_code"] and detail["portal_id"] == 84
    assert ACCOUNT not in after and "HDFC" not in after
    assert ACCOUNT not in caplog.text and "HDFC0001234" not in caplog.text


# --- the Demat ID's Verify button (the onboarding form's lookup, for an active customer) ------------------------------------------

DEMAT_ID = "12081600"


@pytest.fixture
def demat_service(monkeypatch):
    calls = []

    def answer_with(status, body):
        def post(url, json, timeout):
            calls.append(json)
            if isinstance(body, requests.RequestException):
                raise body
            return FakeResponse(status, body)
        monkeypatch.setattr(demat.requests, "post", post)
        return calls
    return answer_with


def verify(client, value=DEMAT_ID, vendor=84, **kwargs):
    return client.post("/vendors/me/readiness/verify-demat", json={"value": value}, headers=customer(vendor), **kwargs)


def test_a_found_demat_id_fills_dp_bo_and_depository_only(client, demat_service, caplog):
    calls = demat_service(200, {"found": True, "records": [{"demat_account_id": DEMAT_ID, "dp_id": "12081600", "boid": "1208160012345678",
                                                            "depository": "cdsl", "holders": [{"name": "Someone"}], "bank": {"account": "9999"}}]})
    with caplog.at_level(logging.DEBUG):
        r = verify(client)
    assert r.status_code == 200
    body = r.get_json()
    assert body["verified"] is True and body["fill"] == {"dp_id": "12081600", "bo_id": "1208160012345678", "depository": "CDSL"}
    assert "Someone" not in r.get_data(as_text=True) and "9999" not in r.get_data(as_text=True)
    assert calls == [{"demat_account_id": DEMAT_ID}]
    assert DEMAT_ID not in caplog.text


def test_a_depository_other_than_cdsl_or_nsdl_is_left_for_the_customer(client, demat_service):
    demat_service(200, {"found": True, "records": [{"demat_account_id": DEMAT_ID, "dp_id": "12081600", "boid": "1208160012345678", "depository": "BSE"}]})
    assert "depository" not in verify(client).get_json()["fill"]


def test_a_demat_id_the_service_does_not_find_is_not_verified(client, demat_service):
    demat_service(200, {"found": False, "records": []})
    r = verify(client)
    assert r.status_code == 200 and r.get_json()["verified"] is False and "fill" not in r.get_json()


def test_an_unavailable_demat_service_is_a_503_in_plain_words(client, demat_service):
    demat_service(500, {"error": "boom"})
    r = verify(client)
    assert (r.status_code, r.get_json()) == (503, {"verified": False, "message": demat.UNAVAILABLE_MESSAGE})
    demat_service(0, requests.Timeout("slow"))
    assert verify(client).status_code == 503


def test_a_badly_formed_demat_id_is_refused_before_the_service_is_asked(client, demat_service):
    calls = demat_service(200, {"found": False})
    for value in ("", "1234", "1208-1600", None):
        r = verify(client, value)
        assert r.status_code == 400 and r.get_json()["verified"] is False
    assert calls == []


def test_the_services_own_refusal_is_bad_input(client, demat_service):
    demat_service(400, {"error": "demat_account_id is invalid"})
    r = verify(client)
    assert r.status_code == 400 and "demat_account_id is invalid" in r.get_json()["message"]


def test_only_an_active_signed_in_customer_can_verify(client, demat_service):
    calls = demat_service(200, {"found": False})
    assert client.post("/vendors/me/readiness/verify-demat", json={"value": DEMAT_ID}).status_code == 401
    assert verify(client, vendor=90).status_code == 403
    assert client.post("/vendors/me/readiness/verify-demat", data="x", headers=customer(84)).status_code == 400
    assert calls == []


# --- the bank account is verified before it is sent to LAS -------------------------------------------------------------------

FULL_BANK = {"kind": "bank", "values": {"account_holder_name": "Tarang Capital", "bank_account_no": ACCOUNT, "ifsc_code": "HDFC0001234", "bank_name": "HDFC Bank"}}


def stub_bank(monkeypatch, answer):
    seen = []
    monkeypatch.setattr(verification, "configured", lambda service: True)

    def verify(service, value, **context):
        seen.append((service, value, context))
        return answer
    monkeypatch.setattr(verification, "verify_for_form", verify)
    return seen


def test_a_bank_account_that_does_not_verify_is_not_sent(client, las_api, monkeypatch):
    seen = stub_bank(monkeypatch, ({"verified": False, "message": "The IFSC does not match this bank account."}, 200))
    r = client.post("/vendors/me/details-requests", json=FULL_BANK, headers=customer(84))
    assert (r.status_code, r.get_json()) == (422, {"error": "The IFSC does not match this bank account."})
    assert seen == [("BANK", ACCOUNT, {"pan": "AAKCT1234Q", "ifsc": "HDFC0001234", "holder_name": "Tarang Capital"})] and las_api.calls == []


def test_a_verified_bank_account_goes_to_las(client, las_api, monkeypatch):
    stub_bank(monkeypatch, ({"verified": True, "message": "Bank account number verified."}, 200))
    assert client.post("/vendors/me/details-requests", json=FULL_BANK, headers=customer(84)).status_code == 201
    assert len(posts(las_api, "/details-update-requests")) == 1


def test_the_bank_check_fails_closed_when_verification_is_down(client, las_api, monkeypatch):
    stub_bank(monkeypatch, ({"verified": False, "message": verification.UNAVAILABLE_MESSAGE}, 503))
    r = client.post("/vendors/me/details-requests", json=FULL_BANK, headers=customer(84))
    assert r.status_code == 503 and las_api.calls == []


def test_a_part_of_the_bank_details_is_left_to_las(client, las_api, monkeypatch):
    # With the IFSC or holder name not sent, the account cannot be judged on its own: LAS holds the rest and checks it.
    seen = stub_bank(monkeypatch, ({"verified": False, "message": "never asked"}, 200))
    assert client.post("/vendors/me/details-requests", json=BANK_BODY, headers=customer(84)).status_code == 201
    assert seen == []


# --- the Verify beside the account number: its details fill in --------------------------------------------------------------

def stub_record(monkeypatch, **record):
    seen = []
    row = {"ifsc": "HDFC0000123", "account_number": ACCOUNT, "account_status": "ACTIVE", "account_holder_name": "Tarang Capital Holdings Pvt Ltd",
           "holder_pan": "AAKCT1234Q", "bank_name": "HDFC Bank Ltd", "branch_name": "Nariman Point, Mumbai", **record}
    monkeypatch.setattr(verification, "configured", lambda service: True)

    def call(service, value):
        seen.append((service, value))
        return {"verified": True, "message": "Bank account verified.", "data": row}
    monkeypatch.setattr(verification, "call", call)
    return seen


def test_the_account_number_alone_fills_in_the_customers_own_account(client, monkeypatch):
    seen = stub_record(monkeypatch)
    r = client.post("/vendors/me/readiness/verify-bank", json={"value": ACCOUNT}, headers=customer(84))
    assert r.status_code == 200 and r.get_json()["verified"] is True
    assert r.get_json()["fill"] == {"ifsc_code": "HDFC0000123", "account_holder_name": "Tarang Capital Holdings Pvt Ltd", "bank_name": "HDFC Bank Ltd",
                                    "branch_name": "Nariman Point, Mumbai"}
    assert seen == [("BANK", ACCOUNT)] and "AAKCT" not in r.get_data(as_text=True)


def test_the_pan_comes_from_the_customers_record_not_from_the_browser(client, monkeypatch):
    stub_record(monkeypatch)
    # Customer 86 has no PAN on record; sending the account holder's PAN in the request does not make the account theirs.
    r = client.post("/vendors/me/readiness/verify-bank", json={"value": ACCOUNT, "pan": "AAKCT1234Q"}, headers=customer(86))
    assert r.status_code == 200 and r.get_json()["verified"] is False and "fill" not in r.get_json()
    assert "Tarang" not in r.get_data(as_text=True)


def test_an_account_of_another_pan_fills_in_nothing(client, monkeypatch):
    stub_record(monkeypatch, holder_pan="ZZZZZ9999Z")
    r = client.post("/vendors/me/readiness/verify-bank", json={"value": ACCOUNT}, headers=customer(84))
    assert r.get_json() == {"verified": False, "message": verification.BANK_NOT_YOURS_MESSAGE}


def test_typing_the_ifsc_and_holder_name_after_a_refusal_verifies_by_matching(client, monkeypatch):
    stub_record(monkeypatch, holder_pan="ZZZZZ9999Z")
    body = {"value": ACCOUNT, "ifsc": "HDFC0000123", "holder_name": "Tarang Capital Holdings Pvt Ltd"}
    r = client.post("/vendors/me/readiness/verify-bank", json=body, headers=customer(84))
    # The record is another PAN's: matching refuses it too, so the account cannot be borrowed by typing its details.
    assert r.get_json() == {"verified": False, "message": verification.BANK_PAN_MISMATCH_MESSAGE}


def test_verify_bank_needs_a_json_body_and_a_signed_in_customer(client):
    assert client.post("/vendors/me/readiness/verify-bank", data="x", headers=customer(84)).status_code == 400
    assert client.post("/vendors/me/readiness/verify-bank", json={"value": ACCOUNT}).status_code == 401


def test_an_active_customer_can_read_what_can_be_verified_and_verify(client, monkeypatch):
    # Edit details (an active customer) uses the onboarding form's routes: they must not be limited to draft and returned customers.
    r = client.get("/vendors/verify", headers=customer(84))
    assert r.status_code == 200 and "bank" in r.get_json()["services"]
    monkeypatch.setattr(verification, "call", lambda service, value: {"verified": True, "message": "", "data": {"pan": "ABCDE1234F"}})
    r = client.post("/vendors/verify/pan", json={"value": "ABCDE1234F"}, headers=customer(84))
    assert r.status_code == 200 and r.get_json()["verified"] is True


def test_the_verification_routes_still_need_a_signed_in_customer(client):
    assert client.get("/vendors/verify").status_code == 401
    assert client.post("/vendors/verify/pan", json={"value": "ABCDE1234F"}).status_code == 401
