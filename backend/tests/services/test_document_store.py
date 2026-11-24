"""The customer's uploaded documents are kept in the portal database, never in blob storage (2026-11-20).

* a customer's upload and replacement run through the real store with the Azure SDK poisoned: no blob client is created, and the
  bytes are in `onboarding_document` (the table LAS's GET /las/applications/<id> reads from, test_las_integration.py);
* the same validation as before (PDF, JPG or PNG, 5 MB, real content for the extension) still refuses a bad file, keeping nothing;
* the store itself: names are unique, a prefix is a prefix (not a LIKE pattern), a failure is a StorageError and never a database error;
* nothing in the portal imports the Azure storage SDK any more.
"""
import io
import pathlib
import sqlite3
import sys
import types

import pytest

import app as portal
from portal.core import sqlite_db
from portal.services import document_store, rejections  # noqa: E402
from conftest import APP_MODULES, patch_app  # noqa: E402,F401

PAN = b"%PDF-1.4 pan scan"
PAN_V2 = b"%PDF-1.4 pan scan, corrected"
TABLE = """CREATE TABLE onboarding_document (blob_name TEXT PRIMARY KEY, vendor_id INTEGER NOT NULL, metadata_json TEXT,
  size_bytes INTEGER NOT NULL, content BLOB NOT NULL, created_at DATETIME DEFAULT CURRENT_TIMESTAMP);"""


@pytest.fixture
def store(tmp_path, monkeypatch):
    path = tmp_path / "docs.db"
    db = sqlite3.connect(path)
    db.executescript(TABLE)
    db.close()
    monkeypatch.setattr(document_store, "get_connection", lambda: sqlite_db.Connection(path))
    return path


def held(path, vendor_id=7):
    db = sqlite3.connect(path)
    try:
        return db.execute("SELECT blob_name, content FROM onboarding_document WHERE vendor_id = ? ORDER BY blob_name", (vendor_id,)).fetchall()
    finally:
        db.close()


@pytest.fixture
def up(env, store, monkeypatch):
    """A draft customer (7) uploading through the real route, over the real store; the Azure SDK is a trap."""
    class Trap(types.ModuleType):
        def __getattr__(self, name):
            raise AssertionError(f"blob storage was used ({name})")

    for module in ("azure", "azure.storage", "azure.storage.blob", "azure.core", "azure.core.exceptions"):
        monkeypatch.setitem(sys.modules, module, Trap(module))
    monkeypatch.setenv("AZURE_STORAGE_CONNECTION_STRING", "UseDevelopmentStorage=true")
    monkeypatch.setenv("AZURE_DOCS_BLOB_CONTAINER", "ven-support-docs")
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
    env.store = store
    return env


def post(env, files, query=""):
    data = {doc_type: [(io.BytesIO(content), name) for content, name in items] for doc_type, items in files.items()}
    return env.client.post(f"/vendors/7/documents{query}", headers=env.headers, data=data, content_type="multipart/form-data")


def test_an_upload_is_kept_in_the_database_and_uses_no_blob_storage(up):
    r = post(up, {"pan": [(PAN, "pan.pdf")]})
    assert r.status_code == 201
    [saved] = r.get_json()["documents"]
    assert (saved["type"], saved["original_name"], saved["size"]) == ("pan", "pan.pdf", len(PAN))
    [(name, content)] = held(up.store)
    assert name == saved["blob_name"] and name.startswith("vendor_7/pan_") and name.endswith(".pdf") and bytes(content) == PAN


def test_a_replacement_uses_no_blob_storage_and_leaves_one_file_per_type(up):
    assert post(up, {"pan": [(PAN, "pan.pdf")]}).status_code == 201
    r = post(up, {"pan": [(PAN_V2, "pan-new.pdf")]})
    assert r.status_code == 201
    [(name, content)] = held(up.store)
    assert name == r.get_json()["documents"][0]["blob_name"] and bytes(content) == PAN_V2
    # The vendor's own preview reads the bytes from the database too.
    shown = up.client.get("/vendors/me/documents/content", headers=up.headers, query_string={"blob_name": name})
    assert shown.status_code == 200 and shown.data == PAN_V2 and shown.mimetype == "application/pdf"


def test_a_refused_file_keeps_nothing(up):
    assert post(up, {"pan": [(b"MZ not a pdf", "pan.pdf")]}).status_code == 400
    assert post(up, {"pan": [(PAN, "pan.exe")]}).status_code == 400
    assert post(up, {"pan": [(b"%PDF" + b"0" * (5 * 1024 * 1024), "big.pdf")]}).status_code == 400
    assert held(up.store) == []


def test_the_vendor_deletes_one_file_from_the_database(up):
    name = post(up, {"pan": [(PAN, "pan.pdf")]}).get_json()["documents"][0]["blob_name"]
    r = up.client.delete("/vendors/me/documents", headers=up.headers, json={"doc_type": "pan", "blob_name": name})
    assert r.status_code == 200 and r.get_json()["documents"] == [] and held(up.store) == []


# --- the store ------------------------------------------------------------------------------------------------------------

def test_names_are_unique_and_a_prefix_is_not_a_pattern(store):
    c = document_store.DbContainer()
    c.upload_blob("vendor_7/pan_a.pdf", PAN, metadata={"doc_type": "pan"})
    c.upload_blob("vendorX7/pan_b.pdf", PAN, metadata={"doc_type": "pan"})  # "_" is a wildcard to LIKE, not here
    assert [f.name for f in c.list_blobs(name_starts_with="vendor_7/")] == ["vendor_7/pan_a.pdf"]
    with pytest.raises(document_store.StorageError):
        c.upload_blob("vendor_7/pan_a.pdf", PAN_V2)
    c.upload_blob("vendor_7/pan_a.pdf", PAN_V2, overwrite=True)
    assert c.get_blob_client("vendor_7/pan_a.pdf").download_blob().readall() == PAN_V2
    assert [(f.size, f.metadata) for f in c.list_blobs(name_starts_with="vendor_7/")] == [(len(PAN_V2), {})]


def test_a_missing_file_or_table_is_a_storage_error(store, tmp_path, monkeypatch):
    c = document_store.DbContainer()
    with pytest.raises(document_store.StorageError):
        c.get_blob_client("vendor_7/none.pdf").download_blob().readall()
    c.delete_blob("vendor_7/none.pdf")  # deleting what is not there is nothing
    empty = tmp_path / "empty.db"
    sqlite3.connect(empty).close()
    monkeypatch.setattr(document_store, "get_connection", lambda: sqlite_db.Connection(empty))
    with pytest.raises(document_store.StorageError, match="not set up"):
        c.list_blobs(name_starts_with="vendor_7/")


def test_nothing_in_the_portal_uses_the_azure_storage_sdk():
    root = pathlib.Path(__file__).resolve().parents[2]
    offenders = [str(p.relative_to(root)) for p in (root / "portal").rglob("*.py")
                 if "azure.storage" in p.read_text(encoding="utf-8") or "azure.core" in p.read_text(encoding="utf-8")]
    assert offenders == []
    assert "azure-storage-blob" not in (root / "requirements.txt").read_text(encoding="utf-8")


# ---- Holders (key individuals feature guide, B6): who a file is about -----------------------------------------------------------

@pytest.fixture
def partnership(monkeypatch):
    """The customer is a partnership with one partner (PAN ABCPD1234E), kept in audit_log as the store does (here a fake)."""
    from portal.services import key_individuals as ki

    kept = {ki.ACTION_ENTITY: {"legal_entity_type": "Partnership"},
            ki.ACTION_PEOPLE: {"rows": [{"row_no": 1, "pan": "ABCPD1234E", "name": "Asha Rao", "pan_verified": 1}]}}
    monkeypatch.setattr(ki, "_latest", lambda vendor_id, action: kept.get(action))
    return kept


def uploaded(env):
    return {(d["type"], d["holder"]) for d in env.client.get("/vendors/me/documents", headers=env.headers).get_json()["documents"]}


def test_a_file_with_no_holder_is_the_customers_own_and_older_clients_behave_as_before(up, partnership):
    r = post(up, {"pan": [(PAN, "pan.pdf")]})
    assert r.status_code == 201 and r.get_json()["documents"][0]["holder"] == ""
    assert uploaded(up) == {("pan", "")}


def test_a_valid_holder_is_accepted_and_kept_with_the_file(up, partnership):
    assert post(up, {"pan": [(PAN, "p.pdf")]}, "?holder=ki:ABCPD1234E").status_code == 201
    assert post(up, {"aadhaar": [(PAN_V2, "a.pdf")]}, "?holder=signatory").status_code == 201
    assert uploaded(up) == {("pan", "ki:ABCPD1234E"), ("aadhaar", "signatory")}


@pytest.mark.parametrize("holder", ["ki:BCDEF2345G", "ki:notapan", "someone", "ki:ABCPD1234E" + "X" * 20])
def test_an_unknown_or_malformed_holder_is_refused_and_nothing_is_kept(up, partnership, holder):
    r = post(up, {"pan": [(PAN, "p.pdf")]}, f"?holder={holder}")
    assert r.status_code == 400 and r.get_json()["error"] == "Invalid document holder"
    assert held(up.store) == []


def test_a_persons_file_cannot_be_filed_as_a_firm_document(up, partnership):
    r = post(up, {"partnership_deed": [(PAN, "deed.pdf")]}, "?holder=ki:ABCPD1234E")
    assert r.status_code == 400 and r.get_json()["error"] == "Invalid document holder"
    assert post(up, {"partnership_deed": [(PAN, "deed.pdf")]}).status_code == 201


def test_a_replacement_is_the_same_type_and_the_same_holder(up, partnership):
    post(up, {"pan": [(PAN, "firm.pdf")]})
    post(up, {"pan": [(PAN_V2, "partner.pdf")]}, "?holder=ki:ABCPD1234E")
    assert len(held(up.store)) == 2                                   # a different holder does not replace
    post(up, {"pan": [(PAN + b"3", "firm2.pdf")]})
    assert len(held(up.store)) == 2                                   # the same holder does
    post(up, {"aadhaar": [(PAN, "a1.pdf")]}, "?holder=signatory")
    post(up, {"aadhaar": [(PAN_V2 + b"x", "a2.pdf")]})                # "" and signatory are one slot: a corrected upload replaces the earlier one
    assert [h for t, h in uploaded(up) if t == "aadhaar"] == [""]
    assert len([1 for t, h in uploaded(up) if t == "aadhaar"]) == 1


def test_the_listing_carries_the_checklist_with_its_groups_and_missing_slots(up, partnership):
    post(up, {"pan": [(PAN, "p.pdf")]}, "?holder=ki:ABCPD1234E")
    body = up.client.get("/vendors/me/documents", headers=up.headers).get_json()
    checklist = body["checklist"]
    assert [g["id"] for g in checklist["groups"]] == ["entity", "ki:ABCPD1234E", "signatory", "banking", "fieldInvestigation"]
    assert checklist["role"] == {"singular": "Partner", "plural": "Partners"}
    assert any(s["groupId"] == "entity" and s["type"] == "partnership_deed" for s in checklist["missingSlots"])
    assert not any(s["groupId"] == "ki:ABCPD1234E" and s["type"] == "pan" for s in checklist["missingSlots"])
