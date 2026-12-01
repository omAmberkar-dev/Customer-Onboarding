"""SAP DMS (portal/services/sap_dms.py): the contract read from LAS's working code. Padding, numbers, versions, orphan flagging. No network."""
import base64
from datetime import datetime, timezone

import pytest

from portal.api.customer import agreements
from portal.integrations import sap_client
from portal.services import sap_dms


class Seen(list):
    """The recorded calls, with the fake's scripted answer reachable as `.fake`."""


@pytest.fixture
def calls(monkeypatch):
    seen = Seen()

    def fake(service, method, path="", **kwargs):
        seen.append((service, method, path, kwargs))
        answer = fake.answer
        if isinstance(answer, Exception):
            raise answer
        return answer, None

    fake.answer = {"DocumentNumber": "000000000000000000012345", "DocumentVersion": "00"}
    monkeypatch.setattr(sap_client, "request", fake)
    seen.fake = fake
    return seen


def test_upload_sends_only_name_type_description_and_base64url_content_with_padding(calls):
    content = b"%PDF-1.7 \xfb\xff data"
    number, version = sap_dms.upload("a" * 300 + ".pdf", "application/pdf", content, "d" * 60)
    service, method, path, kwargs = calls[0]
    assert (service, method, path, kwargs["binding"]) == (sap_dms.SERVICE, "POST", "Document/SAP__self.Upload", sap_dms.BINDING)
    body = kwargs["json"]
    assert set(body) == {"FileName", "MimeType", "Description", "Content"}                  # no category, no type
    assert len(body["FileName"]) == 255 and len(body["Description"]) == 40
    assert body["Content"].endswith("=") and "+" not in body["Content"] and base64.urlsafe_b64decode(body["Content"]) == content
    assert (number, version) == ("12345", "00")


def test_an_answer_without_a_number_is_an_error(calls):
    calls.fake.answer = {}
    with pytest.raises(sap_client.SapError) as caught:
        sap_dms.upload_signed_agreement("a.pdf", b"x")
    assert caught.value.code == "SAP_NO_DOCUMENT"


def test_the_signed_agreement_comes_back_as_a_bare_number(calls):
    assert sap_dms.upload_signed_agreement("1000-1-1_signed.pdf", b"%PDF") == "12345"


def test_numbers_are_padded_for_urls_and_bare_for_t047():
    assert sap_dms.padded("12345") == "0" * 20 + "12345" and sap_dms.bare("0000123") == "123" and sap_dms.bare("") == ""


def test_every_version_is_flagged_without_an_if_match_and_a_failure_is_only_logged(calls):
    assert sap_dms.flag_for_deletion("12345", ("00", "01")) is True
    assert [c[2] for c in calls] == [f"Document(DocumentNumber='{'0' * 20}12345',DocumentVersion='{v}')/SAP__self.SetDeletionFlag" for v in ("00", "01")]
    assert all(c[3]["json"] == {} and "etag" not in c[3] for c in calls)
    calls.fake.answer = sap_client.SapError("SAP_UNREACHABLE", "x", 503)
    assert sap_dms.flag_for_deletion("12345") is False


def test_get_original_decodes_base64url_with_or_without_padding(calls):
    raw = b"%PDF \xfb\xff"
    encoded = base64.urlsafe_b64encode(raw).decode()
    for text in (encoded, encoded.rstrip("=")):
        calls.fake.answer = {"FileName": "a.pdf", "MimeType": "application/pdf", "Content": text}
        assert sap_dms.get_original("12345", "01") == (raw, "application/pdf", "a.pdf")
    assert calls[0][2] == f"Document(DocumentNumber='{'0' * 20}12345',DocumentVersion='01')/SAP__self.GetOriginal()"


def test_the_signing_row_links_the_filed_copy_and_carries_no_bytes(monkeypatch):
    monkeypatch.setattr(agreements, "_client_ip", lambda: "1.2.3.4")
    monkeypatch.setattr(agreements, "request", type("R", (), {"headers": {"User-Agent": "UA"}})())
    item = {"agreement_id": "1000-00000012-1", "issued_sha256": "i" * 64, "version": 1}
    who = {"name": "A B", "designation": "Director", "phone": "+919876543210"}
    proof = {"verified_at": "2026-11-27T10:00:00Z", "proof_id": "p1"}
    row = agreements.build_evidence("CR1", item, who, "draw", proof, datetime(2026, 11, 27, 10, 5, tzinfo=timezone.utc), "a@b.co", "s" * 64, "12345", True)
    assert row["SignedDocNumber"] == "12345" and row["SignedSha256"] == "s" * 64 and row["OtpProofId"] == "p1"
    assert row["CompanyCode"] == "1000" and row["SrNo"] == "00000012" and row["Version"] == "1"
    assert row["CustomerId"] == "CR1" and row["SignatureBlockApplied"] is True and row["DetailsConfirmedAt"]
    assert not any("Content" in key or "FileName" in key for key in row)


def test_the_signed_copy_is_filed_in_t015_as_a_d05_row_that_central_agreements_reads_as_signed():
    from portal.services import central_agreements
    item = {"agreement_id": "9990-10000299-1", "version": 1}
    row = agreements.signed_document_row(item, "100159_signed.pdf", "10000005300", datetime(2026, 12, 1, 10, 11, tzinfo=timezone.utc), "a" * 64, 262425)
    assert (row["CompanyCode"], row["SrNo"], row["DocNumber"], row["DocCategory"], row["FileSize"], row["DocDate"]) == ("9990", "10000299", "10000005300", "C65", 262425, "2026-12-01")
    meta = central_agreements.parse_comments(row["Comments"])
    assert meta["type"] == central_agreements.TYPE_SIGNED and meta["version"] == "1" and meta["sha256"] == "a" * 64


def test_the_signature_area_in_the_offered_copys_comments_becomes_the_customers_block():
    from portal.services import agreement_stamp, central_agreements
    meta = central_agreements.parse_comments("type=D04 v1 sha256=" + "a" * 64 + " sig=2,50,327.29,200,70")
    assert meta["type"] == "D04" and meta["version"] == "1" and meta["sha256"] == "a" * 64
    blocks = central_agreements.signature_blocks(meta)
    assert blocks == {"customer": {"page": 2, "x": 50.0, "y": 327.29, "width": 200.0, "height": 70.0}}
    assert agreement_stamp.block_from(blocks["customer"]) == agreement_stamp.SignatureBlock(page=2, x=50.0, y=327.29, width=200.0, height=70.0)
    assert central_agreements.signature_blocks(central_agreements.parse_comments("type=D04 v1 sha256=" + "a" * 64)) is None   # no area: certificate page only
