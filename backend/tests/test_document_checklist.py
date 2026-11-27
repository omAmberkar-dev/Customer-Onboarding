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

def test_a_company_has_its_own_group_one_per_director_and_banking_in_that_order():
    result = dc.checklist(org("Private limited company"), people(PAN_A, PAN_B), [])
    assert ids(result) == [("entity", "base"), (f"ki:{PAN_A}", "keyIndividuals"), (f"ki:{PAN_B}", "keyIndividuals"), ("banking", "banking")]
    assert [g["title"] for g in result["groups"]] == ["Company Documents", "Director 1 KYC", "Director 2 KYC", "Banking and Tax"]
    assert [g["holder"] for g in result["groups"]] == ["", f"ki:{PAN_A}", f"ki:{PAN_B}", ""]


def test_only_rows_with_a_pan_get_a_group():
    result = dc.checklist(org("Partnership"), [{"pan": PAN_A}, {"pan": ""}], [])
    assert [g["id"] for g in result["groups"] if g["kind"] == "keyIndividuals"] == [f"ki:{PAN_A}"]


def test_an_individual_and_a_sole_proprietor_are_their_own_signatory_with_one_kit():
    individual = dc.checklist({"vendor_type": "Individual"}, [], [])
    assert ids(individual) == [("individual", "signatory"), ("banking", "banking")]
    assert individual["groups"][0]["holder"] == ""
    proprietor = dc.checklist(org("Sole proprietorship"), [], [])
    assert ids(proprietor) == [("entity", "base"), ("individual", "signatory"), ("banking", "banking")]


def test_an_unmapped_or_unset_entity_type_says_so_and_lists_only_banking():
    for entity in ("", "Cooperative"):
        result = dc.checklist(org(entity), people(PAN_A), [])
        assert [g["kind"] for g in result["groups"]] == ["banking"]
        assert result["notes"] == [dc.NOT_MAPPED]
    # Other has its own group (the organisation's PAN card), so it is mapped.
    assert [g["kind"] for g in dc.checklist(org("Other"), [], [])["groups"]] == ["base", "banking"]
    assert dc.checklist(org("Other"), [], [])["notes"] == []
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


def test_the_gst_certificate_is_always_asked_of_an_organization_and_of_others_only_when_gst_registered():
    banking = lambda v: dc.checklist(v, [], [])["groups"][-1]["types"]  # noqa: E731
    # An Organization always gives its GSTIN, so its certificate is always asked for (2026-11-25), even before the number is typed.
    assert banking(org("Trust")) == ["bank", "gstin"]
    assert banking(org("Trust", gstin="27ABCDE1234F1Z5")) == ["bank", "gstin"]
    assert banking({"vendor_type": "Individual"}) == ["bank"]
    assert banking({"vendor_type": "Individual", "gstin": "27ABCDE1234F1Z5"}) == ["bank", "gstin"]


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
    assert result["missing"] == ["Bank Account Proof"]


def test_any_two_of_three_registrations_for_a_sole_proprietorship():
    one = dc.checklist(org("Sole proprietorship"), [], docs(("gstin", "")))
    assert one["groups"][0]["satisfied"] is False
    assert [s["label"] for s in one["missingSlots"] if s["groupId"] == "entity"] == ["Any 1 more of: Udyam MSME Certificate, Shop and Establishment Licence"]
    two = dc.checklist(org("Sole proprietorship"), [], docs(("gstin", ""), ("udyam_certificate", "")))
    assert two["groups"][0]["satisfied"] is True


def test_one_gst_certificate_answers_both_the_registrations_and_the_tax_list():
    result = dc.checklist(org("Sole proprietorship", gstin="27ABCDE1234F1Z5"), [], docs(("gstin", ""), ("udyam_certificate", ""), ("bank", "")))
    assert result["groups"][0]["satisfied"] is True and [g for g in result["groups"] if g["kind"] == "banking"][0]["satisfied"] is True


def test_a_legacy_unheld_pan_is_the_companys_own():
    result = dc.checklist(org("Private limited company"), [], docs(("pan", ""), ("aadhaar", "")))
    assert result["groups"][0]["items"][0]["present"] is True
    assert not any(g["id"] == "signatory" for g in result["groups"])


def test_missing_sentences_carry_the_group_title_for_per_person_kits_only():
    result = dc.checklist(org("Partnership"), people(PAN_A), [])
    assert "Partner 1 KYC: PAN Card" in result["missing"] and "Partnership Deed" in result["missing"]
    assert not any("Authorised Signatory" in m for m in result["missing"])


def test_there_is_no_field_investigation_group():
    result = dc.checklist(org("Trust"), [], [])
    assert not any(g["kind"] == "fieldInvestigation" for g in result["groups"])
    assert all("Field investigation" not in m for m in dc.submit_missing(result))


def test_type_groups_and_labels_say_what_each_picker_offers():
    result = dc.checklist(org("Partnership"), people(PAN_A), [])
    kit = [t for t in result["typeGroups"] if t["id"] == f"ki:{PAN_A}"][0]
    assert kit["holder"] == f"ki:{PAN_A}" and "passport" in kit["types"] and "partnership_deed" not in kit["types"]
    assert result["labels"]["partnership_deed"] == "Partnership Deed" and "other" in result["types"]


# ---- The upload's holder rule -----------------------------------------------------------------------------------------------

def test_a_holder_must_be_a_group_that_takes_the_type():
    result = dc.checklist(org("Partnership"), people(PAN_A), [])
    assert dc.holder_error(result, "pan", "") is None and dc.holder_error(result, "partnership_deed", "") is None
    assert dc.holder_error(result, "pan", f"ki:{PAN_A}") is None
    assert dc.holder_error(result, "pan", "signatory") == "Invalid document holder"  # no signatory group any more
    assert dc.holder_error(result, "partnership_deed", f"ki:{PAN_A}") == "Invalid document holder"  # a partner's file cannot be a firm document
    assert dc.holder_error(result, "pan", f"ki:{PAN_B}") == "Invalid document holder"               # no such person
    assert dc.holder_error(result, "pan", "ki:bad") == "Invalid document holder"


def test_an_individual_has_no_signatory_holder_and_no_people():
    result = dc.checklist({"vendor_type": "Individual"}, [], [])
    assert dc.holder_error(result, "pan", "signatory") == "Invalid document holder"


def test_every_configured_type_id_has_the_shared_format():
    assert all(dc.TYPE_ID_RE.match(t) for t in dc.known_types())
    assert {"pan", "aadhaar", "gstin", "bank", "cin", "other"} <= set(dc.known_types())


# ---- The store: SAP (T023 people, T009 legal entity type), faked here -----------------------------------------------------------

class FakeSap:
    """Stands in for sap_client / sap_customers: T023 rows kept per customer (row by row, as SAP has no replace action), the T009 legal
    entity type, and a count of writes."""

    def __init__(self):
        self.people, self.entity, self.writes = {}, "", 0

    def query(self, service, entity, **kwargs):
        customer = kwargs["filter"].split("'")[1]
        return [dict(row) for row in self.people.get(customer, [])], None

    def post(self, service, path, body, **kwargs):
        self.writes += 1
        self.people.setdefault(body["RequestID"], []).append(dict(body))
        return {}, None

    def patch(self, service, path, body, etag, **kwargs):
        self.writes += 1
        customer, number = path.split("'")[1], path.split("'")[3]
        for row in self.people[customer]:
            if row["RowNo"] == number:
                row.update(body)
        return {}, None

    def delete(self, service, path, etag, **kwargs):
        self.writes += 1
        customer, number = path.split("'")[1], path.split("'")[3]
        self.people[customer] = [row for row in self.people[customer] if row["RowNo"] != number]
        return {}, None

    def get(self, request_id):
        return {"legal_entity_type": self.entity, "etag": "W/1"}

    def patch_customer(self, request_id, values, etag):
        self.writes += 1
        self.entity = values["legal_entity_type"]
        return {}, "W/2"


@pytest.fixture()
def log(monkeypatch):
    from portal.integrations import sap_client
    from portal.services import sap_customers
    fake = FakeSap()
    monkeypatch.setattr(sap_client, "query", fake.query)
    monkeypatch.setattr(sap_client, "post", fake.post)
    monkeypatch.setattr(sap_client, "patch", fake.patch)
    monkeypatch.setattr(sap_client, "delete", fake.delete)
    monkeypatch.setattr(sap_customers, "get", fake.get)
    monkeypatch.setattr(sap_customers, "patch", fake.patch_customer)
    return fake


def test_the_people_round_trip_through_sap_and_an_unchanged_save_writes_nothing(log):
    payload = [{"pan": PAN_A, "name": "Asha Rao", "mobile": "9876543210", "address": {"addressLine1": "1 MG Road", "city": "Pune", "state": "MH", "pinCode": "411001"}}]
    kept, error = ki.save("CR1", "Partnership", payload)
    assert error is None and log.writes == 1 and len(log.people["CR1"]) == 1
    assert ki.load("CR1")[0]["pan"] == PAN_A and ki.load("CR1")[0]["mobile"] == "+919876543210"
    ki.save("CR1", "Partnership", payload)
    assert log.writes == 1  # autosave does not write to SAP again


def test_absent_keeps_empty_clears_and_a_changed_pan_loses_verification(log):
    proof = ki.issue_attestation(ki.CHECK_PAN, PAN_A)
    ki.save("CR1", "Partnership", [{"pan": PAN_A, "name": "Asha Rao", "attestation": proof}])
    assert ki.load("CR1")[0]["pan_verified"] == 1
    ki.save("CR1", "Partnership", [{"pan": PAN_A, "name": "Asha Rao"}])
    assert ki.load("CR1")[0]["pan_verified"] == 1               # the same PAN stays verified
    ki.save("CR1", "Partnership", [{"pan": PAN_B, "name": "Asha Rao"}])
    assert ki.load("CR1")[0]["pan_verified"] == 0               # a changed PAN loses it
    ki.replace("CR1", [])
    assert ki.load("CR1") == []


def test_a_shorter_list_updates_in_place_then_deletes_the_rest_and_never_passes_through_empty(log):
    people = [{"pan": PAN_A, "name": "Asha Rao"}, {"pan": PAN_B, "name": "Ben Rao"}]
    ki.save("CR1", "Partnership", people)
    assert [r["RowNo"] for r in log.people["CR1"]] == ["01", "02"]
    ki.save("CR1", "Partnership", people[:1])
    assert [r["RowNo"] for r in log.people["CR1"]] == ["01"] and log.people["CR1"][0]["Pan"] == PAN_A


def test_the_legal_entity_type_is_kept_as_listed_and_only_written_when_it_changes(log):
    ki.save_entity("CR1", "pvt ltd")
    assert ki.load_entity("CR1") == "Private limited company" and log.writes == 1
    ki.save_entity("CR1", "Private limited company")
    assert log.writes == 1
    ki.save_entity("CR1", "")
    assert ki.load_entity("CR1") == "" and log.writes == 2
