"""An Organization's entity documents and each key individual's KYC are mandatory at submit (2026-11-25)."""
from portal.api.customer import documents as document_routes
from portal.api.onboarding import onboarding

PAN = "ABCDE1234F"


def _doc(doc_type, holder=""):
    return {"type": doc_type, "holder": holder}


def _error(monkeypatch, documents, entity, people=None):
    monkeypatch.setattr(document_routes, "_documents_for", lambda vendor_id: documents)
    vendor = {"vendor_type": "Organization", "legal_entity_type": entity}
    return onboarding._mandatory_documents_error(1, "Organization", vendor, people or [])


def test_a_partnership_needs_its_deed_and_letter_and_the_partners_kit(monkeypatch):
    people = [{"pan": PAN}]
    error = _error(monkeypatch, [_doc("pan")], "Partnership", people)
    assert "Partnership Deed" in error and "Authority Letter" in error
    assert "Partner 1 KYC" in error


def test_everything_attached_passes(monkeypatch):
    holder = f"ki:{PAN}"
    documents = [_doc("pan"), _doc("partnership_deed"), _doc("authority_letter"),
                 _doc("pan", holder), _doc("aadhaar", holder), _doc("passport", holder)]
    assert _error(monkeypatch, documents, "Partnership", [{"pan": PAN}]) is None


def test_a_company_needs_its_incorporation_documents(monkeypatch):
    error = _error(monkeypatch, [_doc("pan")], "Private limited company", [{"pan": PAN}])
    assert "Certificate of Incorporation" in error and "Board Resolution" in error


def test_no_legal_entity_type_keeps_only_the_pan_card(monkeypatch):
    assert _error(monkeypatch, [_doc("pan")], "") is None


def test_a_sole_proprietorships_registrations_are_optional(monkeypatch):
    assert _error(monkeypatch, [_doc("pan")], "Sole proprietorship") is None


def test_entity_documents_have_a_short_title_and_the_long_wording_as_a_hint():
    from portal.services import document_checklist
    groups, _ = document_checklist.groups_for({"vendor_type": "Organization", "legal_entity_type": "HUF"}, [])
    items = {i["type"]: i for i in groups[0]["items"]}
    assert items["pan"]["label"] == "PAN Card" and items["pan"]["hint"] == "PAN card of the HUF"
    assert items["huf_ca_letter"]["label"] == "CA Certificate"
    assert items["huf_ca_letter"]["hint"] == "CA-certified letter confirming all co-parceners"
