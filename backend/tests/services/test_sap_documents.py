"""The customer's documents (portal/services/sap_documents.py): DMS Upload, then the T017 link row; withdraw = link State X + DMS deletion flag;
download = ownership through the link row, then DMS GetOriginal. T017 names are CamelCase and confirmed; every property name here comes from
sap_documents.P_DOC. sap_client is replaced by a scripted fake, so nothing touches the network."""
import base64
import hashlib

import pytest

from portal.integrations import sap_client
from portal.services import sap_dms, sap_documents

P = sap_documents.P_DOC
ROW = {"@odata.etag": 'W/"1"', P["request_id"]: "CR00000001", P["doc_number"]: "1000000001", P["doc_version"]: "00", P["doc_type_id"]: "pan",
       P["doc_type_code"]: "D01", P["holder"]: "", P["state"]: "D", P["original_name"]: "pan.pdf", P["file_size"]: 12, P["sha256"]: "ab" * 32,
       P["uploaded_at"]: "2026-11-26T10:00:00Z"}


def state_filter(states):
    return " or ".join(f"{P['state']} eq '{s}'" for s in states)


@pytest.fixture
def sap(monkeypatch):
    s = type("Sap", (), {})()
    s.query_calls, s.post_calls, s.patch_calls, s.dms_calls = [], [], [], []
    s.rows, s.dms_answers, s.link_error, s.patch_error = [ROW], {}, None, None

    def query(service, entity_set, **kwargs):
        s.query_calls.append((service, entity_set, kwargs))
        return s.rows, None

    def post(service, path="", json=None, **kwargs):
        s.post_calls.append((service, path, json, kwargs))
        if s.link_error:
            raise s.link_error
        return {}, None

    def patch(service, path, json, etag, **kwargs):
        s.patch_calls.append((path, json, etag))
        if s.patch_error:
            raise s.patch_error
        return {}, None

    def request(service, method, path="", **kwargs):
        s.dms_calls.append((method, path, kwargs.get("json")))
        for marker, answer in s.dms_answers.items():
            if marker in path:
                if isinstance(answer, Exception):
                    raise answer
                return answer, None
        return {}, None

    s.dms_answers = {"Upload": {"DocumentNumber": "0" * 15 + "1000000002", "DocumentVersion": "00"}}
    monkeypatch.setattr(sap_client, "query", query)
    monkeypatch.setattr(sap_client, "post", post)
    monkeypatch.setattr(sap_client, "patch", patch)
    monkeypatch.setattr(sap_client, "request", request)
    return s


def test_the_list_reads_the_customers_own_rows_in_listed_states_only(sap):
    items = sap_documents.list_for_customer("CR00000001")
    service, entity, kwargs = sap.query_calls[0]
    assert (service, entity, kwargs["binding"]) == (sap_documents.SERVICE, sap_documents.ENTITY_SET, sap_documents.BINDING)
    assert kwargs["filter"] == f"{P['request_id']} eq 'CR00000001' and ({state_filter(('D', 'S', 'H', 'A'))})"
    assert items[0]["blob_name"] == "1000000001" and items[0]["type"] == "pan" and items[0]["held"] is True and items[0]["size"] == 12


def test_a_document_of_another_customer_is_not_found_and_dms_is_never_asked(sap):
    sap.rows = []
    assert sap_documents.find("CR00000001", "1000000001") is None
    with pytest.raises(LookupError):
        sap_documents.content("CR00000001", "1000000001")
    assert sap.dms_calls == []


def test_upload_files_in_dms_first_then_links_it_with_a_t017_row(sap):
    sap.rows = []   # nothing the same on file
    content = b"%PDF-1.4 \xfb\xff scan"
    number = sap_documents.upload("CR00000001", "pan", "pan.pdf", "application/pdf", content, holder="signatory", round_no=2)
    assert number == "1000000002"
    method, path, body = sap.dms_calls[0]
    assert (method, path) == ("POST", "Document/SAP__self.Upload") and set(body) == {"FileName", "MimeType", "Description", "Content"}
    assert body["Content"] == base64.urlsafe_b64encode(content).decode() and body["Content"].endswith("=")
    _, entity, link, kwargs = sap.post_calls[0]
    assert (entity, kwargs["binding"]) == (sap_documents.ENTITY_SET, sap_documents.BINDING)
    assert link[P["doc_number"]] == "1000000002" and link[P["sha256"]] == hashlib.sha256(content).hexdigest()
    assert link[P["holder"]] == "signatory" and link[P["round"]] == 2 and link[P["state"]] == "D" and link[P["category"]] == "C67"
    assert link[P["doc_type_code"]] == "D01" and link[P["source"]] == "PORTAL" and link[P["uploaded_by"]] == "portal:CR00000001"


def test_the_same_bytes_in_the_same_slot_are_one_document(sap):
    content = b"%PDF-same"
    sap.rows = [{**ROW, P["sha256"]: hashlib.sha256(content).hexdigest()}]
    assert sap_documents.upload("CR00000001", "pan", "again.pdf", "application/pdf", content) == "1000000001"
    assert sap.dms_calls == [] and sap.post_calls == []


def test_a_refused_link_row_flags_the_new_dms_document_and_keeps_sap_s_code(sap):
    sap.rows = []
    sap.link_error = sap_client.SapError("SLOT_FULL", "full", 409)
    with pytest.raises(sap_client.SapError) as caught:
        sap_documents.upload("CR1", "pan", "a.pdf", "application/pdf", b"%PDF")
    assert caught.value.code == "SLOT_FULL"
    method, path, _ = sap.dms_calls[-1]
    assert path == f"Document(DocumentNumber='{'0' * 15}1000000002',DocumentVersion='00')/SAP__self.SetDeletionFlag"
    sap.link_error = sap_client.SapError("SAP_UNREACHABLE", "x", 503, "ConnectionError")
    with pytest.raises(sap_documents.StorageError):
        sap_documents.upload("CR1", "pan", "b.pdf", "application/pdf", b"%PDF-2")


def test_a_failed_dms_upload_is_a_plain_storage_error_and_no_link_is_written(sap):
    sap.rows = []
    sap.dms_answers = {"Upload": sap_client.SapError("SAP_UNREACHABLE", "x", 503)}
    with pytest.raises(sap_documents.StorageError):
        sap_documents.upload("CR1", "pan", "a.pdf", "application/pdf", b"%PDF")
    assert sap.post_calls == []
    sap.dms_answers = {"Upload": {}}
    with pytest.raises(sap_documents.StorageError):
        sap_documents.upload("CR1", "pan", "a.pdf", "application/pdf", b"%PDF")


def test_withdraw_sets_the_link_to_x_first_then_flags_dms(sap):
    assert sap_documents.withdraw("CR00000001", "1000000001") is True
    path, body, etag = sap.patch_calls[0]
    assert path == sap_client.entity_path(sap_documents.ENTITY_SET, **{P["request_id"]: "CR00000001", P["doc_number"]: "1000000001", P["doc_version"]: "00"})
    assert body == {P["state"]: "X"} and etag == 'W/"1"'
    assert sap.dms_calls[0][1].endswith("/SAP__self.SetDeletionFlag")


def test_a_refused_withdraw_never_flags_dms(sap):
    sap.patch_error = sap_client.SapError("SAP_UNREACHABLE", "x", 503)
    with pytest.raises(sap_documents.StorageError):
        sap_documents.withdraw("CR00000001", "1000000001")
    assert sap.dms_calls == []


def test_withdrawing_a_document_that_is_not_there_is_a_no_op(sap):
    sap.rows = []
    assert sap_documents.withdraw("CR00000001", "9") is False and sap.patch_calls == [] and sap.dms_calls == []


def test_download_reads_the_link_row_then_dms_and_decodes_base64url(sap):
    raw = b"%PDF-1.4 \xfb\xff"
    encoded = base64.urlsafe_b64encode(raw).decode()
    for text in (encoded, encoded.rstrip("=")):
        sap.dms_answers = {"GetOriginal": {"FileName": "pan.pdf", "MimeType": "application/pdf", "Content": text}}
        assert sap_documents.content("CR00000001", "1000000001") == (raw, "application/pdf", "pan.pdf")
    method, path, _ = sap.dms_calls[0]
    assert (method, path) == ("GET", f"Document(DocumentNumber='{'0' * 15}1000000001',DocumentVersion='00')/SAP__self.GetOriginal()")


def test_a_file_staged_for_a_change_request_is_hidden_from_the_list_but_can_still_be_found(sap, monkeypatch):
    from portal.services import sap_doc_changes
    staged = {**ROW, P["doc_number"]: "0001000007"}
    sap.rows = [ROW, staged]
    monkeypatch.setattr(sap_doc_changes, "staged_numbers", lambda customer_id: {"1000007"})   # T046 row not applied yet
    assert [i["blob_name"] for i in sap_documents.list_for_customer("CR00000001")] == ["1000000001"]
    assert [i["blob_name"] for i in sap_documents.list_for_customer("CR00000001", include_staged=True)] == ["1000000001", "0001000007"]
    assert sap_documents.find("CR00000001", "0001000007")["blob_name"] == "0001000007"   # the preview of a staged file still works


def test_staged_numbers_ask_t046_for_unapplied_requests_only(monkeypatch):
    from portal.services import sap_doc_changes
    seen = {}

    def fake(service, entity, **kwargs):
        seen.update(service=service, entity=entity, **kwargs)
        return [{sap_doc_changes.P_DOC_CHANGE["staged_doc_number"]: "0000001000007"}, {sap_doc_changes.P_DOC_CHANGE["staged_doc_number"]: ""}], None

    monkeypatch.setattr(sap_client, "query", fake)
    assert sap_doc_changes.staged_numbers("CR1") == {"1000007"}
    assert seen["filter"] == f"{sap_doc_changes.P_DOC_CHANGE['customer_id']} eq 'CR1' and {sap_doc_changes.P_DOC_CHANGE['status']} ne 'APPLIED'"


def test_the_link_row_carries_the_created_fields_nothing_else_fills(sap):
    sap.rows = []
    sap_documents.upload("CR00000001", "pan", "pan.pdf", "application/pdf", b"%PDF-new")
    link = sap.post_calls[0][2]
    assert link[P["created_by"]] == "portal" and len(link[P["created_by"]]) <= 12
    assert len(link[P["created_date"]]) == 10 and len(link[P["created_time"]]) == 8
