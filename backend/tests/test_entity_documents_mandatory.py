"""An Organization's PAN card and GST certificate, its entity documents and each key individual's KYC are mandatory at submit
(2026-11-25). A legal entity type with no group of its own (Other) still asks for the organisation's PAN card."""
from portal.api.customer import documents as document_routes
from portal.api.onboarding import onboarding
from portal.services import document_checklist

PAN = "ABCDE1234F"
BASE = [{"type": "pan"}, {"type": "gstin"}]


def _doc(doc_type, holder=""):
    return {"type": doc_type, "holder": holder}


def _error(monkeypatch, documents, entity, people=None):
    monkeypatch.setattr(document_routes, "_documents_for", lambda vendor_id: documents)
    vendor = {"vendor_type": "Organization", "legal_entity_type": entity}
    return onboarding._mandatory_documents_error(1, "Organization", vendor, people or [])


def test_a_partnership_needs_its_deed_and_letter_and_the_partners_kit(monkeypatch):
    error = _error(monkeypatch, BASE, "Partnership", [{"pan": PAN}])
    assert "Partnership Deed" in error and "Authority Letter" in error
    assert "Partner 1 KYC" in error


def test_everything_attached_passes(monkeypatch):
    holder = f"ki:{PAN}"
    documents = BASE + [_doc("partnership_deed"), _doc("authority_letter"),
                        _doc("pan", holder), _doc("aadhaar", holder), _doc("passport", holder)]
    assert _error(monkeypatch, documents, "Partnership", [{"pan": PAN}]) is None


def test_a_company_needs_its_incorporation_documents(monkeypatch):
    error = _error(monkeypatch, BASE, "Private limited company", [{"pan": PAN}])
    assert "Certificate of Incorporation" in error and "Board Resolution" in error


def test_no_legal_entity_type_keeps_the_pan_and_gst_only(monkeypatch):
    assert _error(monkeypatch, BASE, "") is None
    assert "GST Registration Certificate" in _error(monkeypatch, [_doc("pan")], "")


def test_a_sole_proprietorships_registrations_are_optional(monkeypatch):
    assert _error(monkeypatch, BASE, "Sole proprietorship") is None


def test_an_organization_of_other_type_gets_an_optional_pan_slot(monkeypatch):
    groups, _ = document_checklist.groups_for({"vendor_type": "Organization", "legal_entity_type": "Other"}, [])
    entity = next(g for g in groups if g["id"] == "entity")
    assert [i["type"] for i in entity["items"]] == ["pan"]
    assert entity["optional"] is True
    # The PAN is not required of it (human, 2026-11-25): the GST certificate alone is enough, and the PAN card is still welcome.
    assert _error(monkeypatch, [_doc("gstin")], "Other") is None
    assert _error(monkeypatch, BASE, "Other") is None


def test_entity_documents_have_a_short_title_and_the_long_wording_as_a_hint():
    groups, _ = document_checklist.groups_for({"vendor_type": "Organization", "legal_entity_type": "HUF"}, [])
    items = {i["type"]: i for i in groups[0]["items"]}
    assert items["pan"]["label"] == "PAN Card" and items["pan"]["hint"] == "PAN card of the HUF"
    assert items["huf_ca_letter"]["label"] == "CA Certificate"
    assert items["huf_ca_letter"]["hint"] == "CA-certified letter confirming all co-parceners"
