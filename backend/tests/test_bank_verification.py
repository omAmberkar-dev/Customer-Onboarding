"""Bank-account verification through FS TPI (verification.py, service BANK) and the records-style Udyam answer."""
import json

import pytest

from portal.integrations import verification

BANK_URL = "https://tpi.test/api/v1/verify/bank-account"
UDYAM_URL = "https://tpi.test/api/v1/verify/udyam"
ACCOUNT = "50200012345678"
UDYAM = "UDYAM-MH-00-0000001"

RECORD = {
    "ifsc": "HDFC0000123", "account_number": ACCOUNT, "account_type": "CURRENT", "account_status": "ACTIVE",
    "account_holder_name": "Tarang Capital Holdings Pvt Ltd", "holder_pan": "AAKCT1234Q",
    "bank_name": "HDFC Bank Ltd", "branch_name": "Nariman Point, Mumbai",
}
UDYAM_RECORD = {"udyam_number": UDYAM, "registration_status": "ACTIVE", "enterprise_name": "Sunrise Engineering Works", "pan": "AAAAA1234A"}


CTX = {"ifsc": "HDFC0000123", "holder_name": "Tarang Capital Holdings Pvt Ltd"}


def bank_answer(**record):
    return (200, {"service": "bank_account", "verified": True, "message": "Bank account verified.", "found": True, "record_count": 1, "records": [{**RECORD, **record}]})


def udyam_answer(**record):
    return (200, {"service": "udyam", "verified": True, "message": "Udyam registration verified.", "found": True, "records": [{**UDYAM_RECORD, **record}]})


class Answer:
    def __init__(self, status, body):
        self.status_code, self._body = status, body

    def json(self):
        return self._body


@pytest.fixture
def endpoints(tmp_path, monkeypatch):
    path = tmp_path / "verification_endpoints.json"
    monkeypatch.setattr(verification, "ENDPOINTS_FILE", path)
    calls = []

    def configure(urls, answer):
        path.write_text(json.dumps(urls), encoding="utf-8")

        def post(url, json, timeout):
            calls.append((url, json))
            return Answer(*answer)
        monkeypatch.setattr(verification.requests, "post", post)
        return calls
    return configure


def test_not_configured_sends_nothing_and_blocks_nothing(endpoints):
    calls = endpoints({"PAN": "https://tpi.test/pan"}, bank_answer())
    assert "BANK" not in verification.available_services()
    body, status = verification.verify_for_form("BANK", ACCOUNT)
    assert status == 503 and body["configured"] is False and calls == []
    assert verification.enforce_on_submit({"bank_account_no": ACCOUNT}) is None and calls == []


def test_a_live_account_is_verified_and_only_its_digits_are_sent(endpoints):
    calls = endpoints({"BANK": BANK_URL}, bank_answer())
    assert "BANK" in verification.available_services()
    body, status = verification.verify_for_form("BANK", " 5020 0012 3456 78 ", **CTX)
    assert (status, body["verified"]) == (200, True)
    assert calls == [(BANK_URL, {"account_number": ACCOUNT})]


def test_nothing_of_the_banks_record_reaches_the_browser(endpoints):
    endpoints({"BANK": BANK_URL}, bank_answer())
    body, _ = verification.verify_for_form("BANK", ACCOUNT, ifsc="HDFC0000123", holder_name="Tarang Capital Holdings Pvt Ltd")
    assert set(body) == {"verified", "message"}
    assert "Tarang" not in json.dumps(body) and "AAKCT" not in json.dumps(body)


@pytest.mark.parametrize("value", ["12345", "123456789012345678", "ABCDEFGH"])
def test_a_badly_shaped_number_is_not_sent(endpoints, value):
    calls = endpoints({"BANK": BANK_URL}, bank_answer())
    body, status = verification.verify_for_form("BANK", value)
    assert status == 400 and calls == []


def test_an_inactive_account_is_not_verified(endpoints):
    endpoints({"BANK": BANK_URL}, bank_answer(account_status="CLOSED"))
    body, status = verification.verify_for_form("BANK", ACCOUNT)
    assert (status, body["verified"], body["message"]) == (200, False, "This bank account is not active.")


def test_a_record_for_another_number_is_not_verified(endpoints):
    endpoints({"BANK": BANK_URL}, bank_answer(account_number="99999999999"))
    body, _ = verification.verify_for_form("BANK", ACCOUNT)
    assert body["verified"] is False


def test_not_found_uses_tpis_message(endpoints):
    endpoints({"BANK": BANK_URL}, (200, {"verified": False, "found": False, "message": "No bank account found", "records": []}))
    body, _ = verification.verify_for_form("BANK", ACCOUNT)
    assert (body["verified"], body["message"]) == (False, "No bank account found")


def test_tpi_down_is_unavailable(endpoints):
    endpoints({"BANK": BANK_URL}, (502, {"error": "bad gateway"}))
    body, status = verification.verify_for_form("BANK", ACCOUNT)
    assert status == 503 and body["message"] == verification.UNAVAILABLE_MESSAGE


def test_the_ifsc_must_be_the_accounts(endpoints):
    endpoints({"BANK": BANK_URL}, bank_answer())
    body, _ = verification.verify_for_form("BANK", ACCOUNT, **{**CTX, "ifsc": "SBIN0001234"})
    assert (body["verified"], body["message"]) == (False, verification.BANK_IFSC_MISMATCH_MESSAGE)
    assert "HDFC" not in body["message"]


def test_the_pan_must_be_the_account_holders(endpoints):
    endpoints({"BANK": BANK_URL}, bank_answer())
    body, _ = verification.verify_for_form("BANK", ACCOUNT, pan="ABCDE1234F", **CTX)
    assert (body["verified"], body["message"]) == (False, verification.BANK_PAN_MISMATCH_MESSAGE)
    assert verification.verify_for_form("BANK", ACCOUNT, pan="aakct1234q", **CTX)[0]["verified"] is True


@pytest.mark.parametrize("entered", [
    "Tarang Capital Holdings Pvt Ltd", "TARANG CAPITAL HOLDINGS PRIVATE LIMITED", "M/s Tarang Capital Holdings Pvt. Ltd.",
    "Tarang Capital Holdings", "Tarang Capital",
])
def test_the_holder_name_may_be_written_as_banks_write_it(entered):
    assert verification.names_agree(entered, RECORD["account_holder_name"])


@pytest.mark.parametrize("entered", ["Sunrise Engineering Works", "Rahul Sharma"])
def test_another_holders_name_does_not_agree(entered):
    assert not verification.names_agree(entered, RECORD["account_holder_name"])


@pytest.mark.parametrize("blank", [{"ifsc": ""}, {"holder_name": ""}, {"ifsc": None, "holder_name": None}])
def test_without_the_ifsc_and_holder_name_nothing_is_verified(endpoints, blank):
    # Nothing to match against would let anyone verify any account number.
    endpoints({"BANK": BANK_URL}, bank_answer())
    body, _ = verification.verify_for_form("BANK", ACCOUNT, **{**CTX, **blank})
    assert (body["verified"], body["message"]) == (False, verification.BANK_INCOMPLETE_MESSAGE)


def test_the_holder_name_must_agree(endpoints):
    endpoints({"BANK": BANK_URL}, bank_answer())
    body, _ = verification.verify_for_form("BANK", ACCOUNT, ifsc="HDFC0000123", holder_name="Rahul Sharma")
    assert (body["verified"], body["message"]) == (False, verification.BANK_NAME_MISMATCH_MESSAGE)


FILLED = {"bank_account_no": ACCOUNT, "ifsc_code": "HDFC0000123", "account_holder_name": "Tarang Capital Holdings Pvt Ltd"}


def test_submit_with_no_account_number_is_never_held_up_by_it(endpoints):
    calls = endpoints({"BANK": BANK_URL}, bank_answer(account_status="CLOSED"))
    assert verification.enforce_on_submit({"bank_account_no": ""}) is None
    assert verification.enforce_on_submit({"bank_account_no": None, "ifsc_code": "", "account_holder_name": ""}) is None
    assert calls == []


def test_submit_checks_a_filled_account(endpoints):
    calls = endpoints({"BANK": BANK_URL}, bank_answer())
    assert verification.enforce_on_submit(FILLED) is None
    assert calls == [(BANK_URL, {"account_number": ACCOUNT})]


def test_submit_refuses_an_account_that_is_not_the_customers(endpoints):
    endpoints({"BANK": BANK_URL}, bank_answer())
    assert verification.enforce_on_submit({**FILLED, "account_holder_name": "Rahul Sharma"}) == (verification.BANK_NAME_MISMATCH_MESSAGE, 422)
    assert verification.enforce_on_submit({**FILLED, "ifsc_code": "SBIN0001234"}) == (verification.BANK_IFSC_MISMATCH_MESSAGE, 422)


def test_submit_refuses_an_account_without_its_ifsc_and_holder_name(endpoints):
    endpoints({"BANK": BANK_URL}, bank_answer())
    assert verification.enforce_on_submit({"bank_account_no": ACCOUNT}) == (verification.BANK_INCOMPLETE_MESSAGE, 422)


def test_submit_refuses_a_dead_account(endpoints):
    endpoints({"BANK": BANK_URL}, bank_answer(account_status="DORMANT"))
    assert verification.enforce_on_submit(FILLED) == ("This bank account is not active.", 422)


def test_submit_fails_closed_when_tpi_is_down(endpoints):
    endpoints({"BANK": BANK_URL}, (503, {}))
    assert verification.enforce_on_submit(FILLED) == (verification.UNAVAILABLE_MESSAGE, 503)


# ---- Udyam: the records-style answer ---------------------------------------------------------------------------------------

def test_udyam_records_answer_verifies(endpoints):
    calls = endpoints({"UDYAM": UDYAM_URL}, udyam_answer())
    body, status = verification.verify_for_form("UDYAM", UDYAM, pan="AAAAA1234A")
    assert (status, body["verified"]) == (200, True) and set(body) == {"verified", "message"}
    assert calls == [(UDYAM_URL, {"udyam_number": UDYAM})]


def test_udyam_inactive_registration_is_not_verified(endpoints):
    endpoints({"UDYAM": UDYAM_URL}, udyam_answer(registration_status="CANCELLED"))
    body, _ = verification.verify_for_form("UDYAM", UDYAM)
    assert (body["verified"], body["message"]) == (False, "This Udyam registration is not active.")


def test_udyam_pan_must_be_the_customers(endpoints):
    endpoints({"UDYAM": UDYAM_URL}, udyam_answer())
    body, _ = verification.verify_for_form("UDYAM", UDYAM, pan="ABCDE1234F")
    assert (body["verified"], body["message"]) == (False, verification.UDYAM_PAN_MISMATCH_MESSAGE)
    assert "AAAAA" not in body["message"]


def test_udyam_without_a_pan_in_the_form_still_verifies(endpoints):
    endpoints({"UDYAM": UDYAM_URL}, udyam_answer())
    assert verification.verify_for_form("UDYAM", UDYAM)[0]["verified"] is True


def test_submit_refuses_a_udyam_registered_to_another_pan(endpoints):
    # The PAN in the form is verified too (with the same stand-in answer); it is the Udyam record's PAN that disagrees.
    endpoints({"PAN": "https://tpi.test/pan", "UDYAM": UDYAM_URL}, udyam_answer())
    values = {"msme_status": "Registered", "udyam_number": UDYAM, "pan": "ABCDE1234F"}
    assert verification.enforce_on_submit(values) == (verification.UDYAM_PAN_MISMATCH_MESSAGE, 422)


# ---- a change request verifies only what the customer changed --------------------------------------------------------------

def test_services_changed_maps_fields_to_services():
    assert verification.services_changed(["city", "bank_name"]) == set()
    assert verification.services_changed(["aadhaar_no", "ifsc_code", "msme_status", "pan"]) == {"AADHAAR", "BANK", "UDYAM", "PAN"}


def test_nothing_changed_that_is_verified_means_no_call(endpoints):
    calls = endpoints({"PAN": "https://tpi.test/pan", "BANK": BANK_URL}, bank_answer(account_status="CLOSED"))
    values = {**FILLED, "pan": "ABCDE1234F", "gstin": "27ABCDE1234F1Z5"}
    assert verification.enforce_on_submit(values, only=set()) is None and calls == []


def test_only_the_changed_service_is_checked(endpoints):
    calls = endpoints({"PAN": "https://tpi.test/pan", "BANK": BANK_URL}, bank_answer(account_status="CLOSED"))
    values = {**FILLED, "pan": "ABCDE1234F"}
    assert verification.enforce_on_submit(values, only={"BANK"}) == ("This bank account is not active.", 422)
    assert [url for url, _ in calls] == [BANK_URL]


# ---- a lookup: the account number alone fills in the details, for the customer's own account only -----------------------------

OWN_PAN = "AAKCT1234Q"


def test_a_lookup_fills_in_the_details_of_the_customers_own_account(endpoints):
    calls = endpoints({"BANK": BANK_URL}, bank_answer())
    body, status = verification.verify_for_form("BANK", ACCOUNT, pan=OWN_PAN, lookup=True)
    assert status == 200 and body["verified"] is True
    assert body["fill"] == {"ifsc_code": "HDFC0000123", "account_holder_name": "Tarang Capital Holdings Pvt Ltd", "bank_name": "HDFC Bank Ltd",
                            "branch_name": "Nariman Point, Mumbai"}
    assert calls == [(BANK_URL, {"account_number": ACCOUNT})]
    assert OWN_PAN not in json.dumps(body), "the holder's PAN is never given back"


@pytest.mark.parametrize("pan", ["ABCDE1234F", "", None])
def test_another_customers_account_fills_in_nothing(endpoints, pan):
    endpoints({"BANK": BANK_URL}, bank_answer())
    body, _ = verification.verify_for_form("BANK", ACCOUNT, pan=pan, lookup=True)
    assert (body["verified"], body["message"]) == (False, verification.BANK_NOT_YOURS_MESSAGE) and "fill" not in body
    assert "Tarang" not in json.dumps(body) and "HDFC" not in json.dumps(body)


def test_a_record_without_a_pan_fills_in_nothing(endpoints):
    endpoints({"BANK": BANK_URL}, bank_answer(holder_pan=None))
    body, _ = verification.verify_for_form("BANK", ACCOUNT, pan=OWN_PAN, lookup=True)
    assert body["verified"] is False and "fill" not in body


def test_a_lookup_still_refuses_a_dead_account(endpoints):
    endpoints({"BANK": BANK_URL}, bank_answer(account_status="CLOSED"))
    body, _ = verification.verify_for_form("BANK", ACCOUNT, pan=OWN_PAN, lookup=True)
    assert (body["verified"], body["message"]) == (False, "This bank account is not active.")


def test_with_the_ifsc_and_holder_name_typed_the_account_is_matched_not_looked_up(endpoints):
    endpoints({"BANK": BANK_URL}, bank_answer())
    body, _ = verification.verify_for_form("BANK", ACCOUNT, pan=OWN_PAN, lookup=True, **CTX)
    assert body["verified"] is True and "fill" not in body
    body, _ = verification.verify_for_form("BANK", ACCOUNT, pan=OWN_PAN, lookup=True, **{**CTX, "ifsc": "SBIN0001234"})
    assert (body["verified"], body["message"]) == (False, verification.BANK_IFSC_MISMATCH_MESSAGE)


def test_without_lookup_the_form_still_needs_the_ifsc_and_holder_name(endpoints):
    # The onboarding form's own Verify never fills in: it is not given the customer's PAN by the server.
    endpoints({"BANK": BANK_URL}, bank_answer())
    body, _ = verification.verify_for_form("BANK", ACCOUNT, pan=OWN_PAN)
    assert (body["verified"], body["message"]) == (False, verification.BANK_INCOMPLETE_MESSAGE)
