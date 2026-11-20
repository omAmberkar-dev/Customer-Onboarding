"""The Demat and Bank details are optional when a customer is onboarded (2026-11-20): LAS asks for the Demat details before a sanction and
the Bank details before a drawdown. Through the real submit on the lifecycle's throwaway SQLite database:

- a submit with every Demat and Bank field empty (missing or blank) succeeds;
- a value that IS filled in must still be well formed: Demat ID 8-16 letters or digits, DP ID 8, BO ID 16, depository CDSL or NSDL,
  account number 6-17 digits, IFSC like HDFC0001234.
"""
import pytest

from test_application_lifecycle import DETAILS, life, submit  # noqa: F401 - `life` is the fixture
from test_onboarding_las_rules import signed_in  # noqa: F401
from test_onboarding_las_rules import no_birth_date_column  # noqa: F401 - autouse there, needed here too

DEMAT = ("demat_id", "dp_id", "bo_id", "depository")
BANK = ("account_holder_name", "bank_name", "branch_name", "bank_account_no", "ifsc_code")


@pytest.mark.parametrize("empty", [None, ""], ids=["missing", "blank"])
def test_a_submit_with_every_demat_and_bank_field_empty_succeeds(life, empty):
    vid, headers = signed_in(life, f"optional-{'x' if empty is None else 'y'}@example.test")
    r = submit(life, headers, **{field: empty for field in (*DEMAT, *BANK)})
    assert r.status_code == 200, r.get_json()
    row = life.one("SELECT * FROM vendor WHERE vendor_id = ?", (vid,))
    assert not any(row.get(field) for field in (*DEMAT, *BANK))


def test_only_the_bank_or_only_the_demat_details_may_be_given(life):
    _, headers = signed_in(life, "partial@example.test")
    assert submit(life, headers, **{field: None for field in DEMAT}).status_code == 200
    _, headers = signed_in(life, "partial2@example.test")
    assert submit(life, headers, **{field: None for field in BANK}).status_code == 200


@pytest.mark.parametrize("changes, said", [
    ({"ifsc_code": "123"}, "ifsc_code must be a valid IFSC"),
    ({"ifsc_code": "HDFC1001234"}, "ifsc_code must be a valid IFSC"),  # the fifth character is always 0
    ({"bank_account_no": "12345"}, "bank_account_no must be 6 to 17 digits"),
    ({"bank_account_no": "1" * 18}, "bank_account_no must be 6 to 17 digits"),
    ({"bank_account_no": "12345A7890"}, "bank_account_no must be 6 to 17 digits"),
    ({"demat_id": "1234567"}, "Enter a valid Demat ID"),
    ({"dp_id": "ABC"}, "Enter a valid DP ID"),
    ({"bo_id": "123"}, "Enter a valid BO ID"),
    ({"depository": "BSE"}, "depository must be CDSL or NSDL"),
])
def test_a_filled_in_value_must_still_be_well_formed(life, changes, said):
    _, headers = signed_in(life, "malformed@example.test")
    r = submit(life, headers, **changes)
    assert r.status_code == 400 and said in r.get_json()["error"], r.get_json()


@pytest.mark.parametrize("changes", [{"bank_account_no": "123456"}, {"bank_account_no": "1" * 17}, {"ifsc_code": "HDFC0001234"},
                                     {"demat_id": "12345678"}, {"dp_id": "IN300214"}, {"bo_id": "1208160012345678", "depository": "NSDL"}])
def test_the_edges_of_the_rules_are_accepted(life, changes):
    _, headers = signed_in(life, "edges@example.test")
    assert submit(life, headers, **changes).status_code == 200
