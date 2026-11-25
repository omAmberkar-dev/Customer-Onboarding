"""Customer documents between the portal and LAS (document_sync.py), on a throwaway SQLite database, an in-memory blob
container, and LAS's journey / document list stubbed:

* transfer at onboarding: LAS lists the customer's onboarding documents with their SHA-256, reads each file, and records
  each result once per SHA-256 (a repeat is "unchanged", a conflicting one 409); transferred files are kept 30 days;
* document change requests: the customer stages a file (type, size, signature and SHA-256 duplicate checks, one open request
  per type, a replace names one of their LAS documents); LAS's maker forwards, a different checker approves only with LAS's
  DMS result (approval-check first); nothing moves after disbursement or when LAS cannot confirm it; audit rows throughout.
"""
import hashlib
import io
import sqlite3
from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest

from portal.services import agreement_hold
import app as portal
from conftest import APP_MODULES, patch_app  # noqa: E402,F401
from portal.core import auth
from portal.api.las import change_requests_review
from portal.api.las import document_sync
from portal.api.customer import notifications_feed
from portal.core import sqlite_db
from portal.api.customer.customer_journey import LasUnavailable

KEY = "test-las-key"
SCHEMA = """
CREATE TABLE vendor (vendor_id INTEGER PRIMARY KEY, email TEXT, vendor_legal_name TEXT, status TEXT, submission_round INTEGER);
CREATE TABLE audit_log (id INTEGER PRIMARY KEY AUTOINCREMENT, entity_type TEXT, entity_id TEXT, action TEXT, actor TEXT, before_value TEXT,
  after_value TEXT, created_at DATETIME DEFAULT CURRENT_TIMESTAMP);
CREATE TABLE vendor_agreement (agreement_id INTEGER PRIMARY KEY, agreement_no TEXT, vendor_id INTEGER, version INTEGER, status TEXT,
  terms_json TEXT, expires_at DATETIME, signed_at DATETIME, declined_at DATETIME);
CREATE TABLE agreement_event (event_id INTEGER PRIMARY KEY, agreement_id INTEGER, event_type TEXT, actor TEXT, detail TEXT, ip TEXT,
  created_at DATETIME);
CREATE TABLE document_transfer (transfer_id INTEGER PRIMARY KEY AUTOINCREMENT, vendor_id INTEGER NOT NULL, blob_name TEXT NOT NULL,
  doc_type TEXT NOT NULL, las_doc_type TEXT NOT NULL, sha256 TEXT NOT NULL, original_name TEXT, status TEXT NOT NULL, sap_request_id TEXT,
  dms_doc_number TEXT, dms_doc_version TEXT, error TEXT, attempts INTEGER NOT NULL DEFAULT 0, transferred_by TEXT,
  transferred_at DATETIME, retain_until DATETIME, created_at DATETIME DEFAULT CURRENT_TIMESTAMP, updated_at DATETIME DEFAULT CURRENT_TIMESTAMP,
  UNIQUE (vendor_id, sha256));
CREATE TABLE document_change_request (request_id INTEGER PRIMARY KEY AUTOINCREMENT, vendor_id INTEGER NOT NULL, kind TEXT NOT NULL,
  doc_type TEXT NOT NULL, las_doc_type TEXT NOT NULL, replaces_doc_number TEXT, staged_blob_name TEXT NOT NULL, original_name TEXT NOT NULL,
  mime_type TEXT NOT NULL, size INTEGER NOT NULL, sha256 TEXT NOT NULL, customer_note TEXT, status TEXT NOT NULL, requested_by TEXT,
  requested_at DATETIME DEFAULT CURRENT_TIMESTAMP, maker_actor TEXT, maker_actioned_at DATETIME, checker_actor TEXT,
  checker_actioned_at DATETIME, rejection_reason TEXT, dms_request_id TEXT, dms_doc_number TEXT, dms_doc_version TEXT, applied_at DATETIME,
  retain_until DATETIME, updated_at DATETIME DEFAULT CURRENT_TIMESTAMP);
INSERT INTO vendor VALUES (84, 'a@x.test', 'Osprey Ltd', 'active', 1), (86, 'b@x.test', 'Kestrel Ltd', 'active', 1),
  (85, 'c@x.test', 'Heron Ltd', 'Pending', 1);
"""
PAN = b"%PDF-1.4 PAN of Osprey"
BANK = b"%PDF-1.4 bank proof of Osprey"
LEGACY = b"%PDF-1.4 GST certificate stored before hashes were kept"
NEW_PAN = b"%PDF-1.4 a clearer PAN scan"
sha = lambda content: hashlib.sha256(content).hexdigest()  # noqa: E731
NOT_DISBURSED = {"sanctions": [], "drawdowns": [{"id": "1000-9", "status": "approved"}]}
DISBURSED = {"sanctions": [], "drawdowns": [{"id": "1000-9", "status": "disbursed"}]}


class Container:
    """Blob storage in memory: name -> (bytes, metadata)."""

    def __init__(self):
        self.blobs = {}

    def put(self, name, content, **metadata):
        self.blobs[name] = (content, metadata)

    def list_blobs(self, name_starts_with="", include=None):
        return [SimpleNamespace(name=n, size=len(c), metadata=m if include else None)
                for n, (c, m) in sorted(self.blobs.items()) if n.startswith(name_starts_with)]

    def upload_blob(self, name, data, overwrite=False, content_settings=None, metadata=None):
        assert overwrite or name not in self.blobs
        self.blobs[name] = (data, metadata or {})

    def delete_blob(self, name):
        self.blobs.pop(name)

    def get_blob_client(self, name):
        content = self.blobs[name][0]
        return SimpleNamespace(download_blob=lambda: SimpleNamespace(readall=lambda: content))


@pytest.fixture
def client(tmp_path, monkeypatch):
    path = tmp_path / "docs.db"
    db = sqlite3.connect(path)
    db.executescript(SCHEMA)
    db.close()

    def connect():
        return sqlite_db.Connection(path)

    for module in (auth, document_sync, change_requests_review):
        monkeypatch.setattr(module, "get_connection", connect)
    monkeypatch.setenv("LAS_INTEGRATION_KEY", KEY)
    container = Container()
    container.put("vendor_84/pan_a1.pdf", PAN, doc_type="pan", original_name="my%20pan.pdf", uploaded_at="01 Nov 2026", sha256=sha(PAN))
    container.put("vendor_84/bank_b2.pdf", BANK, doc_type="bank", original_name="bank.pdf", sha256=sha(BANK))
    container.put("vendor_84/gstin_c3.pdf", LEGACY, doc_type="gstin", original_name="gst.pdf")  # no hash kept
    container.put("vendor_84/agreement_AGR-1_signed.pdf", b"%PDF agreement", doc_type="agreement")
    container.put("vendor_86/pan_d4.pdf", b"%PDF-1.4 Kestrel PAN", doc_type="pan", original_name="pan.pdf")
    patch_app(monkeypatch, "_docs_container", lambda: container)
    c = portal.app.test_client()
    c.path, c.container = path, container
    c.journey = {84: NOT_DISBURSED, 86: NOT_DISBURSED}
    monkeypatch.setattr(notifications_feed, "_journey", lambda vendor_id: c.journey.get(int(vendor_id)))
    c.las_docs = {84: [{"id": "10000004001", "docType": "D01"}, {"id": "10000004002", "docType": "D04"}]}

    def las_documents(vendor_id):
        if c.las_docs is None:
            raise LasUnavailable("down")
        return c.las_docs.get(int(vendor_id), [])

    monkeypatch.setattr(document_sync, "_las_documents", las_documents)
    return c


def customer(vendor_id):
    return {"Authorization": f"Bearer {auth.issue_token(vendor_id, 'x@x.test')}"}


def las(client, method, url, **kwargs):
    return getattr(client, method)(url, headers={"X-LAS-Key": KEY}, **kwargs)


def query(client, sql, *params):
    conn = sqlite3.connect(client.path)
    conn.row_factory = sqlite3.Row
    try:
        return [dict(r) for r in conn.execute(sql, params).fetchall()]
    finally:
        conn.close()


def transferred(sha256, blob="vendor_84/pan_a1.pdf", **extra):
    return {"blob_name": blob, "sha256": sha256, "status": "transferred", "sap_request_id": "CR0000A1B2", "dms_doc_number": "10000004001",
            "dms_doc_version": "0", "by": "checker1", **extra}


# --- transfer at onboarding -------------------------------------------------------------------------------------------

def test_las_routes_need_the_key(client):
    for url in ("/las/customers/84/onboarding-documents", "/las/document-changes", "/las/document-changes/1"):
        assert client.get(url).status_code == 401
        assert client.get(url, headers={"X-LAS-Key": "wrong"}).status_code == 401
    assert client.post("/las/customers/84/document-transfers", json=transferred(sha(PAN))).status_code == 401


def test_las_lists_the_onboarding_documents_with_their_hashes(client):
    r = las(client, "get", "/las/customers/84/onboarding-documents")
    assert r.status_code == 200
    body = r.get_json()
    assert body["portal_customer_id"] == 84 and body["customer_status"] == "active"
    docs = {d["blob_name"]: d for d in body["documents"]}
    assert sorted(docs) == ["vendor_84/bank_b2.pdf", "vendor_84/gstin_c3.pdf", "vendor_84/pan_a1.pdf"]  # no agreement
    assert docs["vendor_84/pan_a1.pdf"] == {
        "blob_name": "vendor_84/pan_a1.pdf", "doc_type": "pan", "las_doc_type": "D01", "type_label": "PAN Card",
        "original_name": "my pan.pdf", "size": len(PAN), "mime_type": "application/pdf", "uploaded_at": "01 Nov 2026",
        "sha256": sha(PAN), "transfer": None}
    assert docs["vendor_84/gstin_c3.pdf"]["sha256"] == sha(LEGACY)  # computed from the bytes
    assert las(client, "get", "/las/customers/999/onboarding-documents").status_code == 404


def test_las_reads_only_the_customers_own_onboarding_files(client):
    r = las(client, "get", "/las/customers/84/onboarding-documents/content?blob_name=vendor_84/pan_a1.pdf")
    assert r.status_code == 200 and r.data == PAN and r.mimetype == "application/pdf"
    for blob in ("vendor_86/pan_d4.pdf", "vendor_84/agreement_AGR-1_signed.pdf", "vendor_84/../vendor_86/pan_d4.pdf", ""):
        assert las(client, "get", f"/las/customers/84/onboarding-documents/content?blob_name={blob}").status_code == 404


def test_a_transfer_is_recorded_once_per_file_and_kept_30_days(client):
    r = las(client, "post", "/las/customers/84/document-transfers", json=transferred(sha(PAN)))
    assert r.status_code == 201
    body = r.get_json()
    assert body["status"] == "transferred" and body["dms_doc_number"] == "10000004001" and body["dms_doc_version"] == "00"
    assert body["attempts"] == 1 and body["retention_due"] is False
    at = datetime.fromisoformat(body["transferred_at"])
    assert datetime.fromisoformat(body["retain_until"]) - at == timedelta(days=30)
    # The same report again (LAS retrying after a lost answer): nothing changes.
    again = las(client, "post", "/las/customers/84/document-transfers", json=transferred(sha(PAN), dms_doc_number="0010000004001"))
    assert again.status_code == 200 and again.get_json()["unchanged"] is True
    assert len(query(client, "SELECT * FROM document_transfer")) == 1
    # A different DMS document for the same file, or a failure after the success, is refused.
    assert las(client, "post", "/las/customers/84/document-transfers", json=transferred(sha(PAN), dms_doc_number="10000004999")).status_code == 409
    failed = {**transferred(sha(PAN)), "status": "failed", "error": "SAP down"}
    assert las(client, "post", "/las/customers/84/document-transfers", json=failed).status_code == 409
    listed = {d["blob_name"]: d for d in las(client, "get", "/las/customers/84/onboarding-documents").get_json()["documents"]}
    assert listed["vendor_84/pan_a1.pdf"]["transfer"]["status"] == "transferred"
    assert listed["vendor_84/bank_b2.pdf"]["transfer"] is None
    audit = query(client, "SELECT action, actor FROM audit_log WHERE entity_type = 'document_transfer'")
    assert audit == [{"action": "document_transferred", "actor": "las"}]


def test_a_failure_is_kept_for_the_retry_then_the_success_replaces_it(client):
    failed = {"blob_name": "vendor_84/bank_b2.pdf", "sha256": sha(BANK), "status": "failed", "error": "SAP could not be reached", "by": "checker1"}
    assert las(client, "post", "/las/customers/84/document-transfers", json=failed).status_code == 201
    assert las(client, "post", "/las/customers/84/document-transfers", json=failed).status_code == 200
    ok = transferred(sha(BANK), blob="vendor_84/bank_b2.pdf", dms_doc_number="10000004002")
    r = las(client, "post", "/las/customers/84/document-transfers", json=ok)
    assert r.status_code == 200 and r.get_json()["status"] == "transferred" and r.get_json()["attempts"] == 3
    assert r.get_json()["error"] is None
    mine = client.get("/vendors/me/document-transfers", headers=customer(84)).get_json()
    assert mine == {"available": True, "transfers": {"vendor_84/bank_b2.pdf": {"status": "transferred", "transferred_at": r.get_json()["transferred_at"]}}}
    assert client.get("/vendors/me/document-transfers", headers=customer(86)).get_json()["transfers"] == {}


@pytest.mark.parametrize("change, status", [
    ({"sha256": "abc"}, 400),
    ({"status": "done"}, 400),
    ({"by": ""}, 400),
    ({"dms_doc_number": ""}, 400),
    ({"sap_request_id": "CR-1'or"}, 400),
    ({"blob_name": "vendor_86/pan_d4.pdf"}, 404),
    ({"blob_name": "vendor_84/agreement_AGR-1_signed.pdf"}, 404),
    ({"sha256": sha(BANK)}, 409),  # not this file's content
])
def test_a_transfer_report_is_checked(client, change, status):
    assert las(client, "post", "/las/customers/84/document-transfers", json={**transferred(sha(PAN)), **change}).status_code == status
    assert query(client, "SELECT * FROM document_transfer") == []
    assert las(client, "post", "/las/customers/84/document-transfers",
               json={"blob_name": "vendor_84/pan_a1.pdf", "sha256": sha(PAN), "status": "failed", "by": "c"}).status_code == 400


def test_without_the_migration_the_routes_say_so(client):
    conn = sqlite3.connect(client.path)
    conn.executescript("DROP TABLE document_transfer; DROP TABLE document_change_request;")
    conn.close()
    r = las(client, "get", "/las/customers/84/onboarding-documents")
    assert r.status_code == 503 and r.get_json()["error"] == document_sync.NOT_SET_UP
    assert client.get("/vendors/me/document-transfers", headers=customer(84)).get_json() == {"transfers": {}, "available": False}
    assert client.get("/vendors/me/document-changes", headers=customer(84)).get_json()["allowed"] is False


# --- document change requests: the customer ---------------------------------------------------------------------------

def stage(client, vendor_id=84, content=NEW_PAN, name="new-pan.pdf", **form):
    data = {"doc_type": "pan", "replaces": "10000004001", "note": "Clearer scan", **form, "file": (io.BytesIO(content), name)}
    return client.post("/vendors/me/document-changes", headers=customer(vendor_id), data=data, content_type="multipart/form-data")


def test_a_customer_stages_a_replacement(client):
    r = stage(client)
    assert r.status_code == 201, r.get_json()
    body = r.get_json()
    assert {k: body[k] for k in ("kind", "doc_type", "type_label", "replaces", "original_name", "status", "note")} == {
        "kind": "replace", "doc_type": "pan", "type_label": "PAN Card", "replaces": "10000004001", "original_name": "new-pan.pdf",
        "status": "update requested", "note": "Clearer scan"}
    (row,) = query(client, "SELECT * FROM document_change_request")
    assert row["sha256"] == sha(NEW_PAN) and row["las_doc_type"] == "D01" and row["staged_blob_name"].startswith("doc_change/vendor_84/pan_")
    assert client.container.blobs[row["staged_blob_name"]][0] == NEW_PAN
    # The staged file is not one of the customer's supporting documents, and only they can read it.
    assert row["staged_blob_name"] not in [d["blob_name"] for d in las(client, "get", "/las/customers/84/onboarding-documents").get_json()["documents"]]
    own = client.get(f"/vendors/me/document-changes/{body['id']}/content", headers=customer(84))
    assert own.status_code == 200 and own.data == NEW_PAN
    assert client.get(f"/vendors/me/document-changes/{body['id']}/content", headers=customer(86)).status_code == 404
    listed = client.get("/vendors/me/document-changes", headers=customer(84)).get_json()
    assert listed["allowed"] is True and [x["id"] for x in listed["requests"]] == [body["id"]]
    assert query(client, "SELECT action, actor FROM audit_log WHERE entity_type = 'document_change_request'") == [{"action": "requested", "actor": "customer"}]


@pytest.mark.parametrize("form, content, name, status, message", [
    ({"doc_type": "passport"}, NEW_PAN, "x.pdf", 400, "Choose a document type"),
    ({}, NEW_PAN, "x.exe", 400, "only PDF, JPG or PNG"),
    ({}, b"MZ not a pdf", "x.pdf", 400, "is not a valid PDF"),
    ({}, b"%PDF" + b"x" * (5 * 1024 * 1024), "big.pdf", 400, "5 MB or smaller"),
    ({}, PAN, "again.pdf", 409, "already one of your documents"),
    ({"replaces": "10000004002"}, NEW_PAN, "x.pdf", 400, "Choose the PAN Card to replace"),  # their bank proof, not a PAN
    ({"replaces": "99999"}, NEW_PAN, "x.pdf", 400, "Choose the PAN Card to replace"),
    ({"replaces": "abc"}, NEW_PAN, "x.pdf", 400, "Choose the document to replace"),
    ({"replaces": ""}, NEW_PAN, "x.pdf", 409, "Replace one instead"),  # LAS already holds a PAN card
    ({"replaces": "", "doc_type": "gstin"}, NEW_PAN, "x.pdf", 409, "still being moved"),  # their GST file awaits transfer
], ids=[
    "unknown-type", "not-pdf-jpg-png", "not-a-pdf-file", "over-5mb", "same-file-again", "replace-not-a-pan",
    "replace-unknown-doc", "replace-malformed-id", "pan-already-with-las", "gstin-awaiting-transfer",
])  # explicit ids: the 5 MB case's generated id would overflow the environment (PYTEST_CURRENT_TEST)
def test_a_staged_file_is_checked(client, form, content, name, status, message):
    r = stage(client, content=content, name=name, **form)
    assert r.status_code == status and message in r.get_json()["error"], r.get_json()
    assert query(client, "SELECT * FROM document_change_request") == []
    assert not any(n.startswith("doc_change/") for n in client.container.blobs)


def test_an_added_document_and_one_open_request_per_type(client):
    r = stage(client, doc_type="aadhaar", replaces="")
    assert r.status_code == 201 and r.get_json()["kind"] == "add"
    again = stage(client, content=b"%PDF-1.4 other aadhaar", doc_type="aadhaar", replaces="")
    assert again.status_code == 409 and "already have a Aadhaar Card change" in again.get_json()["error"]
    # The same file under another type is a duplicate of the open request.
    assert stage(client, doc_type="other", replaces="", content=NEW_PAN).status_code == 409


def test_a_file_already_transferred_to_las_is_a_duplicate(client):
    las(client, "post", "/las/customers/84/document-transfers", json=transferred(sha(PAN)))
    client.container.blobs.pop("vendor_84/pan_a1.pdf")  # even once the blob is gone
    assert stage(client, content=PAN).status_code == 409


@pytest.mark.parametrize("journey, message", [(DISBURSED, "after your loan has been disbursed"), (None, "can't confirm your loan status")])
def test_no_change_after_disbursement_or_when_las_cannot_confirm(client, journey, message):
    client.journey[84] = journey
    r = stage(client)
    assert r.status_code == 409 and message in r.get_json()["error"] and "documents" in r.get_json()["error"]
    assert client.get("/vendors/me/document-changes", headers=customer(84)).get_json()["allowed"] is False


def test_las_document_list_unavailable_is_a_plain_503(client):
    client.las_docs = None
    r = stage(client)
    assert r.status_code == 503 and "can't check your documents" in r.get_json()["error"]


def test_only_active_customers_and_signed_in(client):
    assert stage(client, vendor_id=85).status_code == 403
    assert client.get("/vendors/me/document-changes", headers=customer(85)).status_code == 403
    assert client.get("/vendors/me/document-changes").status_code == 401


# --- document change requests: LAS's maker and checker ----------------------------------------------------------------

DMS = {"request_id": "CR0000A1B2", "doc_number": "10000004001", "doc_version": "1"}


def act(client, request_id, role, action, by, **extra):
    return las(client, "post", f"/las/document-changes/{request_id}/actions", json={"role": role, "action": action, "by": by, **extra})


@pytest.fixture
def staged(client):
    return stage(client).get_json()["id"]


def test_maker_forwards_then_another_checker_approves_with_the_dms_result(client, staged):
    queue = las(client, "get", "/las/document-changes?queue=maker").get_json()
    assert [(x["id"], x["sha256"], x["las_doc_type"], x["replaces_doc_number"]) for x in queue] == [(staged, sha(NEW_PAN), "D01", "10000004001")]
    assert las(client, "get", "/las/document-changes?queue=checker").get_json() == []
    file = las(client, "get", f"/las/document-changes/{staged}/content")
    assert file.status_code == 200 and file.data == NEW_PAN
    # The checker cannot act before the maker.
    assert act(client, staged, "checker", "approve", "checker1", dms=DMS).status_code == 409
    assert act(client, staged, "maker", "forward", "maker1").get_json()["status"] == "sent for approval"
    # The maker cannot approve their own request: approval-check says so before LAS writes DMS.
    check = las(client, "post", f"/las/document-changes/{staged}/approval-check", json={"by": "MAKER1"})
    assert check.status_code == 409 and "another checker" in check.get_json()["error"]
    ok = las(client, "post", f"/las/document-changes/{staged}/approval-check", json={"by": "checker1"})
    assert ok.status_code == 200 and ok.get_json()["ok"] is True and ok.get_json()["sha256"] == sha(NEW_PAN)
    # Approve needs LAS's DMS result, of the document being replaced.
    assert act(client, staged, "checker", "approve", "checker1").status_code == 400
    assert act(client, staged, "checker", "approve", "checker1", dms={**DMS, "doc_number": "10000004002"}).status_code == 409
    r = act(client, staged, "checker", "approve", "checker1", dms=DMS)
    assert r.status_code == 200
    body = r.get_json()
    assert body["status"] == "approved" and (body["dms_doc_number"], body["dms_doc_version"], body["dms_request_id"]) == ("10000004001", "01", "CR0000A1B2")
    (row,) = query(client, "SELECT applied_at, retain_until FROM document_change_request")
    assert datetime.fromisoformat(row["retain_until"]) > datetime.fromisoformat(row["applied_at"]) + timedelta(days=29)
    # A repeated approve with the same result changes nothing; a different one is refused.
    assert act(client, staged, "checker", "approve", "checker1", dms=DMS).get_json()["unchanged"] is True
    assert act(client, staged, "checker", "approve", "checker1", dms={**DMS, "doc_version": "02"}).status_code == 409
    mine = client.get("/vendors/me/document-changes", headers=customer(84)).get_json()["requests"][0]
    assert mine["status"] == "approved" and mine["dms_doc_number"] == "10000004001"
    detail = las(client, "get", f"/las/document-changes/{staged}").get_json()
    assert [h["action"] for h in detail["history"]] == ["requested", "maker_forward", "checker_approve"]
    vendor_audit = query(client, "SELECT action, actor FROM audit_log WHERE entity_type = 'vendor'")
    assert vendor_audit == [{"action": "document_changed", "actor": "checker"}]


def test_returns_and_rejections_need_a_remark_and_reach_the_customer(client, staged):
    assert act(client, staged, "maker", "return", "maker1").status_code == 400
    r = act(client, staged, "maker", "return", "maker1", remark="The scan is cut off at the bottom.")
    assert r.get_json()["status"] == "returned"
    mine = client.get("/vendors/me/document-changes", headers=customer(84)).get_json()["requests"][0]
    assert mine["status"] == "returned" and mine["remark"] == "The scan is cut off at the bottom."
    # A returned request is closed: the customer sends a new one (another file).
    assert stage(client, content=b"%PDF-1.4 a third PAN scan").status_code == 201
    second = query(client, "SELECT max(request_id) AS id FROM document_change_request")[0]["id"]
    act(client, second, "maker", "forward", "maker1")
    assert act(client, second, "checker", "return", "checker1", remark="Check the name").get_json()["status"] == "update requested"
    assert act(client, second, "maker", "reject", "maker1", remark="Not a PAN card").get_json()["status"] == "rejected"
    assert act(client, second, "maker", "forward", "maker1").status_code == 409


@pytest.mark.parametrize("journey", [DISBURSED, None])
def test_nothing_is_forwarded_or_approved_after_disbursement(client, staged, journey):
    client.journey[84] = journey
    assert act(client, staged, "maker", "forward", "maker1").status_code == 409
    client.journey[84] = NOT_DISBURSED
    act(client, staged, "maker", "forward", "maker1")
    client.journey[84] = journey
    assert las(client, "post", f"/las/document-changes/{staged}/approval-check", json={"by": "checker1"}).status_code == 409
    assert act(client, staged, "checker", "approve", "checker1", dms=DMS).status_code == 409
    assert las(client, "get", f"/las/document-changes/{staged}").get_json()["locked"] is True
    # A rejection is still possible.
    assert act(client, staged, "checker", "reject", "checker1", remark="Loan disbursed").get_json()["status"] == "rejected"


@pytest.mark.parametrize("body", [{"role": "maker", "action": "approve"}, {"role": "checker", "action": "forward"}, {"role": "x"}])
def test_unknown_steps_are_refused(client, staged, body):
    assert las(client, "post", f"/las/document-changes/{staged}/actions", json={"by": "u", **body}).status_code == 400
    assert las(client, "post", "/las/document-changes/999/actions", json={"role": "maker", "action": "forward", "by": "u"}).status_code == 404
