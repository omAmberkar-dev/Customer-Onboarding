"""The document checklist by holder (guide A7, B5, B6 and the appendix): group order and ids per entity type, separate versus own signatory, a legacy
un-held file filling the signatory kit, one PAN card never satisfying two people, any-of-N, coverage, conditional documents and `missingSlots`;
the upload's holder rule; and the audit_log store of the people and the entity type (decision B: no portal table)."""
import json

import pytest

from portal.services import document_checklist as dc
from portal.services import key_individuals as ki

PAN_A, PAN_B = "ABCPD1234E", "BCDEF2345G"


def org(entity, **extra):
    return {"vendor_type": "Organization", "legal_entity_type": entity, **extra}


def docs(*pairs):
    return [{"type": t, "holder": h} for t, h in pairs]


def people(*pans):
    return [{"pan": p} for p in pans]


def ids(result):
    return [(g["id"], g["kind"]) for g in result["groups"]]


# ---- Group order and ids -----------------------------------------------------------------------------------------------------

def test_a_company_has_its_own_group_one_per_director_the_signatory_banking_and_field_investigation_in_that_order():
    result = dc.checklist(org("Private limited company"), people(PAN_A, PAN_B), [])
    assert ids(result) == [("entity", "base"), (f"ki:{PAN_A}", "keyIndividuals"), (f"ki:{PAN_B}", "keyIndividuals"), ("signatory", "signatory"),
                           ("banking", "banking"), ("fieldInvestigation", "fieldInvestigation")]
    assert [g["title"] for g in result["groups"]] == ["Company Documents", "Director 1 KYC", "Director 2 KYC", "Authorised Signatory KYC",
                                                      "Banking and Tax", "Field Investigation"]
    assert [g["holder"] for g in result["groups"]] == ["", f"ki:{PAN_A}", f"ki:{PAN_B}", "signatory", "", ""]


def test_only_rows_with_a_pan_get_a_group():
    result = dc.checklist(org("Partnership"), [{"pan": PAN_A}, {"pan": ""}], [])
    assert [g["id"] for g in result["groups"] if g["kind"] == "keyIndividuals"] == [f"ki:{PAN_A}"]


def test_an_individual_and_a_sole_proprietor_are_their_own_signatory_with_one_kit():
    individual = dc.checklist({"vendor_type": "Individual"}, [], [])
    assert ids(individual) == [("individual", "signatory"), ("banking", "banking")]
    assert individual["groups"][0]["holder"] == ""
    proprietor = dc.checklist(org("Sole proprietorship"), [], [])
    assert ids(proprietor) == [("entity", "base"), ("individual", "signatory"), ("banking", "banking"), ("fieldInvestigation", "fieldInvestigation")]


def test_an_unmapped_or_unset_entity_type_says_so_and_lists_only_the_signatory_kit():
    for entity in ("", "Other", "Cooperative"):
        result = dc.checklist(org(entity), people(PAN_A), [])
        assert [g["kind"] for g in result["groups"]] == ["signatory", "banking", "fieldInvestigation"]
        assert result["notes"] == [dc.NOT_MAPPED]
    assert dc.checklist(org("Partnership"), [], [])["notes"] == []


def test_the_role_wording_titles_the_kits():
    assert dc.checklist(org("HUF"), people(PAN_A), [])["groups"][1]["title"] == "Co-Parcener 1 KYC"
    assert dc.checklist(org("Trust"), people(PAN_A), [])["groups"][1]["title"] == "Trustee 1 KYC"
    assert dc.checklist(org("LLP"), people(PAN_A), [])["role"] == {"singular": "Partner", "plural": "Partners"}


# ---- The entity's documents, and conditions ------------------------------------------------------------------------------------

def test_each_entity_type_asks_for_its_own_documents():
    def types(entity):
        return dc.checklist(org(entity, registration_number="R1"), [], [])["groups"][0]["types"]
    assert types("Partnership") == ["pan", "partnership_deed", "registration_certificate", "authority_letter"]
    assert types("LLP") == ["pan", "partnership_deed", "registration_certificate", "authority_letter", "llp_resolution"]
    assert types("Public limited company") == ["pan", "memorandum_articles", "cin", "board_resolution"]
    assert types("HUF") == ["pan", "huf_declaration", "huf_ca_letter", "huf_authorisation_letter", "huf_bank_statement"]
    assert types("Trust") == ["pan", "trust_deed", "registration_certificate", "trust_resolution"]


def test_the_registration_certificate_is_asked_of_a_partnership_only_when_it_is_registered():
    assert "registration_certificate" not in dc.checklist(org("Partnership"), [], [])["groups"][0]["types"]
    assert "registration_certificate" in dc.checklist(org("Partnership", registration_number="R1"), [], [])["groups"][0]["types"]


def test_the_gst_certificate_is_asked_in_banking_only_when_gst_registered():
    banking = lambda v: dc.checklist(v, [], [])["groups"][-2]["types"]  # noqa: E731
    assert banking(org("Trust")) == ["bank"]
    assert banking(org("Trust", gstin="27ABCDE1234F1Z5")) == ["bank", "gstin"]


# ---- Counting ----------------------------------------------------------------------------------------------------------------

def test_a_pan_card_for_one_director_does_not_satisfy_another():
    result = dc.checklist(org("Partnership"), people(PAN_A, PAN_B), docs(("pan", f"ki:{PAN_A}"), ("aadhaar", f"ki:{PAN_A}")))
    first, second = [g for g in result["groups"] if g["kind"] == "keyIndividuals"]
    assert first["mandatoryPresent"] is True and second["mandatoryPresent"] is False
    assert any(s["groupId"] == f"ki:{PAN_B}" and s["type"] == "pan" for s in result["missingSlots"])


def test_a_passport_covers_id_address_and_signature_an_aadhaar_covers_id_and_address_only_and_a_voter_id_never_the_signature():
    def attributes(*held):
        result = dc.checklist({"vendor_type": "Individual"}, [], docs(("pan", ""), *[(t, "") for t in held]))
        return {a["id"]: a["satisfiedBy"] for a in result["groups"][0]["attributes"]}
    assert attributes("passport") == {"id_proof": "passport", "address_proof": "passport", "signature": "pan"}
    assert attributes("aadhaar") == {"id_proof": "aadhaar", "address_proof": "aadhaar", "signature": "pan"}
    without_pan = dc.checklist({"vendor_type": "Individual"}, [], docs(("voter_id", "")))
    attributes_no_pan = {a["id"]: a["satisfiedBy"] for a in without_pan["groups"][0]["attributes"]}
    assert attributes_no_pan["signature"] is None and attributes_no_pan["id_proof"] == "voter_id"


def test_a_kit_is_satisfied_by_a_pan_card_and_one_document_for_each_attribute():
    result = dc.checklist({"vendor_type": "Individual"}, [], docs(("pan", ""), ("passport", "")))
    assert result["groups"][0]["satisfied"] is True
    assert result["missing"] == ["Bank account proof"]


def test_any_two_of_three_registrations_for_a_sole_proprietorship():
    one = dc.checklist(org("Sole proprietorship"), [], docs(("gstin", "")))
    assert one["groups"][0]["satisfied"] is False
    assert [s["label"] for s in one["missingSlots"] if s["groupId"] == "entity"] == ["Any 1 more of: Udyam MSME certificate, Shop and establishment licence"]
    two = dc.checklist(org("Sole proprietorship"), [], docs(("gstin", ""), ("udyam_certificate", "")))
    assert two["groups"][0]["satisfied"] is True


def test_one_gst_certificate_answers_both_the_registrations_and_the_tax_list():
    result = dc.checklist(org("Sole proprietorship", gstin="27ABCDE1234F1Z5"), [], docs(("gstin", ""), ("udyam_certificate", ""), ("bank", "")))
    assert result["groups"][0]["satisfied"] is True and [g for g in result["groups"] if g["kind"] == "banking"][0]["satisfied"] is True


def test_a_legacy_unheld_file_fills_the_signatory_kit_but_the_companys_own_pan_stays_the_companys():
    result = dc.checklist(org("Private limited company"), [], docs(("pan", ""), ("aadhaar", "")))
    entity, signatory = result["groups"][0], [g for g in result["groups"] if g["id"] == "signatory"][0]
    assert entity["items"][0]["present"] is True            # the PAN card is the company's
    assert signatory["mandatoryPresent"] is False            # not also the signatory's
    assert signatory["attributes"][0]["satisfiedBy"] == "aadhaar"  # a legacy Aadhaar fills the kit


def test_signatory_and_unheld_are_one_slot_for_a_kit_that_is_not_the_entitys():
    result = dc.checklist(org("Trust"), [], docs(("aadhaar", "signatory")))
    assert [g for g in result["groups"] if g["id"] == "signatory"][0]["attributes"][0]["satisfiedBy"] == "aadhaar"


def test_missing_sentences_carry_the_group_title_for_per_person_kits_only():
    result = dc.checklist(org("Partnership"), people(PAN_A), [])
    assert "Partner 1 KYC: PAN card" in result["missing"] and "Partnership deed" in result["missing"]
    assert "Authorised Signatory KYC: PAN card" in result["missing"]


def test_the_field_investigation_report_never_holds_the_customers_submit_back():
    result = dc.checklist(org("Trust"), [], [])
    assert any(s["kind"] == "fieldInvestigation" for s in result["missingSlots"])
    assert all("Field investigation" not in m for m in dc.submit_missing(result))
    assert result["satisfied"] is False


def test_type_groups_and_labels_say_what_each_picker_offers():
    result = dc.checklist(org("Partnership"), people(PAN_A), [])
    kit = [t for t in result["typeGroups"] if t["id"] == f"ki:{PAN_A}"][0]
    assert kit["holder"] == f"ki:{PAN_A}" and "passport" in kit["types"] and "partnership_deed" not in kit["types"]
    assert result["labels"]["partnership_deed"] == "Partnership deed" and "other" in result["types"]


# ---- The upload's holder rule -----------------------------------------------------------------------------------------------

def test_a_holder_must_be_a_group_that_takes_the_type():
    result = dc.checklist(org("Partnership"), people(PAN_A), [])
    assert dc.holder_error(result, "pan", "") is None and dc.holder_error(result, "partnership_deed", "") is None
    assert dc.holder_error(result, "pan", f"ki:{PAN_A}") is None
    assert dc.holder_error(result, "pan", "signatory") is None
    assert dc.holder_error(result, "partnership_deed", f"ki:{PAN_A}") == "Invalid document holder"  # a partner's file cannot be a firm document
    assert dc.holder_error(result, "pan", f"ki:{PAN_B}") == "Invalid document holder"               # no such person
    assert dc.holder_error(result, "pan", "ki:bad") == "Invalid document holder"


def test_an_individual_has_no_signatory_holder_and_no_people():
    result = dc.checklist({"vendor_type": "Individual"}, [], [])
    assert dc.holder_error(result, "pan", "signatory") == "Invalid document holder"


def test_every_configured_type_id_has_the_shared_format():
    assert all(dc.TYPE_ID_RE.match(t) for t in dc.known_types())
    assert {"pan", "aadhaar", "gstin", "bank", "cin", "other"} <= set(dc.known_types())


# ---- The store: audit_log, no portal table ----------------------------------------------------------------------------------

class FakeLog:
    def __init__(self):
        self.rows = []

    def latest(self, vendor_id, action):
        rows = [r for r in self.rows if r[0] == vendor_id and r[1] == action]
        return json.loads(json.dumps(rows[-1][2])) if rows else None

    def write(self, vendor_id, action, after, cursor=None):
        self.rows.append((vendor_id, action, json.loads(json.dumps(after, default=str))))


@pytest.fixture()
def log(monkeypatch):
    fake = FakeLog()
    monkeypatch.setattr(ki, "_latest", fake.latest)
    monkeypatch.setattr(ki, "_write", fake.write)
    return fake


def test_the_people_round_trip_through_the_log_and_an_unchanged_save_writes_nothing(log):
    payload = [{"pan": PAN_A, "name": "Asha Rao", "mobile": "9876543210", "address": {"addressLine1": "1 MG Road", "city": "Pune", "state": "MH", "pinCode": "411001"}}]
    kept, error = ki.save(7, "Partnership", payload)
    assert error is None and len(log.rows) == 1
    assert ki.load(7)[0]["pan"] == PAN_A and ki.load(7)[0]["mobile"] == "+919876543210"
    ki.save(7, "Partnership", payload)
    assert len(log.rows) == 1  # autosave does not fill the log


def test_absent_keeps_empty_clears_and_a_changed_pan_loses_verification(log):
    proof = ki.issue_attestation(ki.CHECK_PAN, PAN_A)
    ki.save(7, "Partnership", [{"pan": PAN_A, "name": "Asha Rao", "attestation": proof}])
    assert ki.load(7)[0]["pan_verified"] == 1
    ki.save(7, "Partnership", [{"pan": PAN_A, "name": "Asha Rao"}])
    assert ki.load(7)[0]["pan_verified"] == 1                   # the same PAN stays verified
    ki.save(7, "Partnership", [{"pan": PAN_B, "name": "Asha Rao"}])
    assert ki.load(7)[0]["pan_verified"] == 0                   # a changed PAN loses it
    ki.replace(7, [])
    assert ki.load(7) == []


def test_the_legal_entity_type_is_kept_as_listed_and_only_written_when_it_changes(log):
    ki.save_entity(7, "pvt ltd")
    assert ki.load_entity(7) == "Private limited company" and len(log.rows) == 1
    ki.save_entity(7, "Private limited company")
    assert len(log.rows) == 1
    ki.save_entity(7, "")
    assert ki.load_entity(7) == "" and len(log.rows) == 2
