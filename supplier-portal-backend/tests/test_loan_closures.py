"""Sanction closure (loan_closures.py): the customer's request is shape-checked before it goes to LAS, and LAS's statuses are
read as two-digit codes. The routes themselves follow drawdowns.py (LAS called server to server, its words passed through)."""
import pytest

from portal.api import loan_closures


def test_a_request_needs_a_sanction_and_a_reason():
    assert loan_closures.validate({"sanctionId": "9990-10000255", "remarks": "  Loan  repaid in full "}) == {
        "sanctionId": "9990-10000255", "remarks": "Loan repaid in full"}
    assert loan_closures.validate({"sanctionId": "9990-10000255", "sanctionNo": "100134", "remarks": "Repaid"})["sanctionNo"] == "100134"


@pytest.mark.parametrize("data, words", [
    ({}, "Choose the sanction"),
    ({"sanctionId": "has spaces", "remarks": "abc"}, "Choose the sanction"),
    ({"sanctionId": "9990-1", "remarks": ""}, "why you want to close"),
    ({"sanctionId": "9990-1", "remarks": "ab"}, "why you want to close"),
    ({"sanctionId": "9990-1", "remarks": "x" * (loan_closures.MAX_REMARKS + 1)}, "characters or fewer"),
])
def test_a_request_that_cannot_be_accepted_says_why(data, words):
    with pytest.raises(loan_closures.Invalid, match=words):
        loan_closures.validate(data)


def test_las_statuses_are_read_as_two_digit_codes_with_words():
    assert loan_closures._closure({"status": "1"}) == {"status": "01", "statusText": "Pending Approval"}
    assert loan_closures._closure({"status": 5})["statusText"] == "Completed"
    assert loan_closures._closure({"status": "03"})["statusText"] == "Rejected"
    assert loan_closures._closure({"status": "04"})["statusText"] == "Under Review"
    # A status the portal does not know keeps LAS's own words.
    assert loan_closures._closure({"status": "99", "statusText": "On hold"})["statusText"] == "On hold"
