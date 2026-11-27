"""The onboarding routes on SAP (T009 through sap_customers), with SAP mocked: signup, the draft, the submit and the PAN check.

Only portal.api.onboarding.onboarding (and the auth guard) is mounted on a small Flask app, so these tests do not depend on the app wiring
in portal/__init__.py. No SAP call is made: every sap_customers / sap_client function the routes use is replaced here.
"""
import pytest
from flask import Flask

from portal.api.customer import agreements, documents as document_routes
from portal.api.onboarding import onboarding, phone_verification
from portal.core import auth
from portal.integrations import sap_client, shared_services
from portal.services import agreement_hold, pan_registry, rejections, sap_customers

VID = "CR00000001"
EMAIL = "acme@x.test"
ETAG = 'W/"1"'


def customer(**over):
    """A T009 row as sap_customers.to_portal shapes it (an Organization, draft, every required field filled)."""
    row = {
        "vendor_id": VID, "email": EMAIL, "vendor_legal_name": "Acme Pvt Ltd", "name": "Acme Pvt Ltd", "contact_no": "+919876543210",
        "vendor_type": "Organization", "msme_status": "Not registered", "cin": "U12345MH2020PTC123456", "year_established": "2020",
        "currency": "INR", "gstin": "27ABCDE1234F1Z5", "pan": "ABCDE1234F", "street": "1 Road", "city": "Pune", "district": "Pune",
        "region": "Maharashtra", "postal_code": "411001", "status": "00", "stage": auth.STAGE_DRAFT, "submission_round": 0,
        "source": "SELF_SERVICE", "etag": ETAG, "legal_entity_type": "", "registered_at": "2026-11-27T00:00:00Z",
        "phone_verified_at": None, "email_verified_at": None,
    }
    row.update(over)
    return row


@pytest.fixture
def client(monkeypatch):
    app = Flask(__name__)
    app.register_blueprint(onboarding.bp)
    app.config["TESTING"] = True
    # The token guard reads the customer's auth row from SAP: the row is the one the test serves.
    state = {"row": customer(), "patch": [], "submit": [], "create": [], "delete": []}
    monkeypatch.setattr(sap_customers, "get_auth_row", lambda vid: {k: state["row"].get(k) for k in (
        "vendor_id", "email", "status", "stage", "submission_round", "source", "etag")})
    monkeypatch.setattr(sap_customers, "get", lambda vid, include_secrets=False: dict(state["row"]) if vid == VID else None)
    monkeypatch.setattr(agreement_hold, "state_for", lambda vid, status, today=None: (None, None))
    monkeypatch.setattr(agreements, "open_agreement_summary", lambda vid, stage: None)
    monkeypatch.setattr(rejections, "correction_history", lambda vid: [])
    monkeypatch.setattr(onboarding, "_send_registration_emails", lambda *a, **k: None)
    monkeypatch.setattr(onboarding, "pan_duplicate_check_enabled", lambda: False)
    monkeypatch.setattr(document_routes, "documents_for", lambda vid: [{"type": "pan"}, {"type": "gstin"}])
    app.state = state
    return app.test_client(), state


def bearer():
    return {"Authorization": "Bearer " + auth.issue_token(VID, EMAIL)}


def test_signup_creates_the_customer_with_a_scrypt_hash_and_emails_the_password(monkeypatch, client):
    http, state = client
    monkeypatch.setattr(shared_services, "_verified_email_error", lambda vid, email: None)
    monkeypatch.setattr(phone_verification, "verified_phone_error", lambda vid, phone: None)
    monkeypatch.setattr(phone_verification, "consume_verification", lambda vid, phone: True)
    monkeypatch.setattr(sap_customers, "by_email", lambda email, **kw: None)
    made = {}

    def fake_create(values, *, secrets=None, source=None, verified=None):
        made.update(values=values, secrets=secrets, verified=verified)
        return {"vendor_id": VID, "etag": ETAG}

    monkeypatch.setattr(sap_customers, "create", fake_create)
    monkeypatch.setattr(shared_services, "_send_customer_email", lambda to, message: True)

    response = http.post("/vendors/signup", json={"email": EMAIL, "contact_no": "+919876543210", "verification_id": "v1",
                                                 "phone_verification_id": "p1"})
    assert response.status_code == 201
    assert response.get_json()["vendor_id"] == VID
    assert "password" not in response.get_json()
    assert made["secrets"]["password_hash"].startswith("scrypt$")  # never the plain password
    assert made["values"] == {"email": EMAIL, "contact_no": "+919876543210"}
    assert made["verified"]["email_verified_at"] and made["verified"]["phone_verified_at"]


def test_signup_is_undone_when_the_credentials_email_cannot_be_sent(monkeypatch, client):
    http, _ = client
    monkeypatch.setattr(shared_services, "_verified_email_error", lambda vid, email: None)
    monkeypatch.setattr(phone_verification, "verified_phone_error", lambda vid, phone: None)
    monkeypatch.setattr(sap_customers, "by_email", lambda email, **kw: None)
    monkeypatch.setattr(sap_customers, "create", lambda values, **kw: {"vendor_id": VID, "etag": ETAG})
    monkeypatch.setattr(shared_services, "_send_customer_email", lambda to, message: False)
    deleted = []
    monkeypatch.setattr(sap_client, "delete", lambda service, path, etag, **kw: deleted.append((path, etag)))

    response = http.post("/vendors/signup", json={"email": EMAIL, "contact_no": "+919876543210", "verification_id": "v1",
                                                 "phone_verification_id": "p1"})
    assert response.status_code == 502
    assert deleted == [(f"LasWebTP(RequestID='{VID}')", ETAG)]


def test_signup_with_an_existing_email_is_refused_before_anything_is_created(monkeypatch, client):
    http, _ = client
    monkeypatch.setattr(shared_services, "_verified_email_error", lambda vid, email: None)
    monkeypatch.setattr(phone_verification, "verified_phone_error", lambda vid, phone: None)
    monkeypatch.setattr(sap_customers, "by_email", lambda email, **kw: customer())
    monkeypatch.setattr(sap_customers, "create", lambda *a, **k: pytest.fail("no customer may be created"))

    response = http.post("/vendors/signup", json={"email": EMAIL, "contact_no": "+919876543210", "verification_id": "v1",
                                                 "phone_verification_id": "p1"})
    assert response.status_code == 409 and response.get_json()["code"] == "email_exists"


def test_draft_saves_the_changed_values_with_the_etag_that_was_read(monkeypatch, client):
    http, state = client
    saved = []
    monkeypatch.setattr(sap_customers, "patch", lambda vid, values, etag, **kw: saved.append((values, etag)) or (None, None))

    response = http.put("/vendors/me/draft", json={"street": "2 Road"}, headers=bearer())
    assert response.status_code == 200
    assert saved == [({"street": "2 Road"}, ETAG)]


def test_draft_refused_with_409_when_the_record_changed_meanwhile(monkeypatch, client):
    http, _ = client

    def stale(vid, values, etag, **kw):
        raise sap_client.SapError("STALE_VERSION", "This record changed while you were working. Please reload and try again.", 409)

    monkeypatch.setattr(sap_customers, "patch", stale)
    response = http.put("/vendors/me/draft", json={"street": "2 Road"}, headers=bearer())
    assert response.status_code == 409 and response.get_json()["code"] == "STALE_VERSION"


def test_submit_saves_then_calls_SAP_submit_with_the_snapshot_and_the_fresh_etag(monkeypatch, client):
    http, state = client
    calls = []
    monkeypatch.setattr(sap_customers, "patch", lambda vid, values, etag, **kw: calls.append(("patch", etag)) or (None, None))
    monkeypatch.setattr(pan_registry, "taken", lambda pan, vid=None: False)
    monkeypatch.setattr(onboarding.verification, "enforce_on_submit", lambda values, only=None: None)

    def fake_submit(vid, etag, *, details_json, documents_json, gstin_at_submit="", idempotency_key=None):
        calls.append(("submit", etag, details_json, documents_json, gstin_at_submit))
        return None, None

    monkeypatch.setattr(sap_customers, "submit", fake_submit)
    response = http.post("/vendors/me/submit", json={"details": {"street": "2 Road"}}, headers=bearer())
    assert response.status_code == 200, response.get_json()
    assert calls[0] == ("patch", ETAG)
    assert calls[1][0] == "submit" and calls[1][1] == ETAG
    assert '"street": "2 Road"' in calls[1][2]
    assert calls[1][4] == "27ABCDE1234F1Z5"


def test_submit_refused_when_the_pan_belongs_to_another_customer(monkeypatch, client):
    http, _ = client
    monkeypatch.setattr(onboarding, "pan_duplicate_check_enabled", lambda: True)
    monkeypatch.setattr(pan_registry, "taken", lambda pan, vid=None: True)
    monkeypatch.setattr(sap_customers, "submit", lambda *a, **k: pytest.fail("a duplicate PAN must not be submitted"))

    response = http.post("/vendors/me/submit", json={"details": {}}, headers=bearer())
    assert response.status_code == 409 and response.get_json()["code"] == "PAN_TAKEN"


def test_submit_when_SAP_already_moved_the_status_answers_409(monkeypatch, client):
    http, _ = client
    monkeypatch.setattr(pan_registry, "taken", lambda pan, vid=None: False)
    monkeypatch.setattr(onboarding.verification, "enforce_on_submit", lambda values, only=None: None)
    monkeypatch.setattr(sap_customers, "patch", lambda *a, **k: (None, None))

    def already(vid, etag, **kw):
        raise sap_client.SapError("INVALID_TRANSITION", "INVALID_TRANSITION 01>01", 409)

    monkeypatch.setattr(sap_customers, "submit", already)
    response = http.post("/vendors/me/submit", json={"details": {"street": "2 Road"}}, headers=bearer())
    assert response.status_code == 409
    assert "already submitted" in response.get_json()["error"]


def test_check_pan_for_a_signed_in_customer_asks_SAP_and_an_anonymous_caller_gets_no_lookup(monkeypatch, client):
    http, _ = client
    monkeypatch.setattr(onboarding, "pan_duplicate_check_enabled", lambda: True)
    asked = []
    monkeypatch.setattr(pan_registry, "taken", lambda pan, vid=None: asked.append((pan, vid)) or True)

    taken = http.post("/vendors/check-pan", json={"pan": "abcde1234f"}, headers=bearer())
    assert taken.get_json()["exists"] is True and asked == [("ABCDE1234F", VID)]

    anonymous = http.post("/vendors/check-pan", json={"pan": "ABCDE1234F"})
    assert anonymous.get_json()["exists"] is False and len(asked) == 1
