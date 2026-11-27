"""POST /vendors/<id>/documents and the document-change staging, apart from the HTTP plumbing (documents.handle_upload, document_changes.handle_stage),
against a fake of the SAP document store. Nothing touches SAP, a database or the network."""
import hashlib
import io

import pytest
from werkzeug.datastructures import FileStorage, MultiDict

from portal.api.customer import document_changes, documents
from portal.core import auth
from portal.integrations import sap_client
from portal.services import rejections, sap_customers, sap_documents

PAN = b"%PDF-1.4 pan scan"
BANK = b"%PDF-1.4 bank statement"
VENDOR = {"vendor_id": "CR00000001", "stage": auth.STAGE_DRAFT, "email": "a@b.co"}
CH = document_changes.P_DOC_CHANGE  # the T046 property names (PROVISIONAL), never typed out in these tests


class Store:
    """An in-memory stand-in for T017 + DMS."""

    def __init__(self):
        self.rows, self.uploads, self.withdrawn, self.fail_on_upload_number = [], [], [], None

    def add(self, doc_type, content, number, state="D", holder="", name="scan.pdf"):
        self.rows.append({"type": doc_type, "original_name": name, "size": len(content or b""), "uploaded_at": "t", "blob_name": number, "holder": holder,
                          "held": True, "state": state, "version": "00", "sha256": hashlib.sha256(content).hexdigest() if content else "", "etag": "W/1"})

    def list_for_customer(self, request_id, states=sap_documents.LISTED_STATES, top=500):
        return [dict(r) for r in self.rows if r["state"] in states]

    def upload(self, request_id, doc_type, file_name, mime, content, holder="", round_no=0, state="D"):
        if self.fail_on_upload_number is not None and len(self.uploads) + 1 == self.fail_on_upload_number:
            raise sap_documents.StorageError("down")
        number = f"20{len(self.uploads):08d}"
        self.uploads.append({"type": doc_type, "name": file_name, "holder": holder, "round": round_no, "state": state, "number": number})
        self.add(doc_type, content, number, state=state, holder=holder, name=file_name)
        return number

    def withdraw(self, request_id, number):
        self.withdrawn.append(number)
        self.rows = [r for r in self.rows if r["blob_name"] != number]
        return True


@pytest.fixture
def store(monkeypatch):
    s = Store()
    for name in ("list_for_customer", "upload", "withdraw"):
        monkeypatch.setattr(sap_documents, name, getattr(s, name))
    monkeypatch.setattr(sap_customers, "get", lambda vendor_id, include_secrets=False: {"vendor_id": vendor_id, "submission_round": 2, "email": "a@b.co"})
    monkeypatch.setattr(rejections, "open_field_keys", lambda vendor_id: set())
    return s


def form(files):
    data = MultiDict()
    for doc_type, items in files.items():
        for content, name in items:
            data.add(doc_type, FileStorage(stream=io.BytesIO(content), filename=name))
    return data


def upload(files, args=None, vendor=VENDOR, fields=None):
    return documents.handle_upload(vendor, form(files), fields or {}, args or {})


def test_each_file_goes_to_sap_with_its_round(store):
    body, status = upload({"pan": [(PAN, "pan.pdf")]})
    assert status == 201 and body["documents"][0]["blob_name"] == store.uploads[0]["number"]
    assert store.uploads[0]["round"] == 2 and store.uploads[0]["state"] == "D"


def test_the_same_file_twice_in_one_upload_is_refused_before_anything_is_saved(store):
    body, status = upload({"pan": [(PAN, "pan.pdf")], "bank": [(PAN, "copy.pdf")]})
    assert status == 400 and body["error"] == "Bank Account Proof: copy.pdf is the same file as pan.pdf. Attach each document once."
    body, status = upload({"other": [(BANK, "a.pdf"), (BANK, "b.pdf")]})
    assert status == 400 and "is the same file as a.pdf" in body["error"] and store.uploads == []


def test_a_file_already_on_record_under_another_type_is_refused(store):
    store.add("pan", PAN, "1", name="my pan.pdf")
    body, status = upload({"bank": [(PAN, "bank.pdf")]})
    assert status == 409 and body["error"] == "bank.pdf is already uploaded (as my pan.pdf). Attach each document once."
    assert store.uploads == [] and store.withdrawn == []


def test_appending_the_same_other_document_again_is_refused_but_a_new_one_is_added(store):
    store.add("other", BANK, "1")
    assert upload({"other": [(BANK, "again.pdf")]}, {"append": "1"})[1] == 409
    assert upload({"other": [(PAN, "new.pdf")]}, {"append": "1"})[1] == 201 and store.withdrawn == []


def test_replacing_a_type_withdraws_the_old_file_even_with_the_same_bytes(store):
    store.add("pan", PAN, "1")
    body, status = upload({"pan": [(PAN, "pan.pdf")]})
    assert status == 201 and store.withdrawn == ["1"]


def test_a_replacement_only_touches_the_same_holder_slot(store, monkeypatch):
    store.add("pan", PAN, "1", holder="")
    store.add("pan", BANK, "2", holder="ki:ABCDE1234F")
    monkeypatch.setattr(documents, "checklist_for", lambda *a, **k: {})
    monkeypatch.setattr(documents.document_checklist, "holder_error", lambda *a, **k: None)  # the holder rules have their own tests
    body, status = upload({"pan": [(b"%PDF-1.4 other pan", "p.pdf")]}, fields={"holder": "ki:ABCDE1234F"})
    assert status == 201 and store.withdrawn == ["2"]


def test_a_failed_upload_withdraws_what_this_request_already_stored(store):
    store.fail_on_upload_number = 2
    body, status = upload({"pan": [(PAN, "pan.pdf")], "bank": [(BANK, "bank.pdf")]})
    assert status == 502 and store.withdrawn == [store.uploads[0]["number"]]


def test_sap_refusals_keep_their_meaning(store, monkeypatch):
    def refuse(*args, **kwargs):
        raise sap_client.SapError("FILE_TOO_LARGE", "File is too large.", 413)

    monkeypatch.setattr(sap_documents, "upload", refuse)
    body, status = upload({"pan": [(PAN, "pan.pdf")]})
    assert status == 413 and body["code"] == "FILE_TOO_LARGE"


def test_size_and_signature_checks_come_first(store):
    exactly = b"%PDF" + b"0" * (5 * 1024 * 1024 - 4)
    assert len(exactly) == 5_242_880 and upload({"pan": [(exactly, "pan.pdf")]})[1] == 201
    assert upload({"bank": [(exactly + b"0", "b.pdf")]})[1] == 400
    body, status = upload({"gstin": [(b"MZ not a pdf", "g.pdf")]})
    assert status == 400 and "is not a valid PDF file" in body["error"]
    body, status = upload({"gstin": [(PAN, "g.exe")]})
    assert status == 400 and "only PDF, JPG or PNG" in body["error"]


def test_a_returned_application_takes_only_the_documents_the_return_names(store, monkeypatch):
    monkeypatch.setattr(rejections, "open_field_keys", lambda vendor_id: {"doc_bank"})
    returned = {**VENDOR, "stage": auth.STAGE_RETURNED}
    assert upload({"pan": [(PAN, "pan.pdf")]}, vendor=returned)[1] == 403
    assert upload({"bank": [(BANK, "bank.pdf")]}, vendor=returned)[1] == 201


def test_per_customer_limit_and_unknown_type(store):
    for i in range(documents.DOCUMENT_MAX_PER_VENDOR):
        store.add("other", f"%PDF-{i}".encode(), str(i))
    body, status = upload({"pan": [(PAN, "pan.pdf")]}, {"append": "1"})
    assert status == 400 and "maximum number of documents" in body["error"]
    body, status = upload({"nonsense": [(PAN, "x.pdf")]})
    assert status == 400 and "Unknown document type" in body["error"]


# --- document change requests --------------------------------------------------------------------------------------------------

class Sap:
    def __init__(self):
        self.posted, self.requests, self.store = [], [], None


@pytest.fixture
def changes(store, monkeypatch):
    sap = Sap()
    sap.store = store
    monkeypatch.setattr(document_changes.update_requests, "disbursement_lock", lambda vendor_id: (False, None))

    def query(service, entity_set, **kwargs):
        return list(sap.requests), None

    def post(service, path="", json=None, **kwargs):
        sap.posted.append((path, json))
        return {**json, CH["id"]: "DC000000001", CH["status"]: "REQUESTED", CH["requested_at"]: "t"}, None

    monkeypatch.setattr(sap_client, "query", query)
    monkeypatch.setattr(sap_client, "post", post)
    return sap


def stage(content=PAN, name="pan.pdf", **fields):
    return document_changes.handle_stage({"vendor_id": "CR00000001", "email": "a@b.co"}, {"doc_type": "pan", **fields}, {"file": FileStorage(stream=io.BytesIO(content), filename=name)})


def test_a_staged_file_is_registered_as_staged_and_the_request_is_created(changes):
    body, status = stage(note="  new   card ")
    assert status == 201 and body["id"] == "DC000000001" and body["note"] == "new card"
    assert changes.store.uploads[0]["state"] == sap_documents.STAGED_STATE
    path, sent = changes.posted[0]
    assert path == document_changes.ENTITY_SET and sent[CH["doc_type_code"]] == "D01"
    assert sent[CH["staged_doc_number"]] == changes.store.uploads[0]["number"]
    assert sent[CH["kind"]] == "add"


def test_a_failed_request_does_not_leave_the_staged_file_behind(changes, monkeypatch):
    def refuse(*args, **kwargs):
        raise sap_client.SapError("CR_OPEN", "open", 409)

    monkeypatch.setattr(sap_client, "post", refuse)
    body, status = stage()
    assert status == 409 and body["code"] == "CR_OPEN" and changes.store.withdrawn == [changes.store.uploads[0]["number"]]


def test_one_open_request_per_type_and_no_duplicates_of_known_files(changes):
    changes.requests = [{CH["doc_type_id"]: "pan", CH["status"]: "FORWARDED", CH["sha256"]: "x"}]
    assert stage()[1] == 409
    changes.requests = []
    changes.store.add("pan", PAN, "1", state="A")
    body, status = stage()
    assert status == 409 and "already one of your documents" in body["error"]


def test_replacing_must_name_an_approved_document_of_that_type(changes):
    changes.store.add("pan", BANK, "7", state="A")
    changes.store.add("bank", BANK + b"x", "8", state="A")
    assert stage(replaces="8")[1] == 400
    body, status = stage(replaces="0007")
    assert status == 201 and changes.posted[-1][1][CH["replaces_doc_number"]] == "7" and changes.posted[-1][1][CH["kind"]] == "replace"


def test_a_type_that_takes_one_file_refuses_a_second_and_a_locked_customer_is_refused(changes, monkeypatch):
    changes.store.add("pan", BANK, "1", state="S")
    body, status = stage()
    assert status == 409 and "Replace one instead" in body["error"]
    monkeypatch.setattr(document_changes.update_requests, "disbursement_lock", lambda vendor_id: (True, "Your details can't be changed after your loan has been disbursed."))
    body, status = stage()
    assert status == 409 and body["error"].startswith("Your documents can't be changed")
