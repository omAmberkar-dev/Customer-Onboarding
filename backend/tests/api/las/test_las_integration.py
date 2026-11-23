"""The LAS maker / checker API (las_integration.py), run against a throwaway SQLite database through sqlite_db."""
import base64
import sqlite3

import pytest

import app as portal
from portal.api.customer import documents
from portal.api.las import las_integration
from portal.core import sqlite_db
from portal.services import document_store

KEY = "test-las-key"
SCHEMA = """
CREATE TABLE vendor (vendor_id INTEGER PRIMARY KEY, email TEXT, name TEXT, vendor_legal_name TEXT, pan TEXT, gstin TEXT,
  demat_id TEXT, dp_id TEXT, bo_id TEXT, depository TEXT, account_holder_name TEXT, bank_name TEXT, branch_name TEXT,
  bank_account_no TEXT, ifsc_code TEXT, status TEXT, submission_round INTEGER, submitted_at DATETIME, source TEXT, is_draft INTEGER, returned_at DATETIME);
CREATE TABLE audit_log (id INTEGER PRIMARY KEY AUTOINCREMENT, entity_type TEXT, entity_id TEXT, action TEXT, actor TEXT, before_value TEXT,
  after_value TEXT, created_at DATETIME DEFAULT CURRENT_TIMESTAMP);
CREATE TABLE vendor_rejection (rejection_id INTEGER PRIMARY KEY AUTOINCREMENT, vendor_id INTEGER NOT NULL, round_no INTEGER NOT NULL,
  rejected_by_role TEXT NOT NULL, rejected_by TEXT, overall_remark TEXT, bulk_batch_id TEXT,
  rejected_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP, resubmitted_at TIMESTAMP);
CREATE TABLE vendor_rejection_item (item_id INTEGER PRIMARY KEY AUTOINCREMENT, rejection_id INTEGER NOT NULL, reason_code TEXT NOT NULL,
  field_key TEXT, field_label TEXT NOT NULL, reason_label TEXT NOT NULL, remark TEXT, fixed_at TIMESTAMP);
CREATE TABLE rejection_reason (reason_id INTEGER PRIMARY KEY, reason_code TEXT NOT NULL, section TEXT NOT NULL, field_key TEXT,
  field_label TEXT NOT NULL, reason_label TEXT NOT NULL, locked_by_gstin INTEGER DEFAULT 0, is_active INTEGER DEFAULT 1, sort_order INTEGER DEFAULT 0);
INSERT INTO rejection_reason (reason_id, reason_code, section, field_key, field_label, reason_label) VALUES
  (1, 'PAN_INVALID', 'Vendor', 'pan', 'PAN', 'PAN invalid or does not match GSTIN');
INSERT INTO vendor (vendor_id, email, vendor_legal_name, pan, gstin, demat_id, dp_id, bo_id, depository, account_holder_name,
  bank_name, branch_name, bank_account_no, ifsc_code, status, submission_round, submitted_at, source, is_draft, returned_at) VALUES
  (84, 'c@x.test', 'Osprey', 'ABCDE1234F', NULL, '12081600', NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL,
    'Pending', 1, '2026-10-27 14:53:45', 'self_service', 0, NULL),
  (85, 'd@x.test', 'Kestrel', 'ABCDE1234G', NULL, NULL, 'IN300214', 'IN30021412345678', 'NSDL', 'Kestrel', 'HDFC Bank', 'Pune',
    '123456789012', 'HDFC0001234', '01', 1, '2026-10-26 10:00:00', 'self_service', 0, NULL),
  (86, 'e@x.test', 'Maker-made', 'ABCDE1234H', NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL,
    'Pending', 0, NULL, NULL, 0, NULL),
  (87, 'f@x.test', 'Draft', 'ABCDE1234J', NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL,
    'registered', 0, NULL, 'self_service', 0, NULL),
  (88, 'g@x.test', 'Complete Co', 'ABCDE1234K', NULL, '12081601', 'IN300215', 'IN30021512345678', 'CDSL', 'Complete Co',
    'HDFC Bank', 'Pune', '123456789013', 'HDFC0001234', 'Pending', 1, '2026-10-28 09:00:00', 'self_service', 0, NULL);
"""


@pytest.fixture
def client(tmp_path, monkeypatch):
    path = tmp_path / "las.db"
    db = sqlite3.connect(path)
    db.executescript(SCHEMA)
    db.close()
    monkeypatch.setattr(las_integration, "get_connection", lambda: sqlite_db.Connection(path))
    monkeypatch.setitem(las_integration.deps, "profile_fields", lambda: ["vendor_id", "email", "vendor_legal_name", "pan", "gstin", "demat_id", "dp_id", "bo_id", "depository", "account_holder_name", "bank_name", "branch_name", "bank_account_no", "ifsc_code", "status", "submission_round", "submitted_at"])
    monkeypatch.setitem(las_integration.deps, "documents", lambda vendor_id: [{"id": "pan_1", "type": "PAN card", "original_name": "pan.pdf", "size": 3, "content_base64": "JVBE"}])
    # The audit_log demat fallback: none here unless a test sets it (the table has the demat column).
    monkeypatch.setitem(las_integration.deps, "extra_details", lambda vendor_id: {})
    monkeypatch.setenv("LAS_INTEGRATION_KEY", KEY)
    c = portal.app.test_client()
    c.path = path
    return c


def call(client, method, url, **kwargs):
    return getattr(client, method)(url, headers={"X-LAS-Key": KEY}, **kwargs)


def status_of(client, vendor_id):
    return sqlite3.connect(client.path).execute("SELECT status FROM vendor WHERE vendor_id = ?", (vendor_id,)).fetchone()[0]


def test_key_is_required(client, monkeypatch):
    assert client.get("/las/applications").status_code == 401
    assert client.get("/las/applications", headers={"X-LAS-Key": "wrong"}).status_code == 401
    monkeypatch.delenv("LAS_INTEGRATION_KEY")
    assert call(client, "get", "/las/applications").status_code == 503


def test_queues_list_only_submitted_portal_applications(client):
    assert [a["id"] for a in call(client, "get", "/las/applications").get_json()] == [88, 84]
    assert [a["id"] for a in call(client, "get", "/las/applications?queue=checker").get_json()] == [85]
    assert {a["id"] for a in call(client, "get", "/las/applications?queue=all").get_json()} == {84, 85, 88}


def test_application_details_include_demat_and_documents(client):
    body = call(client, "get", "/las/applications/84").get_json()
    assert body["queue"] == "maker" and body["details"]["demat_id"] == "12081600"
    assert body["documents"] == [{"id": "pan_1", "type": "PAN card", "original_name": "pan.pdf", "size": 3, "content_base64": "JVBE"}]
    assert call(client, "get", "/las/applications/86").status_code == 404  # not a portal application


def test_maker_submits_then_checker_approves(client):
    r = call(client, "post", "/las/applications/88/actions", json={"role": "maker", "action": "submit", "by": "maker"})
    assert r.status_code == 200 and r.get_json()["queue"] == "checker" and status_of(client, 88) == "01"
    r = call(client, "post", "/las/applications/88/actions", json={"role": "checker", "action": "approve", "by": "checker"})
    # The checker's approval sets vendor.status to "approved" (waiting for LAS Central's agreement); the portal's stage is active.
    assert r.status_code == 200 and r.get_json()["stage"] == "active" and status_of(client, 88) == "approved"


def test_submit_and_approve_go_through_with_every_demat_and_bank_field_empty(client):
    # The Demat and Bank details are optional (2026-11-20): LAS asks for them later, before a sanction and before a drawdown.
    assert las_integration.MAKER_REQUIRED == ()
    db = sqlite3.connect(client.path)
    db.execute("UPDATE vendor SET demat_id = NULL, dp_id = NULL, bo_id = NULL, depository = NULL, account_holder_name = NULL, "
               "bank_name = NULL, branch_name = NULL, bank_account_no = NULL, ifsc_code = NULL WHERE vendor_id IN (84, 85)")
    db.commit()
    # 84 has none of them: the maker submits it, and it goes to the checker.
    r = call(client, "post", "/las/applications/84/actions", json={"role": "maker", "action": "submit", "by": "maker"})
    assert r.status_code == 200 and r.get_json()["queue"] == "checker" and status_of(client, 84) == "01"
    # 85 is with the checker and has none either: the approval succeeds, with no message about them.
    r = call(client, "post", "/las/applications/85/actions", json={"role": "checker", "action": "approve", "by": "checker"})
    assert r.status_code == 200 and "Demat" not in str(r.get_json()) and status_of(client, 85) == "approved"
    # The application as LAS reads it reports no "missing required" list (the edit tests below cover the maker still filling them in).
    body = call(client, "get", "/las/applications/84").get_json()
    assert not any("missing" in key or "required" in key for key in body)


def test_acting_out_of_turn_is_refused(client):
    r = call(client, "post", "/las/applications/84/actions", json={"role": "checker", "action": "approve"})
    assert r.status_code == 409 and status_of(client, 84) == "Pending"


def test_return_to_customer_records_the_flagged_fields(client):
    r = call(client, "post", "/las/applications/84/actions", json={
        "role": "maker", "action": "return", "by": "maker", "remark": "Please fix",
        "items": [{"reason_code": "PAN_INVALID", "remark": "Typo"}, {"field_key": "demat_id", "remark": "Wrong Demat ID"}],
    })
    assert r.status_code == 200 and status_of(client, 84) == "returned"
    db = sqlite3.connect(client.path)
    assert db.execute("SELECT rejected_by_role, rejected_by, overall_remark FROM vendor_rejection").fetchall() == [("maker", "maker", "Please fix")]
    assert db.execute("SELECT reason_code, field_key, field_label, remark FROM vendor_rejection_item ORDER BY item_id").fetchall() == [
        ("PAN_INVALID", "pan", "PAN", "Typo"), ("OTHER", "demat_id", "Demat ID", "Wrong Demat ID")]


@pytest.mark.parametrize("items, error", [([{"reason_code": "NOPE"}], "Unknown reason_code"), ([{"field_key": "demat_id"}], "remark is needed"),
                                          ([{"field_key": "password", "remark": "x"}], "Unknown field_key")])
def test_bad_return_items_change_nothing(client, items, error):
    r = call(client, "post", "/las/applications/84/actions", json={"role": "maker", "action": "return", "items": items})
    assert r.status_code == 400 and error in r.get_json()["error"] and status_of(client, 84) == "Pending"


def test_checker_returns_to_maker_and_rejects_with_remark_only(client):
    assert call(client, "post", "/las/applications/85/actions", json={"role": "checker", "action": "return", "to": "maker"}).status_code == 200
    assert status_of(client, 85) == "Pending"
    assert call(client, "post", "/las/applications/85/actions", json={"role": "maker", "action": "reject"}).status_code == 400
    assert call(client, "post", "/las/applications/85/actions", json={"role": "maker", "action": "reject", "remark": "Fraud"}).status_code == 200
    assert status_of(client, 85) == "Rejected"


def test_return_reasons(client):
    assert call(client, "get", "/las/return-reasons").get_json()[0]["reason_code"] == "PAN_INVALID"



@pytest.fixture
def editable(monkeypatch):
    """The maker's edit with the form's fields reduced to a few, the demat columns present, and the validator stubbed (its rules
    are tested with the customer's own submit): what these tests cover is which fields the maker may fill."""
    monkeypatch.setitem(las_integration.deps, "editable_fields", lambda: ["vendor_legal_name", "vendor_type", "pan", "gstin", "demat_id", "branch_name", "email"])
    monkeypatch.setitem(
        las_integration.deps,
        "normalise_values",
        lambda data: (
            {k: (v.strip() or None) if isinstance(v, str) else v for k, v in data.items() if k != "demat_id"},
            {k: v for k, v in data.items() if k == "demat_id"},
        ),
    )
    monkeypatch.setitem(las_integration.deps, "demat_columns", lambda: True)
    monkeypatch.setitem(las_integration.deps, "save_demat_fallback", lambda cursor, vendor_id, values: None)
    monkeypatch.setattr(las_integration.vendors, "_validate_vendor_values", lambda values, existing=None, draft=False: None)


def edit(client, vendor_id, values, by="maker1"):
    return call(client, "post", f"/las/applications/{vendor_id}/edit", json={"by": by, "values": values})


def value_of(client, vendor_id, column):
    return sqlite3.connect(client.path).execute(f"SELECT {column} FROM vendor WHERE vendor_id = ?", (vendor_id,)).fetchone()[0]


def test_maker_fills_an_empty_field_and_the_application_stays_with_the_maker(client, editable):
    r = edit(client, 84, {"branch_name": "Pune"})
    assert r.status_code == 200, r.get_json()
    assert r.get_json()["queue"] == "maker" and r.get_json()["changed"] == ["branch_name"]
    assert status_of(client, 84) == "Pending"
    assert value_of(client, 84, "branch_name") == "Pune"
    audit = sqlite3.connect(client.path).execute(
        "SELECT action, actor, before_value, after_value FROM audit_log WHERE entity_id = '84' AND action = 'maker_edited'"
    ).fetchall()
    assert audit == [("maker_edited", "maker", '{"branch_name": null}', '{"branch_name": "Pune", "by": "maker1"}')]


def test_a_field_the_customer_entered_cannot_be_changed(client, editable):
    r = edit(client, 84, {"demat_id": "99999999"})  # filled in by the customer
    assert r.status_code == 400 and "already have a value" in r.get_json()["error"] and "demat_id" in r.get_json()["error"]
    assert value_of(client, 84, "demat_id") == "12081600"


@pytest.mark.parametrize("field, value", [("vendor_legal_name", "Osprey Capital"), ("vendor_type", "Organization"), ("pan", "ABCDE1234Z"), ("gstin", "27ABCDE1234F1Z9")])
def test_identity_and_verified_fields_are_never_editable(client, editable, field, value):
    r = edit(client, 84, {field: value})
    assert r.status_code == 400 and "verified or entered by the customer" in r.get_json()["error"]
    assert sqlite3.connect(client.path).execute("SELECT COUNT(*) FROM audit_log WHERE action = 'maker_edited'").fetchone()[0] == 0


def test_only_the_maker_queue_can_be_edited(client, editable):
    r = edit(client, 85, {"branch_name": "Pune"})  # status 01: with the checker
    assert r.status_code == 409 and "not with the maker" in r.get_json()["error"]
    assert value_of(client, 85, "branch_name") == "Pune"  # unchanged


def test_the_email_and_unknown_fields_are_refused(client, editable):
    assert "cannot be edited here: email" in edit(client, 84, {"email": "new@x.test"}).get_json()["error"]
    assert "cannot be edited here: status" in edit(client, 84, {"status": "01"}).get_json()["error"]


def test_the_demat_fields_are_editable_without_the_demat_columns(client, monkeypatch):
    # The vendor table without demat_account.sql: the maker's demat values go to the audit_log fallback, not refused.
    from portal.api.onboarding import onboarding
    monkeypatch.setattr(onboarding, "_demat_columns", ())
    assert {"demat_id", "dp_id", "bo_id", "depository"} <= set(las_integration.deps["editable_fields"]())


def test_an_empty_value_for_an_empty_field_is_no_change(client, editable):
    r = edit(client, 84, {"branch_name": "  "})
    assert r.status_code == 400 and r.get_json()["error"] == "No changes to save."
    assert sqlite3.connect(client.path).execute("SELECT COUNT(*) FROM audit_log WHERE action = 'maker_edited'").fetchone()[0] == 0


def test_edit_needs_the_by_field_and_the_values(client, editable):
    assert call(client, "post", "/las/applications/84/edit", json={"values": {"branch_name": "Pune"}}).status_code == 400
    assert call(client, "post", "/las/applications/84/edit", json={"by": "maker1", "values": {}}).status_code == 400


# --- the application's documents: held in the database, read by LAS with the application (2026-11-20) -----------------------

PAN_BYTES = b"%PDF-1.4 pan " + bytes([0xFB, 0xFF, 0xFE, 0xFB, 0xEF])  # its base64 holds + and /, where base64url would hold - and _
AADHAAR_BYTES = b"%PDF-1.4 aadhaar scan"
HELD_TABLE = """CREATE TABLE onboarding_document (blob_name TEXT PRIMARY KEY, vendor_id INTEGER NOT NULL, metadata_json TEXT,
  size_bytes INTEGER NOT NULL, content BLOB NOT NULL, created_at DATETIME DEFAULT CURRENT_TIMESTAMP);"""


@pytest.fixture
def held(client, monkeypatch):
    """The real document export and release on the same throwaway database, with two files held for application 84."""
    db = sqlite3.connect(client.path)
    db.executescript(HELD_TABLE)
    db.close()
    monkeypatch.setattr(document_store, "get_connection", lambda: sqlite_db.Connection(client.path))
    monkeypatch.setitem(las_integration.deps, "documents", documents.documents_for_las)
    monkeypatch.setitem(las_integration.deps, "release_documents", documents.release_documents)
    store = document_store.DbContainer()
    for vendor, doc_type, name, content in ((84, "pan", "my pan.pdf", PAN_BYTES), (84, "aadhaar", "aadhaar.pdf", AADHAAR_BYTES), (85, "pan", "k-pan.pdf", PAN_BYTES)):
        store.upload_blob(f"vendor_{vendor}/{doc_type}_{name[:3].strip()}{vendor}.pdf", content, metadata={
            "vendor_id": str(vendor), "doc_type": doc_type, "original_name": name.replace(" ", "%20"), "uploaded_at": "now"})
    return client


def held_names(client, vendor_id):
    return [r[0] for r in sqlite3.connect(client.path).execute("SELECT blob_name FROM onboarding_document WHERE vendor_id = ? ORDER BY blob_name", (vendor_id,))]


def test_application_serves_each_document_with_its_file(held):
    docs = call(held, "get", "/las/applications/84").get_json()["documents"]
    assert [d["type"] for d in docs] == ["Aadhaar card", "PAN card"]
    for d in docs:
        assert set(d) == {"id", "type", "doc_type", "original_name", "size", "content_base64"}  # exactly this, no blob_name
        assert isinstance(d["id"], str) and d["id"]
        raw = base64.b64decode(d["content_base64"], validate=True)  # standard base64, padded
        assert d["size"] == len(raw)
        assert set(d["content_base64"]) <= set("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/=")
        assert base64.b64encode(raw).decode() == d["content_base64"]
    aadhaar, pan = docs
    assert (aadhaar["doc_type"], aadhaar["original_name"], base64.b64decode(aadhaar["content_base64"])) == ("D02", "aadhaar.pdf", AADHAAR_BYTES)
    assert (pan["doc_type"], pan["original_name"], base64.b64decode(pan["content_base64"])) == ("D01", "my pan.pdf", PAN_BYTES)
    assert "+" in pan["content_base64"] or "/" in pan["content_base64"]
    assert "blob_name" not in call(held, "get", "/las/applications/84").get_data(as_text=True)
    assert len({d["id"] for d in docs}) == 2  # stable and distinct: the same call gives the same ids
    assert [d["id"] for d in call(held, "get", "/las/applications/84").get_json()["documents"]] == [d["id"] for d in docs]


def test_the_list_carries_no_file_bytes(held):
    text = call(held, "get", "/las/applications?queue=all").get_data(as_text=True)
    assert "content_base64" not in text and "documents" not in text


def test_the_separate_document_route_is_gone(held):
    assert call(held, "get", "/las/applications/84/documents/content?blob_name=vendor_84/pan_my84.pdf").status_code == 404


def test_application_is_not_served_without_its_documents(client, monkeypatch):
    def broken(vendor_id):
        raise document_store.StorageError("storage down")

    monkeypatch.setitem(las_integration.deps, "documents", broken)
    r = call(client, "get", "/las/applications/84")
    assert r.status_code == 503 and "documents" in r.get_json()["error"] and "details" not in r.get_json()


def test_the_checkers_approval_releases_the_held_files_of_that_application_only(held):
    assert len(held_names(held, 85)) == 1 and len(held_names(held, 84)) == 2
    # A read, a maker action or a return keeps them: LAS copies them into SAP at the approval.
    call(held, "get", "/las/applications/85")
    assert len(held_names(held, 85)) == 1
    r = call(held, "post", "/las/applications/85/actions", json={"role": "checker", "action": "approve", "by": "checker"})
    assert r.status_code == 200 and status_of(held, 85) == "approved"
    assert held_names(held, 85) == [] and len(held_names(held, 84)) == 2


def test_a_release_that_fails_never_undoes_the_approval(held, monkeypatch):
    def broken(vendor_id):
        raise document_store.StorageError("storage down")

    monkeypatch.setitem(las_integration.deps, "release_documents", broken)
    r = call(held, "post", "/las/applications/85/actions", json={"role": "checker", "action": "approve", "by": "checker"})
    assert r.status_code == 200 and status_of(held, 85) == "approved" and len(held_names(held, 85)) == 1
