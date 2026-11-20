"""LAS refusing a sanction or a drawdown request because the customer's Demat or Bank details are missing (2026-11-20).

LAS answers HTTP 409 {"error": "<plain text>", "details": {"code": "CUSTOMER_DETAILS_MISSING", "kind": "demat" | "bank", "partner",
"missing": [{"key", "label"}]}}. The portal passes it on to the customer, for the sanction (POST /vendors/me/las-sanctions and
/vendors/me/loan-applications) and for the drawdown request (POST and the resubmit PUT): LAS's own text plus a line saying the
relationship manager can complete the details, with the kind and the missing fields so the screen can point to the right section.
It is not retried, not audited as a submission and not logged as a failure; the SAP partner number is not passed on.
"""
import logging

import pytest

from portal.services import las_refusals
from test_drawdowns import FakeResponse, REQUEST, audits, client, customer, las_api, sends, signed_customer  # noqa: F401 - fixtures

DEMAT_SAID = "Demat details must be entered before a sanction is created: DP ID and BO ID are missing from the customer's record."
BANK_SAID = "Bank details must be entered before a drawdown is requested: Account No and IFSC are missing from the customer's record."
DEMAT = {"error": DEMAT_SAID, "details": {"code": "CUSTOMER_DETAILS_MISSING", "kind": "demat", "partner": "1000123",
                                          "missing": [{"key": "dp_id", "label": "DP ID"}, {"key": "bo_id", "label": "BO ID"}]}}
BANK = {"error": BANK_SAID, "details": {"code": "CUSTOMER_DETAILS_MISSING", "kind": "bank", "partner": "1000123",
                                        "missing": [{"key": "bank_account_no", "label": "Account No"}, {"key": "ifsc_code", "label": "IFSC"}]}}


def answer(said, kind, missing):
    return {"error": f"{said} {las_refusals.RM_HINT}", "details": {"code": "CUSTOMER_DETAILS_MISSING", "kind": kind, "missing": missing}}


def test_the_message_says_the_relationship_manager_can_complete_the_details():
    assert las_refusals.RM_HINT.startswith("Your relationship manager can also complete")
    assert las_refusals.details_missing(DEMAT)["error"] == f"{DEMAT_SAID} {las_refusals.RM_HINT}"


@pytest.mark.parametrize("body", [None, "text", {}, {"error": "x"}, {"error": "x", "details": "y"}, {"error": "x", "details": {"code": "OTHER"}}])
def test_any_other_409_is_not_this_refusal(body):
    assert las_refusals.details_missing(body) is None


def test_a_refusal_without_words_still_reads_plainly():
    said = las_refusals.details_missing({"details": {"code": "CUSTOMER_DETAILS_MISSING", "kind": "demat"}})
    assert "missing" in said["error"] and said["error"].endswith(las_refusals.RM_HINT) and said["details"]["missing"] == []


# --- the drawdown request ---------------------------------------------------------------------------------------------------

def test_the_drawdown_409_reaches_the_customer_with_its_text(client, las_api, caplog):
    las_api.post = FakeResponse(409, BANK)
    with caplog.at_level(logging.INFO):
        r = client.post("/vendors/me/drawdowns", json=REQUEST, headers=customer(84))
    expected = answer(BANK_SAID, "bank", [{"key": "bank_account_no", "label": "Account No"}, {"key": "ifsc_code", "label": "IFSC"}])
    assert (r.status_code, r.get_json()) == (409, expected)
    assert "1000123" not in r.get_data(as_text=True)  # the SAP partner number stays with the portal
    assert len(sends(las_api)) == 1, "never retried"
    assert audits(client) == []
    assert not [rec for rec in caplog.records if rec.levelno >= logging.WARNING], "a refusal is not a failure"


def test_the_resubmit_409_reaches_the_customer_with_its_text(client, las_api):
    las_api.put = FakeResponse(409, BANK)
    r = client.put("/vendors/me/drawdowns/REQ-7", json=REQUEST, headers=customer(84))
    assert r.status_code == 409 and r.get_json()["error"] == f"{BANK_SAID} {las_refusals.RM_HINT}"
    assert r.get_json()["details"]["kind"] == "bank" and len(sends(las_api)) == 1 and audits(client) == []


def test_a_409_of_any_other_kind_keeps_its_words(client, las_api):
    las_api.post = FakeResponse(409, {"error": "A Term Loan permits one drawdown, and this sanction already has one."})
    r = client.post("/vendors/me/drawdowns", json=REQUEST, headers=customer(84))
    assert (r.status_code, r.get_json()) == (409, {"error": "A Term Loan permits one drawdown, and this sanction already has one."})


# --- the sanction -----------------------------------------------------------------------------------------------------------

def test_the_sanction_409_reaches_the_customer_with_its_text(client, las_api, caplog):
    las_api.post = FakeResponse(409, DEMAT)
    with caplog.at_level(logging.INFO):
        r = client.post("/vendors/me/las-sanctions", json={"body": {"proposalAmount": "1000000"}}, headers=customer(84))
    expected = answer(DEMAT_SAID, "demat", [{"key": "dp_id", "label": "DP ID"}, {"key": "bo_id", "label": "BO ID"}])
    assert (r.status_code, r.get_json()) == (409, expected)
    [send] = sends(las_api)
    assert send["url"] == "http://las.test/api/customer-portal/sanctions" and send["json"]["portalId"] == "84"
    assert not [rec for rec in caplog.records if rec.levelno >= logging.WARNING]


# The loan-application route (POST /vendors/me/loan-applications) is covered in test_portal_las_sync.py
# (test_a_409_for_missing_demat_details_reaches_the_customer).
