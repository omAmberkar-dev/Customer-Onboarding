"""Onboarding pushback Stage 1 (a return round with no items returns the whole application) and the change-request blocklist (2026-12-07).
SAP is replaced by fakes; nothing leaves the process."""
import pytest
from flask import Flask, g

from portal.api.customer import profile
from portal.integrations import sap_client
from portal.services import rejections, update_requests, vendors

R, I = rejections.RETURN, rejections.ITEM
ONBOARDING_VALIDATION = vendors._validate_vendor_values   # captured before the fixture below replaces it
FIELDS = [{rejections.P_FIELD["field_key"]: "pan", rejections.P_FIELD["field_label"]: "PAN"},
          {rejections.P_FIELD["field_key"]: "bank_name", rejections.P_FIELD["field_label"]: "Bank"}]


def round_row(items=(), **changes):
    return {R["entity_type"]: "CUSTOMER", R["entity_key"]: "CR1", R["round_no"]: "001", R["returned_from_role"]: "MAKER",
            R["returned_to_role"]: "CUSTOMER", R["overall_remark"]: "Please redo it", R["returned_at"]: "2026-12-07T10:00:00Z",
            R["status"]: "02", rejections.NAV_ITEMS: list(items), **changes}


@pytest.fixture
def sap(monkeypatch):
    """Rounds are what `rounds` holds; T040 answers FIELDS."""
    state = {"rounds": [round_row()], "queries": []}

    def query(service, entity, **kwargs):
        state["queries"].append((entity, kwargs.get("filter")))
        if entity == rejections.FIELD_SET:
            return FIELDS, None
        return state["rounds"], None

    monkeypatch.setattr(sap_client, "query", query)
    return state


def test_a_round_without_items_returns_the_whole_application(sap):
    rejection = rejections.get_open_rejection("CR1")
    assert rejection["whole_application"] is True and rejection["items"] == []
    assert rejection["overall_remark"] == "Please redo it" and rejection["rejected_by_role"] == "maker" and rejection["rejected_at"]
    assert [f["field_key"] for f in rejection["editable_fields"]] == ["pan", "bank_name"]
    # LAS's list is read as "customer-editable and active", for the customer's entity type only
    assert "edit_customer eq true" in sap["queries"][-1][1] and "active eq true" in sap["queries"][-1][1]   # Edm.Boolean in T040 (live, 2026-12-07) and "entity_type eq 'CUSTOMER'" in sap["queries"][-1][1]


def test_a_whole_return_lets_every_editable_field_and_every_document_through(sap):
    asked = rejections.open_field_keys("CR1")
    assert {"pan", "bank_name"} <= asked and rejections.allows_document(asked, "bank") and rejections.allows_document(asked, "pan")
    sent = {"pan": "X", "bank_name": "Y", "vendor_id": "CR9", "email": "a@b.co", "legal_entity_type": "Partnership", "keyIndividuals": []}
    assert rejections.restrict_to_open_return("CR1", sent) == {"pan": "X", "bank_name": "Y", "legal_entity_type": "Partnership", "keyIndividuals": []}


def test_a_round_with_items_keeps_to_the_flagged_fields_and_documents(sap):
    sap["rounds"] = [round_row(items=[{I["item_no"]: "001", I["field_key"]: "pan", I["field_label"]: "PAN", I["remark"]: "x", I["fixed"]: ""},
                                      {I["item_no"]: "002", I["field_key"]: "doc_bank", I["field_label"]: "Bank doc", I["remark"]: "y", I["fixed"]: ""}])]
    rejection = rejections.get_open_rejection("CR1")
    assert rejection["whole_application"] is False and "editable_fields" not in rejection
    asked = rejections.open_field_keys("CR1")
    assert asked == {"pan", "doc_bank"} and rejections.allows_document(asked, "bank") and not rejections.allows_document(asked, "pan")
    assert rejections.restrict_to_open_return("CR1", {"pan": "X", "bank_name": "Y", "keyIndividuals": []}) == {"pan": "X"}
    assert all(entity != rejections.FIELD_SET for entity, _ in sap["queries"])   # T040 is read only when the whole application is returned


def test_a_round_that_stays_inside_las_is_never_the_customers(sap):
    sap["rounds"] = [round_row(**{R["returned_from_role"]: "CHECKER", R["returned_to_role"]: "MAKER"})]
    assert rejections.get_open_rejection("CR1") is None and rejections.open_field_keys("CR1") == set()
    assert rejections.correction_history("CR1") == []
    sap["rounds"] = [round_row(**{R["status"]: "03"}), round_row(**{R["status"]: "03", R["returned_to_role"]: "MAKER"})]
    assert len(rejections.correction_history("CR1")) == 1


def test_history_shows_the_remark_the_date_and_the_role(sap):
    sap["rounds"] = [round_row(**{R["status"]: "03", R["resubmitted_at"]: "2026-12-08T09:00:00Z"})]
    [old] = rejections.correction_history("CR1")
    assert (old["overall_remark"], old["rejected_by_role"], old["rejected_at"], old["whole_application"]) == ("Please redo it", "maker", "2026-12-07T10:00:00Z", True)


def test_the_fallback_confirms_only_the_items_the_customer_left_alone(sap, monkeypatch):
    sap["rounds"] = [round_row(items=[{I["item_no"]: "001", I["field_key"]: "pan", I["fixed"]: "X"},
                                      {I["item_no"]: "002", I["field_key"]: "bank_name", I["fixed"]: ""}])]
    posted = []
    monkeypatch.setattr(sap_client, "post", lambda service, path, body, **kwargs: posted.append(path) or ({}, None))
    assert rejections.confirm_all_open("CR1") == ["bank_name"]
    assert len(posted) == 1 and posted[0].endswith(f"{rejections.CONFIRM_ACTION}") and "item_no='002'" in posted[0]


# ---- change requests: the blocklist ---------------------------------------------------------------------------------------------------

def test_the_blocklist_is_the_agreed_one():
    assert set(update_requests.CHANGE_REQUEST_LOCKED_FIELDS) == {
        "vendor_legal_name", "vendor_type", "year_established", "pan", "gstin", "msme_status", "cin", "udyam_number", "registration_number",
        "aadhaar_no", "street", "region", "postal_code"}


def _view():
    view = profile.create_update_request
    while hasattr(view, "__wrapped__"):
        view = view.__wrapped__
    return view


@pytest.fixture
def customer(monkeypatch):
    row = {"vendor_id": "CR1", "stage": "active", "email": "a@b.co", "gstin": "29ABCDE1234F1Z5", "pan": "ABCDE1234F", "city": "Pune",
           "vendor_legal_name": "Acme", "vendor_type": "02", "msme_status": "03", "cin": "", "street": "1 Main", "bank_name": "HDFC"}
    created = []
    monkeypatch.setattr(profile.sap_customers, "get", lambda vid, **k: dict(row))
    monkeypatch.setattr(profile.update_requests, "get_open_request", lambda vid: None)
    # A disbursed (or unreadable) loan status must not stop a request any more: the lock is never even asked.
    monkeypatch.setattr(profile.update_requests, "disbursement_lock", lambda vid: pytest.fail("the disbursement lock must not be consulted"))
    monkeypatch.setattr(profile.update_requests, "create_request", lambda *a: created.append(a) or {"request_id": "7"})
    monkeypatch.setattr(profile.verification, "enforce_on_submit", lambda *a, **k: None)
    monkeypatch.setattr(profile.vendors, "_validate_vendor_values", lambda *a, **k: None)
    monkeypatch.setattr(profile.shared_services, "_send_customer_email", lambda *a, **k: True)
    monkeypatch.setattr(profile.shared_services, "_send_email", lambda *a, **k: True)
    return created


def post(details):
    app = Flask(__name__)
    with app.test_request_context(json={"vendor_id": "CR1", "details": details}):
        g.vendor = {"vendor_id": "CR1", "email": "a@b.co"}
        response = _view()()
        body, status = (response if isinstance(response, tuple) else (response, 200))[:2]
        return body.get_json(), status


@pytest.mark.parametrize("field", ["vendor_legal_name", "vendor_type", "year_established", "pan", "gstin", "msme_status", "cin", "udyam_number",
                                   "aadhaar_no", "street", "region", "postal_code"])
def test_each_blocked_field_is_refused_by_name(customer, field):
    body, status = post({field: "changed"})
    assert status == 400 and field in body["error"] and customer == []


def test_registration_number_is_not_a_requestable_field_at_all(customer):
    body, status = post({"registration_number": "changed"})   # not in PROFILE_FIELDS: ignored, so there is nothing to send
    assert status == 400 and customer == []


def test_a_blocked_field_is_refused_even_when_it_was_blank(customer):
    body, status = post({"cin": "U12345MH2020PTC123456"})   # stored CIN is blank: still not changeable here
    assert status == 400 and "cin" in body["error"]


def test_an_allowed_field_and_an_unchanged_blocked_one_go_through(customer):
    body, status = post({"city": "Mumbai", "pan": "ABCDE1234F", "gstin": "29ABCDE1234F1Z5"})
    assert status == 201 and customer and customer[0][3] == ["city"]


def test_eligibility_is_always_open_and_lists_the_locked_fields(monkeypatch):
    from portal.api.customer import change_requests
    view = change_requests.eligibility
    while hasattr(view, "__wrapped__"):
        view = view.__wrapped__
    monkeypatch.setattr(change_requests.update_requests, "disbursement_lock", lambda vid: pytest.fail("the disbursement lock must not be consulted"))
    with Flask(__name__).test_request_context():
        g.vendor = {"vendor_id": "CR1"}
        body, status = view()[0].get_json(), 200
    assert body["allowed"] is True and body["reason"] is None and set(body["locked_fields"]) == set(update_requests.CHANGE_REQUEST_LOCKED_FIELDS)


# ---- required fields: the change request follows onboarding's rules, not a list of its own -------------------------------------------------

def test_an_individual_without_a_gstin_can_ask_for_a_change(customer, monkeypatch):
    monkeypatch.setattr(profile.vendors, "_validate_vendor_values", ONBOARDING_VALIDATION)
    monkeypatch.setattr(profile.sap_customers, "get", lambda vid, **k: {
        "vendor_id": "CR1", "stage": "active", "email": "a@b.co", "vendor_type": "Individual", "gstin": None, "aadhaar_no": "123412341234",
        "msme_status": "Not applicable", "cin": "ABCDE12345ABCDE12345A", "city": "Pune"})
    body, status = post({"city": "Mumbai"})
    assert status == 201 and customer and customer[0][3] == ["city"]


def test_an_organization_may_not_blank_its_gstin_even_before_the_lock_is_looked_at(customer, monkeypatch):
    monkeypatch.setattr(profile.vendors, "_validate_vendor_values", ONBOARDING_VALIDATION)
    monkeypatch.setattr(profile.sap_customers, "get", lambda vid, **k: {
        "vendor_id": "CR1", "stage": "active", "email": "a@b.co", "vendor_type": "Organization", "gstin": "29ABCDE1234F1Z5", "year_established": "2010",
        "msme_status": "Not applicable", "cin": "ABCDE12345ABCDE12345A", "city": "Pune"})
    body, status = post({"gstin": ""})
    assert status == 400 and "gstin" in body["error"].lower() and customer == []


# ---- the change request carries the customer's business partner ----------------------------------------------------------------------

def test_the_partner_comes_from_the_own_row_first_then_from_the_same_email_then_blank(monkeypatch):
    from portal.services import sap_customers
    asked = []
    monkeypatch.setattr(sap_customers, "partner_by_email", lambda email: asked.append(email) or "700000800")
    monkeypatch.setattr(sap_customers, "get", lambda vid, **k: {"vendor_id": vid, "email": "a@b.co", "business_partner": "700000111"})
    assert update_requests._business_partner("CR1") == "700000111" and asked == []          # its own partner: no second lookup
    monkeypatch.setattr(sap_customers, "get", lambda vid, **k: {"vendor_id": vid, "email": "a@b.co", "business_partner": None})
    assert update_requests._business_partner("CR1") == "700000800" and asked == ["a@b.co"]  # migrated row: the partner of the same e-mail
    monkeypatch.setattr(sap_customers, "partner_by_email", lambda email: None)
    assert update_requests._business_partner("CR1") == ""                                   # none anywhere: blank, the request still goes
    assert update_requests._business_partner("CR1", " 700000999 ") == "700000999"           # a caller's own value wins


def test_a_sap_failure_while_looking_for_the_partner_never_stops_the_request(monkeypatch):
    from portal.services import sap_customers

    def down(*a, **k):
        raise sap_client.SapError("SAP_UNREACHABLE", "x", 503)

    monkeypatch.setattr(sap_customers, "get", down)
    assert update_requests._business_partner("CR1") == ""
