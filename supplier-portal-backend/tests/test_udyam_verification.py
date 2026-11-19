"""Udyam verification through FS TPI (verification.py, service UDYAM): optional until its URL is configured."""
import json

import pytest

from portal.integrations import verification

URL = "https://tpi.test/api/udyam/verify"
NUMBER = "UDYAM-MH-26-0012345"


class Answer:
    def __init__(self, status, body):
        self.status_code, self._body = status, body

    def json(self):
        return self._body


@pytest.fixture
def endpoints(tmp_path, monkeypatch):
    """Writes verification_endpoints.json with the given services, and records what FS TPI is sent."""
    path = tmp_path / "verification_endpoints.json"
    monkeypatch.setattr(verification, "ENDPOINTS_FILE", path)
    calls = []

    def configure(urls, answer=None):
        path.write_text(json.dumps(urls), encoding="utf-8")

        def post(url, json, timeout):
            calls.append((url, json))
            return Answer(*(answer or (200, {"verified": True, "message": "", "data": {}})))
        monkeypatch.setattr(verification.requests, "post", post)
        return calls
    return configure


def test_not_configured_says_so_and_sends_nothing(endpoints):
    calls = endpoints({"PAN": "https://tpi.test/pan"})
    assert verification.available_services() == ["PAN", "GSTIN", "AADHAAR"]
    body, status = verification.verify_for_form("UDYAM", NUMBER)
    assert status == 503 and body["verified"] is False and body["configured"] is False
    assert "not available yet" in body["message"]
    assert calls == []


def test_configured_sends_the_normalised_number(endpoints):
    calls = endpoints({"UDYAM": URL})
    assert "UDYAM" in verification.available_services()
    body, status = verification.verify_for_form("UDYAM", " udyam-mh-26-0012345 ")
    assert (status, body["verified"]) == (200, True)
    assert calls == [(URL, {"udyam_number": NUMBER})]


def test_no_record_is_not_verified_with_tpis_message(endpoints):
    endpoints({"UDYAM": URL}, (200, {"verified": False, "message": "No active record found for this Udyam number"}))
    body, status = verification.verify_for_form("UDYAM", NUMBER)
    assert (status, body["verified"], body["message"]) == (200, False, "No active record found for this Udyam number")


@pytest.mark.parametrize("value", ["UDYAM-MH-26-123", "MH-26-0012345", "UDYAM-M1-26-0012345"])
def test_badly_formed_number_is_not_sent(endpoints, value):
    calls = endpoints({"UDYAM": URL})
    body, status = verification.verify_for_form("UDYAM", value)
    assert status == 400 and "UDYAM-XX-00-0000000" in body["message"] and calls == []


def test_tpi_down_is_unavailable(endpoints):
    endpoints({"UDYAM": URL}, (502, {"error": "bad gateway"}))
    body, status = verification.verify_for_form("UDYAM", NUMBER)
    assert status == 503 and body["message"] == verification.UNAVAILABLE_MESSAGE


MSME = {"msme_status": "Registered", "udyam_number": NUMBER}


def test_submit_checks_a_registered_msmes_udyam_once_configured(endpoints):
    calls = endpoints({"UDYAM": URL}, (200, {"verified": False, "message": "Udyam number not found"}))
    assert verification.enforce_on_submit(MSME) == ("Udyam number not found", 422)
    assert calls == [(URL, {"udyam_number": NUMBER})]


def test_submit_is_not_blocked_while_udyam_is_not_configured(endpoints):
    calls = endpoints({})
    assert verification.enforce_on_submit(MSME) is None and calls == []


def test_submit_ignores_udyam_unless_registered(endpoints):
    calls = endpoints({"UDYAM": URL})
    assert verification.enforce_on_submit({**MSME, "msme_status": "Not registered"}) is None and calls == []
