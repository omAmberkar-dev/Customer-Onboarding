"""Submit pushes the customer's documents to LAS, and the portal keeps only their records afterwards (2026-11-20).

Before Submit the files are a draft hold in the portal database. At Submit (when PORTAL_PUSH_DOCUMENTS_TO_LAS is on) the portal sends
LAS the full list, PUT {LAS}/api/customer-portal/portal-applications/<id>/documents {round, documents}, and only once LAS has taken it
drops the bytes, keeping each file's record so the form still lists it. If LAS cannot take them, nothing is submitted.

* the manifest: each held file with its bytes, a released one without content_base64, the same shape as GET /las/applications/<id>;
* the push: the route, the round, success releases, any failure (LAS down, a refusal) releases nothing and raises DocumentPushError;
* the submit: pushed before the status moves, released after, a failed push is a plain 503 that submits nothing, and with the switch off
  nothing is pushed (the pull route still serves the bytes);
* a released file: still listed (held false), its preview says it went to the bank, its record is kept until the approval removes it.
"""
import base64
import sqlite3

import pytest

from portal.api.customer import documents
from portal.core import sqlite_db
from portal.integrations import las_client
from portal.services import document_store
from conftest import patch_app  # noqa: E402,F401
from test_application_lifecycle import life, submit  # noqa: E402,F401 - `life` is the fixture
from test_onboarding_las_rules import PERSON, signed_in  # noqa: E402,F401
from test_document_store import PAN, PAN_V2, TABLE  # noqa: E402


@pytest.fixture
def store(tmp_path, monkeypatch):
    path = tmp_path / "push.db"
    db = sqlite3.connect(path)
    db.executescript(TABLE)
    db.close()
    monkeypatch.setattr(document_store, "get_connection", lambda: sqlite_db.Connection(path))
    c = document_store.DbContainer()
    for vendor, doc_type, name, content in ((7, "pan", "pan.pdf", PAN), (7, "aadhaar", "aadhaar.pdf", PAN_V2)):
        c.upload_blob(f"vendor_{vendor}/{doc_type}_x{vendor}.pdf", content, metadata={
            "vendor_id": str(vendor), "doc_type": doc_type, "original_name": name, "uploaded_at": "now"})
    return path


class FakeLas:
    def __init__(self, status=200, down=False):
        self.calls, self.status, self.down = [], status, down

    def put(self, path, **kwargs):
        if self.down:
            raise las_client.LasUnavailable("LAS did not answer")
        self.calls.append((path, kwargs["json"]))

        class Response:
            ok = self.status < 400
            status_code = self.status
            text = "refused"
        return Response()


def test_the_manifest_has_the_bytes_of_held_files_only(store):
    first = documents.documents_for_las(7)
    assert [d["type"] for d in first] == ["Aadhaar card", "PAN card"]
    assert all(set(d) == {"id", "type", "doc_type", "original_name", "size", "content_base64"} for d in first)
    documents.release_pushed(7)
    after = documents.documents_for_las(7)
    assert [d["id"] for d in after] == [d["id"] for d in first]  # the same ids: LAS keeps what it holds
    for was, now in zip(first, after):
        assert "content_base64" not in now and now["size"] == was["size"] == len(base64.b64decode(was["content_base64"]))
        assert {k: v for k, v in now.items() if k != "size"} == {k: v for k, v in was.items() if k not in ("size", "content_base64")}


def test_a_push_sends_the_full_list_to_las_and_releases_only_after_it_took_it(store, monkeypatch):
    las = FakeLas()
    monkeypatch.setattr(las_client, "put", las.put)
    assert documents.push_documents_to_las(7, 2) == 2
    [(path, body)] = las.calls
    assert path == "/portal-applications/7/documents" and body["round"] == 2 and len(body["documents"]) == 2
    assert all(d["content_base64"] for d in body["documents"])
    # Nothing is released by the push itself: the caller does it once the submission is saved.
    assert all(f.held for f in document_store.DbContainer().list_blobs(name_starts_with="vendor_7/"))
    assert documents.release_pushed(7) == 2 and documents.release_pushed(7) == 0
    assert not any(f.held for f in document_store.DbContainer().list_blobs(name_starts_with="vendor_7/"))


@pytest.mark.parametrize("las", [FakeLas(down=True), FakeLas(status=404), FakeLas(status=500)])
def test_a_push_that_fails_releases_nothing(store, monkeypatch, las):
    monkeypatch.setattr(las_client, "put", las.put)
    with pytest.raises(documents.DocumentPushError):
        documents.push_documents_to_las(7, 1)
    assert all(f.held for f in document_store.DbContainer().list_blobs(name_starts_with="vendor_7/"))


def test_a_released_file_is_still_listed_but_cannot_be_previewed(store):
    documents.release_pushed(7)
    listed = documents._documents_on_file(document_store.DbContainer(), 7)
    assert [(d["type"], d["held"]) for d in listed] == [("aadhaar", False), ("pan", False)]
    with pytest.raises(document_store.StorageError, match="sent to the bank"):
        document_store.DbContainer().read(listed[0]["blob_name"])


def test_the_switch_is_off_unless_turned_on(monkeypatch):
    monkeypatch.delenv("PORTAL_PUSH_DOCUMENTS_TO_LAS", raising=False)
    assert documents.push_enabled() is False
    for value in ("on", "1", "true", "YES"):
        monkeypatch.setenv("PORTAL_PUSH_DOCUMENTS_TO_LAS", value)
        assert documents.push_enabled() is True
    monkeypatch.setenv("PORTAL_PUSH_DOCUMENTS_TO_LAS", "off")
    assert documents.push_enabled() is False


# --- the submit -----------------------------------------------------------------------------------------------------------

@pytest.fixture
def pushing(life, monkeypatch):
    calls = []
    monkeypatch.setenv("PORTAL_PUSH_DOCUMENTS_TO_LAS", "on")
    monkeypatch.setattr(documents, "push_documents_to_las", lambda vendor_id, round_no: calls.append(("push", vendor_id, round_no)))
    monkeypatch.setattr(documents, "release_pushed", lambda vendor_id: calls.append(("release", vendor_id)))
    life.calls = calls
    return life


def status_of(life, vendor_id):
    return life.one("SELECT status, submission_round FROM vendor WHERE vendor_id = ?", (vendor_id,))


def test_submit_pushes_before_the_status_moves_and_releases_after(pushing):
    vid, headers = signed_in(pushing, "push@example.test")
    before = status_of(pushing, vid)
    seen = []
    original = documents.push_documents_to_las

    def spy(vendor_id, round_no):
        seen.append(status_of(pushing, vendor_id))  # what the database says at the moment of the push
        return original(vendor_id, round_no)

    documents.push_documents_to_las = spy
    try:
        r = submit(pushing, headers)
    finally:
        documents.push_documents_to_las = original
    assert r.status_code == 200, r.get_json()
    assert seen == [before], "LAS was told while the application was still the customer's"
    assert pushing.calls == [("push", vid, 1), ("release", vid)]
    assert status_of(pushing, vid)["submission_round"] == 1


def test_a_push_that_fails_submits_nothing_and_says_so_plainly(pushing, monkeypatch):
    vid, headers = signed_in(pushing, "down@example.test")
    before = status_of(pushing, vid)

    def broken(vendor_id, round_no):
        raise documents.DocumentPushError("LAS did not answer")

    monkeypatch.setattr(documents, "push_documents_to_las", broken)
    r = submit(pushing, headers)
    assert r.status_code == 503 and "nothing was submitted" in r.get_json()["error"] and "LAS" not in r.get_json()["error"]
    assert status_of(pushing, vid) == before and ("release", vid) not in pushing.calls
    # Once LAS is back the same submit goes through.
    monkeypatch.setattr(documents, "push_documents_to_las", lambda vendor_id, round_no: pushing.calls.append(("push", vendor_id, round_no)))
    assert submit(pushing, headers).status_code == 200


def test_with_the_switch_off_nothing_is_pushed_or_released(pushing, monkeypatch):
    monkeypatch.setenv("PORTAL_PUSH_DOCUMENTS_TO_LAS", "off")
    vid, headers = signed_in(pushing, "off@example.test")
    assert submit(pushing, headers).status_code == 200
    assert pushing.calls == []
