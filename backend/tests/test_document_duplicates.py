"""POST /vendors/<id>/documents refuses the same file twice: within one upload (under any type) and against a file already on
record that this upload does not replace, compared by the SHA-256 each upload now keeps in its blob metadata. Files stored
before the hash was kept are not compared. The existing type / size / signature checks still come first."""
import hashlib
import io
from types import SimpleNamespace

import pytest

import app as portal
from portal.services import rejections  # noqa: E402
from conftest import APP_MODULES, patch_app  # noqa: E402,F401

PAN = b"%PDF-1.4 pan scan"
BANK = b"%PDF-1.4 bank statement"


class Container:
    def __init__(self, blobs=None):
        self.blobs = dict(blobs or {})  # name -> metadata
        self.uploaded, self.deleted = [], []

    def list_blobs(self, name_starts_with="", include=None):
        return [SimpleNamespace(name=n, metadata=(m if include and "metadata" in include else None), size=10)
                for n, m in self.blobs.items() if n.startswith(name_starts_with)]

    def upload_blob(self, name, data, overwrite=False, content_settings=None, metadata=None):
        self.blobs[name] = metadata
        self.uploaded.append(name)

    def delete_blob(self, name):
        self.blobs.pop(name, None)
        self.deleted.append(name)


def on_file(doc_type, content, original="scan.pdf"):
    meta = {"doc_type": doc_type, "original_name": original}
    if content is not None:
        meta["sha256"] = hashlib.sha256(content).hexdigest()
    return meta


@pytest.fixture
def up(env, monkeypatch):
    env.container = Container()
    patch_app(monkeypatch, "_docs_container", lambda: env.container)
    monkeypatch.setattr(rejections, "mark_fixed", lambda *a, **k: None)

    class Cursor:
        def execute(self, *args): pass
        def fetchone(self): return {"vendor_id": 7, "status": "registered"}
        def close(self): pass

    class Conn:
        def cursor(self, **kwargs): return Cursor()
        def close(self): pass

    patch_app(monkeypatch, "get_connection", lambda: Conn())
    env.state.vendors[7]["status"] = "registered"
    env.db.commit_now()
    return env


def post(env, files, query=""):
    data = {doc_type: [(io.BytesIO(content), name) for content, name in items] for doc_type, items in files.items()}
    return env.client.post(f"/vendors/7/documents{query}", headers=env.headers, data=data, content_type="multipart/form-data")


def test_each_upload_keeps_its_hash(up):
    assert post(up, {"pan": [(PAN, "pan.pdf")]}).status_code == 201
    (meta,) = up.container.blobs.values()
    assert meta["sha256"] == hashlib.sha256(PAN).hexdigest()


def test_the_same_file_twice_in_one_upload_is_refused(up):
    r = post(up, {"pan": [(PAN, "pan.pdf")], "bank": [(PAN, "copy.pdf")]})
    assert r.status_code == 400
    assert r.get_json()["error"] == "Bank Account Proof: copy.pdf is the same file as pan.pdf. Attach each document once."
    r = post(up, {"other": [(BANK, "a.pdf"), (BANK, "b.pdf")]})
    assert r.status_code == 400 and "is the same file as a.pdf" in r.get_json()["error"]
    assert up.container.uploaded == []


def test_a_file_already_on_record_under_another_type_is_refused(up):
    up.container.blobs["vendor_7/pan_aaa.pdf"] = on_file("pan", PAN, "my%20pan.pdf")
    r = post(up, {"bank": [(PAN, "bank.pdf")]})
    assert r.status_code == 409
    assert r.get_json()["error"] == "bank.pdf is already uploaded (as my pan.pdf). Attach each document once."
    assert up.container.uploaded == [] and up.container.deleted == []


def test_appending_the_same_other_document_again_is_refused(up):
    up.container.blobs["vendor_7/other_o1.pdf"] = on_file("other", BANK)
    assert post(up, {"other": [(BANK, "again.pdf")]}, "?append=1").status_code == 409
    assert post(up, {"other": [(PAN, "new.pdf")]}, "?append=1").status_code == 201


def test_replacing_a_type_with_the_same_file_is_allowed(up):
    # The file being replaced is not a duplicate of its own replacement.
    up.container.blobs["vendor_7/pan_aaa.pdf"] = on_file("pan", PAN)
    r = post(up, {"pan": [(PAN, "pan.pdf")]})
    assert r.status_code == 201 and up.container.deleted == ["vendor_7/pan_aaa.pdf"]


def test_files_stored_before_the_hash_was_kept_are_not_compared(up):
    up.container.blobs["vendor_7/pan_old.pdf"] = on_file("pan", None)
    assert post(up, {"bank": [(PAN, "bank.pdf")]}).status_code == 201


def test_agreements_are_not_compared(up):
    up.container.blobs["vendor_7/agreement_AGR-1_signed.pdf"] = on_file("agreement", PAN)
    assert post(up, {"pan": [(PAN, "pan.pdf")]}).status_code == 201


def test_type_and_signature_checks_still_come_first(up):
    r = post(up, {"pan": [(b"MZ not a pdf", "pan.pdf")]})
    assert r.status_code == 400 and "is not a valid PDF file" in r.get_json()["error"]
    r = post(up, {"pan": [(PAN, "pan.exe")]})
    assert r.status_code == 400 and "only PDF, JPG or PNG" in r.get_json()["error"]
