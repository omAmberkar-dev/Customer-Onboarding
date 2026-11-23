"""Demat details on a database without the demat columns (demat_account.sql not run): kept in audit_log and passed to LAS.

User, 2026-11-16: "even though it's not having the columns in fsnxt, pass those through the API, SAP has the fields".
"""
import json
import sqlite3

import pytest

import app as portal
from portal.api.onboarding import onboarding  # noqa: E402
from conftest import APP_MODULES, patch_app  # noqa: E402,F401
from portal.api.las import las_integration
from portal.core import sqlite_db

KEY = "test-las-key"
# The vendor table as on the dev database today: no demat_id / dp_id / bo_id / depository.
SCHEMA = """
CREATE TABLE vendor (vendor_id INTEGER PRIMARY KEY, email TEXT, vendor_legal_name TEXT, pan TEXT, gstin TEXT,
  status TEXT, submission_round INTEGER, submitted_at DATETIME, source TEXT, is_draft INTEGER, returned_at DATETIME);
CREATE TABLE audit_log (id INTEGER PRIMARY KEY AUTOINCREMENT, entity_type TEXT, entity_id TEXT, action TEXT, actor TEXT, before_value TEXT,
  after_value TEXT, created_at DATETIME DEFAULT CURRENT_TIMESTAMP);
INSERT INTO vendor VALUES (84, 'c@x.test', 'Osprey', 'ABCDE1234F', NULL, 'Pending', 1, '2026-10-27 14:53:45', 'self_service', 0, NULL);
"""
DEMAT = {"demat_id": "1208160000123456", "dp_id": "12081600", "bo_id": "1208160000123456", "depository": "CDSL"}


@pytest.fixture
def db(tmp_path, monkeypatch):
    path = tmp_path / "portal.db"
    con = sqlite3.connect(path)
    con.executescript(SCHEMA)
    con.close()
    connect = lambda: sqlite_db.Connection(path)  # noqa: E731
    patch_app(monkeypatch, "get_connection", connect)
    monkeypatch.setattr(las_integration, "get_connection", connect)
    patch_app(monkeypatch, "_demat_columns", ())  # the table has no demat columns
    monkeypatch.setitem(las_integration.deps, "profile_fields", lambda: ["vendor_id", "email", "vendor_legal_name", "pan", "gstin", "status", "submission_round", "submitted_at"])
    monkeypatch.setitem(las_integration.deps, "documents", lambda vendor_id: [])
    monkeypatch.setitem(las_integration.deps, "extra_details", onboarding.demat_fallback)
    monkeypatch.setenv("LAS_INTEGRATION_KEY", KEY)
    return path


def rows(path):
    return sqlite3.connect(path).execute("SELECT entity_id, action, after_value FROM audit_log ORDER BY id").fetchall()


def test_values_are_normalised_and_kept_in_audit_log(db):
    onboarding._save_demat_fallback(84, onboarding._demat_payload({"demat_id": " 12081600 00123456 ", "dp_id": "12081600",
                                                            "bo_id": "1208160000123456", "depository": "cdsl", "pan": "X"}))
    [(entity, action, after)] = rows(db)
    assert entity == "84" and action == onboarding.DEMAT_FALLBACK_ACTION
    assert json.loads(after) == DEMAT  # spaces removed, capitals, nothing but the four demat fields


def test_later_saves_win_field_by_field(db):
    onboarding._save_demat_fallback(84, {"demat_id": "OLD0000000000001", "dp_id": "12081600"})
    onboarding._save_demat_fallback(84, {"demat_id": DEMAT["demat_id"], "bo_id": DEMAT["bo_id"], "depository": "CDSL"})
    assert onboarding.demat_fallback(84) == DEMAT


def test_las_receives_the_demat_details(db):
    onboarding._save_demat_fallback(84, DEMAT)
    body = portal.app.test_client().get("/las/applications/84", headers={"X-LAS-Key": KEY}).get_json()
    assert {k: body["details"][k] for k in DEMAT} == DEMAT


def test_nothing_is_written_or_read_once_the_columns_exist(db, monkeypatch):
    patch_app(monkeypatch, "_demat_columns", tuple(DEMAT))
    onboarding._save_demat_fallback(84, DEMAT)
    assert rows(db) == [] and onboarding.demat_fallback(84) == {}


def test_an_unreadable_audit_log_gives_no_demat_rather_than_an_error(db, monkeypatch):
    sqlite3.connect(db).execute("DROP TABLE audit_log")
    assert onboarding.demat_fallback(84) == {}
