"""Portal <-> LAS synchronisation on a real throwaway SQLite database (sqlite_db), with LAS stubbed:

* loan applications: the portal keeps none (2026-11-16). The customer's application is checked and passed to LAS as it
  is (POST), and read back from LAS (GET); LAS's 400 / 409 / 422 words reach the customer; LAS down -> 503 on a submit,
  lasUnavailable on a read. The database here has no loan_application table, so any query of it would fail these tests;
  a source scan also checks no backend module queries it;
* customer detail change requests: LAS maker -> LAS checker; only the checker's approval writes the vendor; four eyes;
  refused after disbursement and when LAS cannot confirm it;
* the Notification Center: LAS pushes each communication once (dedupe), mapped to the right customer only.
"""
import json
import pathlib
import re
import sqlite3
from types import SimpleNamespace

import pytest
import requests

from portal.services import agreement_hold, central_agreements, las_refusals
from portal.integrations import las_central
import app as portal
from portal.api.customer import profile  # noqa: E402
from conftest import APP_MODULES, patch_app  # noqa: E402,F401
from portal.core import auth
from portal.api.las import change_requests_review
from portal.api.customer import customer_home
from portal.api.customer import customer_journey
from portal.integrations import las_client, verification
from portal.api.las import las_integration
from portal.api.customer import loan_applications
from portal.api.customer import notification_center
from portal.api.customer import notifications_feed
from portal.core import sqlite_db
from portal.services import update_requests

KEY = "test-las-key"
JOURNEY_KEY = "test-journey-key"
PROFILE = ", ".join(f"{f} TEXT" for f in profile.PROFILE_FIELDS if f not in ("vendor_legal_name",))
# No loan_application table: the portal must not touch one.
SCHEMA = f"""
CREATE TABLE vendor (vendor_id INTEGER PRIMARY KEY, email TEXT, name TEXT, vendor_legal_name TEXT, status TEXT, submission_round INTEGER,
  source TEXT, sap_vendor TEXT, {PROFILE});
CREATE TABLE audit_log (id INTEGER PRIMARY KEY AUTOINCREMENT, entity_type TEXT, entity_id TEXT, action TEXT, actor TEXT, before_value TEXT,
  after_value TEXT, created_at DATETIME DEFAULT CURRENT_TIMESTAMP);
CREATE TABLE vendor_update_request (request_id INTEGER PRIMARY KEY AUTOINCREMENT, vendor_id INTEGER NOT NULL, status TEXT NOT NULL,
  old_values TEXT NOT NULL, new_values TEXT NOT NULL, changed_fields TEXT NOT NULL, requested_by TEXT,
  requested_at DATETIME DEFAULT CURRENT_TIMESTAMP, maker_actor TEXT, maker_actioned_at DATETIME, checker_actor TEXT,
  checker_actioned_at DATETIME, rejection_reason TEXT, applied_at DATETIME, updated_at DATETIME DEFAULT CURRENT_TIMESTAMP);
CREATE TABLE customer_notification (notification_id INTEGER PRIMARY KEY AUTOINCREMENT, vendor_id INTEGER NOT NULL, source_key TEXT NOT NULL,
  type TEXT NOT NULL, subject TEXT NOT NULL, summary TEXT, body TEXT, sent_to TEXT, application_ref TEXT, sanction_no TEXT, drawdown_no TEXT, doc_kind TEXT, doc_id TEXT,
  attachment TEXT, sent_at DATETIME NOT NULL, sent_by TEXT, created_at DATETIME DEFAULT CURRENT_TIMESTAMP, UNIQUE (vendor_id, source_key));
CREATE TABLE customer_notification_read (vendor_id INTEGER NOT NULL, notification_id TEXT NOT NULL,
  read_at DATETIME DEFAULT CURRENT_TIMESTAMP, PRIMARY KEY (vendor_id, notification_id));
CREATE TABLE vendor_agreement (agreement_id INTEGER PRIMARY KEY, agreement_no TEXT, vendor_id INTEGER, version INTEGER, status TEXT,
  terms_json TEXT, expires_at DATETIME, signed_at DATETIME, declined_at DATETIME);
CREATE TABLE agreement_event (event_id INTEGER PRIMARY KEY, agreement_id INTEGER, event_type TEXT, actor TEXT, detail TEXT, ip TEXT,
  created_at DATETIME);
INSERT INTO vendor (vendor_id, email, vendor_legal_name, status, submission_round, source, city, district, contact_no, gstin, pan)
  VALUES (84, 'a@x.test', 'Osprey Ltd', 'active', 1, 'self_service', 'Pune', 'Pune', '9876543210', '27ABCDE1234F1Z5', 'ABCDE1234F'),
         (86, 'b@x.test', 'Kestrel Ltd', 'active', 1, 'self_service', 'Delhi', 'Delhi', '9876543211', '07ABCDE1234G1Z5', 'ABCDE1234G');
INSERT INTO vendor_agreement VALUES (1, 'AGR-1', 84, 2, 'signed', '{{}}', NULL, '2026-11-01 10:00:00', NULL);
INSERT INTO agreement_event VALUES (5, 1, 'signed', 'vendor', NULL, NULL, '2026-11-01 10:00:00');
"""
# The customer's form as the portal takes it (LAS's "New loan application" form: a start date, collateral lines keyed by
# collateral type and security, the Sanction Amount and the penal interest; remarks optional).
APPLICATION = {
    "startDate": "2026-12-01", "sanctionAmount": "2500000", "penalInterest": "2",
    "lines": [{"productType": "EQ", "securityId": "INE002A01018", "quantity": "1000"}],
}
NOT_DISBURSED = {"sanctions": [], "drawdowns": [{"id": "1000-9", "status": "approved"}]}


@pytest.fixture
def client(tmp_path, monkeypatch):
    path = tmp_path / "sync.db"
    db = sqlite3.connect(path)
    db.executescript(SCHEMA)
    db.close()

    def connect():
        return sqlite_db.Connection(path)

    for module in (auth, customer_home, notifications_feed, loan_applications, change_requests_review,
                   notification_center, update_requests, *APP_MODULES):
        monkeypatch.setattr(module, "get_connection", connect)
    monkeypatch.setitem(las_integration.deps, "profile_fields", lambda: ["vendor_id", "email", "vendor_legal_name"])
    # Customer 84's signed agreement, as LAS Central reports it (the portal stores no agreements).
    signed = [{"agreement_id": "A-1", "reference": "AGR-1", "version": 2, "status": "signed",
               "signed": {"signed_at": "2026-11-01T04:30:00Z"}}]
    monkeypatch.setattr(las_central, "list_agreements", lambda vid: {"items": signed if int(vid) == 84 else []})
    central_agreements._cache.clear()
    monkeypatch.setenv("LAS_INTEGRATION_KEY", KEY)
    c = portal.app.test_client()
    c.path = path
    c.journey = {84: NOT_DISBURSED, 86: NOT_DISBURSED}
    monkeypatch.setattr(notifications_feed, "_journey", lambda vendor_id: c.journey.get(int(vendor_id)))
    patch_app(monkeypatch, "_send_email", lambda *a, **k: None)
    return c


def customer(vendor_id):
    return {"Authorization": f"Bearer {auth.issue_token(vendor_id, 'x@x.test')}"}


def las(client, method, url, **kwargs):
    return getattr(client, method)(url, headers={"X-LAS-Key": KEY}, **kwargs)


def query(client, sql, *params):
    conn = sqlite3.connect(client.path)
    conn.row_factory = sqlite3.Row
    try:
        return [dict(r) for r in conn.execute(sql, params).fetchall()]
    finally:
        conn.close()


def submit(client, vendor_id=84, **changes):
    return client.post("/vendors/me/loan-applications", json={**APPLICATION, **changes}, headers=customer(vendor_id))


# --- loan applications (sent to LAS, read back from LAS) --------------------------------------------------------------

# Test data in the shape of LAS's contract (an App), never presented as live.
LAS_APP = {
    "id": "1000-55", "status": "01", "statusLabel": "Pending", "statusText": "Pending", "requestedAmount": 2500000, "currency": "INR",
    "tenureMonths": 12, "startDate": None, "endDate": None, "purpose": "Working capital for the season",
    "collateral": [{"security_name": "Reliance Industries", "isin": "INE002A01018", "quantity": "1000"}], "remarks": "",
    "submittedAt": "2026-11-16T05:00:00Z", "sanctionNo": "", "decisionRemark": "",
}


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
    """requests.get / requests.post stand in for LAS: each call is recorded; `get` / `post` is the answer (or an exception
    to raise)."""
    monkeypatch.setenv("LAS_API_URL", "http://las.test/")
    # The backend's .env may name a fallback LAS: only the one stub here answers.
    monkeypatch.setenv("LAS_API_URL_FALLBACK", "")
    monkeypatch.setenv("PORTAL_JOURNEY_KEY", JOURNEY_KEY)
    ready = {"found": True, "demat": {"missing": [], "request": None}, "bank": {"missing": [], "request": None}}
    fake = SimpleNamespace(calls=[], get=FakeResponse(200, {"applications": []}), post=FakeResponse(201, {"application": LAS_APP}),
                           readiness=FakeResponse(200, ready))

    def answer(method):
        def call(url, **kwargs):
            if url.endswith("/readiness"):  # the submit's Demat check (customer_readiness.py): LAS says ready; not one of the calls these tests count
                return fake.readiness
            fake.calls.append({"method": method, "url": url, **kwargs})
            reply = getattr(fake, method)
            if isinstance(reply, Exception):
                raise reply
            return reply
        return call

    monkeypatch.setattr(las_client.requests, "get", answer("get"))
    monkeypatch.setattr(las_client.requests, "post", answer("post"))
    return fake


@pytest.mark.parametrize("changes, message", [
    ({"sanctionAmount": "0"}, "at least 1"),
    ({"sanctionAmount": "abc"}, "Sanction Amount"),
    ({"lines": []}, "at least one collateral"),
    ({"lines": [{"securityId": "INE002A01018", "quantity": "1000"}]}, "select a collateral type"),
    ({"lines": [{"productType": "EQ", "quantity": "1000"}]}, "select a security"),
    ({"lines": [{"productType": "EQ", "securityId": "INE002A01018", "quantity": -1}]}, "quantity"),
    ({"lines": [{"productType": "EQ", "securityId": "INE002A01018", "quantity": "1,000"}]}, "quantity"),
    ({"startDate": "2026-02-30"}, "Start date"),
    ({"penalInterest": "51"}, "Cannot be more than 50%"),
    ({"remarks": "x" * 1001}, "between 1 and 1000"),
])
def test_invalid_applications_are_refused_before_las_is_asked(client, las_api, changes, message):
    r = submit(client, **changes)
    assert r.status_code == 400 and message in r.get_json()["error"]
    assert las_api.calls == []


def test_a_past_start_date_is_left_to_las(client, las_api):
    # The portal checks the form's shape only; LAS decides whether the date is acceptable, and its words reach the customer.
    las_api.post = FakeResponse(400, {"error": "Start date cannot be in the past."})
    r = submit(client, startDate="2000-01-01")
    assert (r.status_code, r.get_json()) == (400, {"error": "Start date cannot be in the past."})
    assert las_api.calls[0]["json"]["startDate"] == "2000-01-01"


def test_submit_passes_the_application_to_las_for_the_signed_in_customer_only(client, las_api):
    # A portalId in the body is ignored: LAS is told the signed-in customer's id (84).
    r = submit(client, 84, portalId=86, startDate="2099-01-31", remarks="  Please   call  ",
               lines=[{"productType": "EQ", "securityId": " INE002A01018 ", "quantity": "1000.5"}])
    assert r.status_code == 201
    assert r.get_json() == {"application": {**LAS_APP, "statusText": "Pending"}}
    [call] = las_api.calls
    assert call["method"] == "post" and call["url"] == "http://las.test/api/customer-portal/loan-applications"
    assert call["headers"] == {"X-Portal-Key": JOURNEY_KEY} and call["timeout"] == las_client.TIMEOUT_SECONDS
    assert call["json"] == {
        "portalId": 84, "startDate": "2099-01-31", "sanctionAmount": 2500000.0, "penalInterest": 2.0,
        "lines": [{"productType": "EQ", "securityId": "INE002A01018", "quantity": 1000.5}], "remarks": "Please call",
    }
    # The submit is recorded under LAS's id; nothing else is stored.
    [audit] = query(client, "SELECT entity_id, action, actor, after_value FROM audit_log WHERE entity_type = 'loan_application'")
    assert (audit["entity_id"], audit["action"], audit["actor"]) == ("1000-55", "submitted_to_las", "customer")
    assert json.loads(audit["after_value"])["portal_id"] == 84


def test_submit_without_remarks_sends_no_remarks_key(client, las_api):
    # LAS's own form has no remarks: the key is sent only when the customer gave some.
    assert submit(client, remarks=None).status_code == 201
    sent = las_api.calls[0]["json"]
    assert "remarks" not in sent and sent["startDate"] == "2026-12-01"


def test_submit_still_succeeds_when_the_audit_row_cannot_be_written(client, las_api):
    conn = sqlite3.connect(client.path)
    conn.execute("DROP TABLE audit_log")
    conn.commit()
    conn.close()
    r = submit(client)
    assert r.status_code == 201 and r.get_json()["application"]["id"] == "1000-55"


@pytest.mark.parametrize("status, said", [
    (400, "Remarks is too long for SAP."),
    (409, "You already have a loan application pending with LAS (1000-55)."),
    (422, "Your SAP business partner has not been created yet."),
])
def test_las_refusals_reach_the_customer_in_las_words(client, las_api, status, said):
    las_api.post = FakeResponse(status, {"error": said})
    r = submit(client)
    assert (r.status_code, r.get_json()) == (status, {"error": said})
    las_api.post = FakeResponse(status, {})  # no words of its own: the portal's
    r = submit(client)
    assert r.status_code == status and r.get_json()["error"] == loan_applications.REFUSED[status]
    assert query(client, "SELECT * FROM audit_log WHERE entity_type = 'loan_application'") == []


def test_a_409_for_missing_demat_details_reaches_the_customer(client, las_api):
    # LAS asks for the Demat details before a sanction (2026-11-20): its text, the relationship manager line, the kind and what is missing.
    said = "Demat details must be entered before a sanction is created: DP ID and BO ID are missing from the customer's record."
    las_api.post = FakeResponse(409, {"error": said, "details": {
        "code": "CUSTOMER_DETAILS_MISSING", "kind": "demat", "partner": "1000123", "missing": [{"key": "dp_id", "label": "DP ID"}]}})
    r = submit(client)
    assert r.status_code == 409
    assert r.get_json() == {"error": f"{said} {las_refusals.RM_HINT}", "details": {
        "code": "CUSTOMER_DETAILS_MISSING", "kind": "demat", "missing": [{"key": "dp_id", "label": "DP ID"}]}}
    assert len([c for c in las_api.calls if c["method"] == "post"]) == 1, "never retried"
    assert query(client, "SELECT * FROM audit_log WHERE entity_type = 'loan_application'") == []


@pytest.mark.parametrize("reply", [
    requests.ConnectionError("connection refused"),
    requests.Timeout("timed out"),
    FakeResponse(503, {"error": "SAP is not reachable."}),
    FakeResponse(500, None, text="<html>boom</html>"),
    FakeResponse(401, {"error": "Invalid or missing X-Portal-Key."}),
])
def test_las_unreachable_on_submit_is_a_503_in_plain_words(client, las_api, reply):
    las_api.post = reply
    r = submit(client)
    assert (r.status_code, r.get_json()) == (503, {"error": loan_applications.SEND_FAILED})


def test_las_not_set_up_on_submit_is_a_503(client, las_api, monkeypatch):
    monkeypatch.delenv("LAS_API_URL")
    r = submit(client)
    assert r.status_code == 503 and las_api.calls == []


def test_list_is_read_from_las_with_las_statuses(client, las_api):
    las_api.get = FakeResponse(200, {"applications": [
        {**LAS_APP, "id": "1000-57", "status": "04", "statusLabel": "Reversed", "statusText": "Reversed"},
        {**LAS_APP, "id": "1000-56", "status": "02", "statusLabel": "Approved", "statusText": "Approved", "sanctionNo": "SN-77"},
        {**LAS_APP, "id": "1000-55", "status": "03", "statusLabel": "Rejected", "statusText": "Rejected", "decisionRemark": "Not eligible"},
        {**LAS_APP, "id": "1000-54", "status": 1, "statusLabel": "Pending"},
    ]})
    r = client.get("/vendors/me/loan-applications", headers=customer(84))
    assert r.status_code == 200
    body = r.get_json()
    assert body["lasUnavailable"] is False
    assert [(a["id"], a["status"], a["statusLabel"], a["statusText"]) for a in body["applications"]] == [
        ("1000-57", "04", "Reversed", "Correction Required"), ("1000-56", "02", "Approved", "Approved"),
        ("1000-55", "03", "Rejected", "Rejected"), ("1000-54", "01", "Pending", "Pending"),
    ]
    assert body["applications"][1]["sanctionNo"] == "SN-77" and body["applications"][2]["decisionRemark"] == "Not eligible"
    [call] = las_api.calls
    assert call["url"] == "http://las.test/api/customer-portal/loan-applications" and call["params"] == {"portalId": 84}
    assert call["headers"] == {"X-Portal-Key": JOURNEY_KEY}
    # Another customer is asked about as themselves.
    client.get("/vendors/me/loan-applications", headers=customer(86))
    assert las_api.calls[1]["params"] == {"portalId": 86}


@pytest.mark.parametrize("reply", [
    requests.ConnectionError("connection refused"),
    FakeResponse(503, {"error": "SAP is not reachable."}),
    FakeResponse(200, None, text="<html>not json</html>"),
    FakeResponse(200, {"items": []}),
    FakeResponse(401, {"error": "Invalid or missing X-Portal-Key."}),
])
def test_list_when_las_is_unreachable_still_renders(client, las_api, reply):
    las_api.get = reply
    r = client.get("/vendors/me/loan-applications", headers=customer(84))
    assert (r.status_code, r.get_json()) == (200, {"applications": [], "lasUnavailable": True})


def test_list_when_las_is_not_set_up_still_renders(client, las_api, monkeypatch):
    monkeypatch.delenv("PORTAL_JOURNEY_KEY")
    r = client.get("/vendors/me/loan-applications", headers=customer(84))
    assert (r.status_code, r.get_json()) == (200, {"applications": [], "lasUnavailable": True})
    assert las_api.calls == []


def test_list_passes_las_loan_type_penal_interest_and_maker_collateral_through(client, las_api):
    line = {"lineNo": 1, "security": "Infosys", "securityClass": "Equity", "isin": "INE009A01021", "quantity": 200,
            "unitValue": 1500, "value": 300000, "ltvPct": 50, "maxLoanAmount": 150000, "currency": "INR",
            "pledgeStatus": "Pending", "dealNo": ""}
    las_api.get = FakeResponse(200, {"applications": [
        {**LAS_APP, "id": "1000-58", "loanType": {"code": "LAS", "label": "Loan against shares"}, "penalInterest": 2.5, "lasCollateral": [line]},
        {**LAS_APP, "id": "1000-59", "loanType": "Credit Line", "penalInterest": None, "lasCollateral": []},
        {**LAS_APP, "id": "1000-60"},
    ]})
    apps = client.get("/vendors/me/loan-applications", headers=customer(84)).get_json()["applications"]
    assert apps[0]["loanType"] == {"code": "LAS", "label": "Loan against shares"}
    assert apps[0]["penalInterest"] == 2.5 and apps[0]["lasCollateral"] == [line]
    assert (apps[1]["loanType"], apps[1]["penalInterest"], apps[1]["lasCollateral"]) == ("Credit Line", None, [])
    assert apps[0]["collateral"] == LAS_APP["collateral"]  # the customer's own lines stay as they were
    assert not {"loanType", "penalInterest", "lasCollateral"} & apps[2].keys()


def test_correct_and_resubmit_and_the_las_facing_routes_are_gone(client, las_api):
    assert client.put("/vendors/me/loan-applications/7", json=APPLICATION, headers=customer(84)).status_code == 404
    assert las(client, "get", "/las/loan-applications").status_code == 404
    assert las(client, "get", "/las/loan-applications?queue=maker").status_code == 404
    assert las(client, "get", "/las/loan-applications/7").status_code == 404
    for action in ("lock", "unlock", "forward", "return", "reject"):
        r = las(client, "post", "/las/loan-applications/7/actions", json={"role": "maker", "action": action, "by": "m", "las_ref": "1000-55"})
        assert r.status_code == 404
    assert not any(rule.rule.startswith("/las/loan-applications") for rule in portal.app.url_map.iter_rules())
    assert las_api.calls == []


def test_no_backend_module_queries_the_loan_application_table():
    backend = pathlib.Path(__file__).resolve().parent.parent
    pattern = re.compile(r"\b(FROM|INTO|UPDATE|JOIN|TABLE)\s+`?loan_application\b", re.IGNORECASE)
    offenders = [f"{path.name}:{n}" for path in sorted(backend.glob("*.py"))
                 for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1) if pattern.search(line)]
    assert offenders == []
    assert "loan_application" not in {row["name"] for row in sqlite_master()}


def sqlite_master():
    conn = sqlite3.connect(":memory:")
    conn.executescript(SCHEMA)
    conn.row_factory = sqlite3.Row
    try:
        return [dict(r) for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")]
    finally:
        conn.close()


# --- customer detail change requests ----------------------------------------------------------------------------------

def request_change(client, vendor_id=84, **details):
    return client.post("/vendors/update-requests", json={"vendor_id": vendor_id, "details": {"gstin": "27ABCDE1234F1Z5", **details}},
                       headers=customer(vendor_id))


def cr(client, request_id, role, action, by, **extra):
    return las(client, "post", f"/las/change-requests/{request_id}/actions", json={"role": role, "action": action, "by": by, **extra})


def vendor(client, vendor_id=84):
    return query(client, "SELECT city, district FROM vendor WHERE vendor_id = ?", vendor_id)[0]


def test_only_the_checker_approval_writes_the_vendor(client):
    r = request_change(client, city="Mumbai")
    assert r.status_code == 201
    request_id = r.get_json()["request_id"]
    assert vendor(client)["city"] == "Pune"
    assert [x["id"] for x in las(client, "get", "/las/change-requests?queue=maker").get_json()] == [request_id]
    assert cr(client, request_id, "checker", "approve", "checker1").status_code == 409  # not with the checker yet
    assert cr(client, request_id, "maker", "forward", "maker1").status_code == 200
    assert vendor(client)["city"] == "Pune"  # pending: the approved record is untouched
    assert cr(client, request_id, "checker", "approve", "maker1").status_code == 409  # four eyes
    assert cr(client, request_id, "checker", "approve", "checker1").status_code == 200
    assert vendor(client)["city"] == "Mumbai"
    row = query(client, "SELECT status, maker_actor, checker_actor, applied_at FROM vendor_update_request")[0]
    assert row["status"] == "approved" and row["maker_actor"] == "maker1" and row["checker_actor"] == "checker1" and row["applied_at"]
    actions = [a["action"] for a in query(client, "SELECT action FROM audit_log ORDER BY id")]
    assert actions == ["maker_forward", "details_updated", "checker_approve"]


def test_returns_and_rejections_keep_the_approved_data_and_the_trail(client):
    request_id = request_change(client, city="Mumbai").get_json()["request_id"]
    cr(client, request_id, "maker", "forward", "maker1")
    assert cr(client, request_id, "checker", "return", "checker1").status_code == 400  # remark required
    assert cr(client, request_id, "checker", "return", "checker1", remark="Attach proof").status_code == 200
    assert las(client, "get", "/las/change-requests?queue=maker").get_json()[0]["id"] == request_id  # back with the maker
    mine = client.get("/vendors/update-requests?vendor_id=84", headers=customer(84)).get_json()[0]
    assert mine["rejection_reason"] is None  # the checker's note to the maker is internal
    assert "maker_actor" not in mine and "checker_actor" not in mine and "maker1" not in json.dumps(mine)
    assert cr(client, request_id, "maker", "return", "maker1", remark="Wrong city spelling").status_code == 200
    assert vendor(client)["city"] == "Pune"
    mine = client.get("/vendors/update-requests?vendor_id=84", headers=customer(84)).get_json()
    assert mine[0]["status"] == "returned" and mine[0]["rejection_reason"] == "Wrong city spelling"
    # A returned request is closed: the customer can send a corrected one, which can be rejected.
    second = request_change(client, city="Mumbai City").get_json()["request_id"]
    assert cr(client, second, "maker", "reject", "maker1", remark="Duplicate").status_code == 200
    assert vendor(client)["city"] == "Pune"
    history = las(client, "get", f"/las/change-requests/{request_id}").get_json()["history"]
    assert [h["action"] for h in history] == ["maker_forward", "checker_return", "maker_return"]


def test_details_changed_meanwhile_are_not_overwritten(client):
    request_id = request_change(client, city="Mumbai").get_json()["request_id"]
    cr(client, request_id, "maker", "forward", "maker1")
    conn = sqlite3.connect(client.path)
    conn.execute("UPDATE vendor SET city = 'Nagpur' WHERE vendor_id = 84")
    conn.commit()
    conn.close()
    r = cr(client, request_id, "checker", "approve", "checker1")
    assert r.status_code == 409 and "changed since" in r.get_json()["error"]
    assert vendor(client)["city"] == "Nagpur"


def test_a_detail_change_follows_the_msme_rule_for_every_customer_type(client, monkeypatch):
    # 2026-11-16: Registered -> the Udyam number only; any other status -> the CIN only. An Organization included.
    stub_verification(monkeypatch, {"verified": True, "message": "", "data": {}})  # the Udyam number is verified now; that is not under test here
    cin = "U74999MH2011PTC000042"
    conn = sqlite3.connect(client.path)
    conn.execute("UPDATE vendor SET vendor_type = 'Organization', msme_status = 'Not registered', cin = ? WHERE vendor_id = 84", (cin,))
    conn.commit()
    conn.close()
    r = request_change(client, vendor_type="Organization", msme_status="Registered", cin=cin)
    assert (r.status_code, r.get_json()["error"]) == (400, "udyam_number is required when msme_status is Registered")
    r = request_change(client, vendor_type="Organization", msme_status="Registered", udyam_number="UDYAM-MH-01-0000042", cin=cin)
    assert r.status_code == 201, r.get_json()
    row = query(client, "SELECT new_values FROM vendor_update_request")[0]
    new_values = json.loads(row["new_values"])
    assert new_values["cin"] is None and new_values["udyam_number"] == "UDYAM-MH-01-0000042"  # the registered Organization drops its CIN
    cr(client, r.get_json()["request_id"], "maker", "reject", "maker1", remark="Test")
    # Back to Not applicable: the CIN is required again, whatever the type.
    conn = sqlite3.connect(client.path)
    conn.execute("UPDATE vendor SET msme_status = 'Registered', udyam_number = 'UDYAM-MH-01-0000042', cin = NULL WHERE vendor_id = 84")
    conn.commit()
    conn.close()
    r = request_change(client, vendor_type="Organization", msme_status="Not applicable", udyam_number="UDYAM-MH-01-0000042")
    assert (r.status_code, r.get_json()["error"]) == (400, "cin is required when msme_status is not Registered")
    # An unchanged status never quietly removes a value already on record.
    conn = sqlite3.connect(client.path)
    conn.execute("UPDATE vendor SET cin = ? WHERE vendor_id = 84", (cin,))
    conn.commit()
    conn.close()
    r = request_change(client, vendor_type="Organization", msme_status="Registered", udyam_number="UDYAM-MH-01-0000042", cin=cin, city="Mumbai")
    assert r.status_code == 201, r.get_json()
    assert json.loads(query(client, "SELECT changed_fields FROM vendor_update_request ORDER BY request_id DESC")[0]["changed_fields"]) == ["city"]


def test_no_changes_after_disbursement_or_when_las_cannot_confirm(client):
    client.journey[84] = {"sanctions": [], "drawdowns": [{"id": "1000-9", "status": "disbursed"}]}
    r = request_change(client, city="Mumbai")
    assert r.status_code == 409 and r.get_json()["code"] == "details_locked"
    assert client.get("/vendors/me/update-requests/eligibility", headers=customer(84)).get_json()["allowed"] is False
    client.journey[84] = None
    assert request_change(client, city="Mumbai").status_code == 409
    client.journey[84] = NOT_DISBURSED
    assert client.get("/vendors/me/update-requests/eligibility", headers=customer(84)).get_json() == {"allowed": True, "reason": None}
    request_id = request_change(client, city="Mumbai").get_json()["request_id"]
    cr(client, request_id, "maker", "forward", "maker1")
    client.journey[84] = {"sanctions": [], "drawdowns": [{"id": "1000-9", "status": "settled"}]}  # disbursed meanwhile
    r = cr(client, request_id, "checker", "approve", "checker1")
    assert r.status_code == 409 and "disbursed" in r.get_json()["error"]
    assert vendor(client)["city"] == "Pune"


# --- notification center ----------------------------------------------------------------------------------------------

MEMO = {"portal_id": 84, "source_key": "sanction-memo:1000-55", "type": "memo", "subject": "Sanction SN-77 approved - Sanction Memo attached",
        "sanction_no": "SN-77", "doc_kind": "sanction", "doc_id": "1000-55", "sent_to": "a@x.test", "sent_at": "2026-11-16T05:00:00Z"}


def test_las_push_is_kept_once_for_the_right_customer(client):
    assert client.post("/las/notifications", json=MEMO).status_code == 401
    assert las(client, "post", "/las/notifications", json={**MEMO, "type": "sms"}).status_code == 400
    assert las(client, "post", "/las/notifications", json={**MEMO, "doc_kind": "sanction", "doc_id": None}).status_code == 400
    assert las(client, "post", "/las/notifications", json={**MEMO, "portal_id": 999}).status_code == 404
    first = las(client, "post", "/las/notifications", json=MEMO)
    assert first.status_code == 201
    again = las(client, "post", "/las/notifications", json=MEMO)
    assert again.status_code == 200 and again.get_json() == {"duplicate": True}
    assert len(query(client, "SELECT * FROM customer_notification")) == 1
    assert query(client, "SELECT sent_at FROM customer_notification")[0]["sent_at"] == "2026-11-16 05:00:00"

    mine = client.get("/vendors/me/notification-center", headers=customer(84)).get_json()
    memo = next(i for i in mine["items"] if i["type"] == "memo")
    assert memo["document"] == {"kind": "sanction", "id": "1000-55"} and memo["read"] is False
    assert {i["type"] for i in mine["items"]} == {"memo", "agreement"} and mine["unread"] == 2
    assert client.get("/vendors/me/notification-center", headers=customer(86)).get_json()["items"] == []


def test_read_marks_only_the_customers_own_items(client):
    comm_id = las(client, "post", "/las/notifications", json=MEMO).get_json()["id"]
    assert client.post("/vendors/me/notification-center/read", json={"ids": ["bogus"]}, headers=customer(84)).status_code == 400
    assert client.post("/vendors/me/notification-center/read", json={"ids": [comm_id]}, headers=customer(86)).get_json()["marked"] == 0
    assert client.post("/vendors/me/notification-center/read", json={"ids": [comm_id]}, headers=customer(84)).get_json()["marked"] == 1
    mine = client.get("/vendors/me/notification-center?unread=1", headers=customer(84)).get_json()
    assert [i["id"] for i in mine["items"]] == ["agr-A-1-v2-signed"] and mine["unread"] == 1
    assert client.post("/vendors/me/notification-center/read", json={"all": True}, headers=customer(84)).get_json()["marked"] == 1
    assert client.get("/vendors/me/notification-center", headers=customer(84)).get_json()["unread"] == 0
    only_memos = client.get("/vendors/me/notification-center?type=memo", headers=customer(84)).get_json()["items"]
    assert [i["type"] for i in only_memos] == ["memo"]


# --- a change request verifies the verifiable details it changes (and only those) -------------------------------------------------

def stub_verification(monkeypatch, outcome):
    calls = []

    def call(service, value):
        calls.append((service, value))
        if isinstance(outcome, Exception):
            raise outcome
        return outcome
    monkeypatch.setattr(verification, "call", call)
    monkeypatch.setattr(verification, "configured", lambda service: True)
    return calls


def test_a_changed_aadhaar_that_does_not_verify_is_refused_and_no_request_is_made(client, monkeypatch):
    calls = stub_verification(monkeypatch, {"verified": False, "message": "No Aadhaar record found.", "data": {}})
    r = request_change(client, aadhaar_no="234567890123")
    assert (r.status_code, r.get_json()["error"]) == (422, "No Aadhaar record found.")
    assert calls == [("AADHAAR", "234567890123")]
    assert client.get("/vendors/update-requests?vendor_id=84", headers=customer(84)).get_json() == []


def test_a_changed_aadhaar_that_verifies_is_sent(client, monkeypatch):
    stub_verification(monkeypatch, {"verified": True, "message": "", "data": {}})
    assert request_change(client, aadhaar_no="234567890123").status_code == 201


def test_a_change_that_touches_nothing_verifiable_calls_no_verification(client, monkeypatch):
    calls = stub_verification(monkeypatch, {"verified": False, "message": "never asked", "data": {}})
    assert request_change(client, city="Mumbai").status_code == 201 and calls == []


def test_a_changed_aadhaar_fails_closed_when_verification_is_down(client, monkeypatch):
    stub_verification(monkeypatch, verification.VerificationUnavailable("down"))
    r = request_change(client, aadhaar_no="234567890123")
    assert r.status_code == 503 and r.get_json()["error"] == verification.UNAVAILABLE_MESSAGE
