"""Key individuals: the role per legal entity type, save validation with the guide's exact messages, the signed attestation, persistence
semantics (whole list, Aadhaar kept by PAN, verified only for the same PAN) and the completion gate (guide A1-A4, B2-B4, B9)."""
from datetime import datetime, timedelta, timezone

import pytest

from portal.services import key_individuals as ki

PAN_A, PAN_B = "ABCPD1234E", "BCDEF2345G"
NOW = datetime(2026, 11, 24, 10, 0, 0, tzinfo=timezone.utc)


def person(pan=PAN_A, **extra):
    return {"pan": pan, "name": "Asha Rao", "mobile": "+919876543210",
            "address": {"addressLine1": "1 MG Road", "city": "Pune", "state": "Maharashtra", "pinCode": "411001"}, **extra}


# ---- A1 / B2: the role per entity type ----------------------------------------------------------------------------------------

@pytest.mark.parametrize("entity, role", [
    ("Partnership", "Partner"), ("LLP", "Partner"), ("limited liability partnership", "Partner"), ("  LLP ", "Partner"),
    ("Private limited company", "Director"), ("private limited", "Director"), ("PUBLIC LIMITED COMPANY", "Director"),
    ("HUF", "Co-Parcener"), ("hindu undivided family", "Co-Parcener"), ("Trust", "Trustee"),
])
def test_the_role_follows_the_entity_type_in_any_accepted_spelling(entity, role):
    assert ki.role_of(entity)[0] == role


@pytest.mark.parametrize("entity", ["Individual", "Sole proprietorship", "Proprietorship", "Other", "", None, "Cooperative"])
def test_individuals_proprietorships_and_other_types_have_no_key_individuals(entity):
    assert ki.role_of(entity) is None
    assert ki.validate(entity, [person()]) == ([], None)  # a list sent anyway is forced to empty


def test_entity_types_are_listed_in_the_spelling_of_the_list():
    assert ki.entity_type_of("pvt ltd") == "Private limited company"
    assert ki.entity_type_of("proprietorship") == "Sole proprietorship"
    assert ki.entity_type_of("nonsense") == ""


# ---- B3: validation on save ---------------------------------------------------------------------------------------------------

def test_a_valid_list_is_tidied():
    rows, error = ki.validate("Partnership", [person(pan="abcpd1234e", aadhaar="1234 1234 1234", mobile="98765 43210")])
    assert error is None
    assert rows[0]["pan"] == PAN_A and rows[0]["aadhaar"] == "XXXX XXXX 1234" and rows[0]["mobile"] == "+919876543210"
    assert rows[0]["address_line1"] == "1 MG Road" and rows[0]["pin_code"] == "411001"


@pytest.mark.parametrize("payload, message", [
    ("nope", "Key individuals must be a list"),
    ([person()] * 21, "At most 20 partners can be added"),
    (["x"], "Partner 1 is not valid"),
    ([person(pan="ABC")], "Partner 1: PAN must contain 5 letters, 4 digits and 1 letter"),
    ([person(), person()], "Partner 2: this PAN is already entered for Partner 1"),
    ([person(name="Al")], "Partner 1: name must have at least 3 characters"),
    ([person(aadhaar="12345")], "Partner 1: Aadhaar must be 12 digits"),
    ([person(mobile="1234567890")], "Partner 1: a valid 10-digit mobile number is required"),
    ([person(address={"pinCode": "41100"})], "Partner 1: pin code must be 6 digits"),
])
def test_each_rule_gives_its_exact_message(payload, message):
    assert ki.validate("Partnership", payload)[1] == message


def test_the_role_wording_is_used_in_messages_and_the_first_violation_wins():
    assert ki.validate("HUF", [person(), person(PAN_B, name="Al"), person(pan="bad")])[1] == "Co-Parcener 2: name must have at least 3 characters"
    assert ki.validate("Trust", [person()] * 21)[1] == "At most 20 trustees can be added"


def test_a_draft_row_with_nothing_entered_saves():
    rows, error = ki.validate("Private limited company", [{}, {"pan": PAN_A}])
    assert error is None and len(rows) == 2 and rows[0]["pan"] == ""


def test_aadhaar_mask_round_trips_and_an_empty_one_clears():
    assert ki.validate("Partnership", [person(aadhaar="XXXX XXXX 1234")])[0][0]["aadhaar"] == "XXXX XXXX 1234"
    assert ki.validate("Partnership", [person(aadhaar="")])[0][0]["aadhaar"] == ""
    assert "aadhaar" not in ki.validate("Partnership", [person()])[0][0]  # left out: not set here


@pytest.mark.parametrize("sent, stored", [("+91 98765-43210", "+919876543210"), ("919876543210", "+919876543210"), ("9876543210", "+919876543210")])
def test_the_mobile_is_normalised(sent, stored):
    assert ki.normalise_mobile(sent) == stored


# ---- B4: the attestation ------------------------------------------------------------------------------------------------------

def test_a_genuine_attestation_for_the_pan_verifies_it():
    proof = ki.issue_attestation(ki.CHECK_PAN, PAN_A, "verified", "ki-0", now=NOW)
    assert ki.verified_by(proof, PAN_A, now=NOW + timedelta(minutes=5)) == NOW


@pytest.mark.parametrize("proof_for, asked_for, check, status", [
    (PAN_B, PAN_A, ki.CHECK_PAN, "verified"),       # an attestation for another PAN
    (PAN_A, PAN_A, "GSTIN", "verified"),            # the wrong check
    (PAN_A, PAN_A, ki.CHECK_PAN, "not_verified"),   # not verified
])
def test_an_attestation_that_does_not_prove_this_pan_is_refused(proof_for, asked_for, check, status):
    assert ki.verified_by(ki.issue_attestation(check, proof_for, status, now=NOW), asked_for, now=NOW) is None


def test_a_forged_a_tampered_and_an_old_attestation_are_refused():
    proof = ki.issue_attestation(ki.CHECK_PAN, PAN_A, "verified", now=NOW)
    payload, _ = proof.split(".")
    assert ki.verified_by(payload + ".AAAA", PAN_A, now=NOW) is None
    assert ki.verified_by("garbage", PAN_A, now=NOW) is None and ki.verified_by(None, PAN_A, now=NOW) is None
    assert ki.verified_by(proof, PAN_A, now=NOW + timedelta(hours=25)) is None


def test_a_verified_flag_sent_by_the_browser_is_ignored():
    rows, _ = ki.validate("Partnership", [person(panVerified=True, pan_verified=1, verified=True)])
    assert ki.merge_with_stored(rows, [])[0]["pan_verified"] == 0


# ---- B3 semantics: merge with what is stored ----------------------------------------------------------------------------------

def stored_row(pan=PAN_A, verified=1, **extra):
    return {"pan": pan, "name": "Asha Rao", "aadhaar": "XXXX XXXX 9999", "pan_verified": verified, "pan_verified_at": NOW if verified else None, **extra}


def test_an_attestation_marks_the_row_verified_with_the_time_from_the_proof():
    rows, _ = ki.validate("Partnership", [person(attestation=ki.issue_attestation(ki.CHECK_PAN, PAN_A, now=NOW))])
    kept = ki.merge_with_stored(rows, [], now=NOW + timedelta(minutes=1))
    assert kept[0]["pan_verified"] == 1 and kept[0]["pan_verified_at"] == NOW and "attestation" not in kept[0]


def test_the_same_pan_stays_verified_without_a_new_proof_and_a_changed_pan_loses_it():
    rows, _ = ki.validate("Partnership", [person(PAN_A), person(PAN_B)])
    kept = ki.merge_with_stored(rows, [stored_row(PAN_A)])
    assert [r["pan_verified"] for r in kept] == [1, 0] and kept[0]["pan_verified_at"] == NOW
    changed, _ = ki.validate("Partnership", [person(PAN_B)])
    assert ki.merge_with_stored(changed, [stored_row(PAN_A)])[0]["pan_verified"] == 0


def test_aadhaar_is_kept_when_the_row_omits_it_and_cleared_when_empty():
    omitted, _ = ki.validate("Partnership", [person()])
    assert ki.merge_with_stored(omitted, [stored_row()])[0]["aadhaar"] == "XXXX XXXX 9999"
    cleared, _ = ki.validate("Partnership", [person(aadhaar="")])
    assert ki.merge_with_stored(cleared, [stored_row()])[0]["aadhaar"] == ""
    other_pan, _ = ki.validate("Partnership", [person(PAN_B)])
    assert ki.merge_with_stored(other_pan, [stored_row()])[0]["aadhaar"] == ""  # only the same PAN's Aadhaar is kept


def test_rows_keep_the_order_entered_and_count_from_one():
    rows, _ = ki.validate("Partnership", [person(PAN_B), person(PAN_A)])
    assert [(r["row_no"], r["pan"]) for r in ki.merge_with_stored(rows, [])] == [(1, PAN_B), (2, PAN_A)]


# ---- The completion gate ------------------------------------------------------------------------------------------------------

def complete(pan=PAN_A, verified=1):
    return {"pan": pan, "name": "Asha Rao", "mobile": "+919876543210", "address_line1": "1 MG Road", "city": "Pune", "state": "MH",
            "pin_code": "411001", "pan_verified": verified}


def test_no_requirement_for_an_entity_type_without_key_individuals():
    assert ki.requirements("Individual", []) == [] and ki.requirements("Sole proprietorship", []) == []


def test_at_least_one_is_required_with_the_roles_wording():
    assert ki.requirements("Private limited company", []) == ["At least one Director is required"]
    assert ki.requirements("HUF", []) == ["At least one Co-Parcener is required"]


def test_each_empty_required_field_and_an_unverified_pan_is_a_sentence():
    assert ki.requirements("Partnership", [{"pan": "", "pan_verified": 0}]) == [
        "Partner 1: PAN", "Partner 1: Name", "Partner 1: Mobile Number", "Partner 1: Address Line 1", "Partner 1: City", "Partner 1: State", "Partner 1: Pin Code"]
    assert ki.requirements("Partnership", [complete(), complete(PAN_B, verified=0)]) == ["Partner 2: PAN is not verified"]


def test_a_complete_verified_list_with_nothing_optional_filled_is_done():
    assert ki.requirements("LLP", [complete()]) == []  # Aadhaar, address lines 2 and 3 and district are optional


def test_a_customer_that_arrived_from_las_is_exempt_through_the_one_switch(monkeypatch):
    assert ki.requirements("Partnership", [], source="las") == []
    assert ki.requirements("Partnership", [], source="self_service") == ["At least one Partner is required"]
    monkeypatch.setattr(ki, "EXEMPT_LAS_ARRIVALS", False)
    assert ki.requirements("Partnership", [], source="las") == ["At least one Partner is required"]


def test_the_api_shape_has_the_masked_aadhaar_the_address_block_and_no_attestation():
    shaped = ki.to_api([{**complete(), "aadhaar": "XXXX XXXX 1234", "address_line1": "1 MG Road", "pan_verified_at": NOW}])[0]
    assert shaped["aadhaar"] == "XXXX XXXX 1234" and shaped["address"]["addressLine1"] == "1 MG Road" and shaped["panVerified"] is True
    assert shaped["panVerifiedAt"].startswith("2026-11-24") and "attestation" not in shaped


def test_to_las_shape_for_las_pull():
    rows = [{"pan": "ABCDE1234F", "name": "A", "mobile": "+919876543210", "address_line1": "x", "city": "Pune", "pin_code": "411001",
             "pan_verified": 1, "pan_verified_at": "2026-11-24T10:00:00", "aadhaar": "XXXX XXXX 1234"},
            {"pan": "ABCDE1235G", "name": "B"}]
    out = ki.to_las(rows)
    assert out[0]["pan_verified"] is True and out[0]["aadhaar_masked"] == "XXXX XXXX 1234"
    assert out[0]["address"]["address_line_1"] == "x" and out[0]["address"]["pin_code"] == "411001"
    assert "pan_verified" not in out[1] and "aadhaar_masked" not in out[1]
