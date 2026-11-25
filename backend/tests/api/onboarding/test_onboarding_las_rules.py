"""The onboarding submit held to LAS's current Customer Creation Request rules (2026-11-11 to 2026-11-15), through the real endpoints
on the lifecycle's throwaway SQLite database (test_application_lifecycle.py):

- an Organization gives its GSTIN and year of establishment, and no Aadhaar;
- the MSME status decides, for every customer type, between the Udyam number (Registered) and the CIN (any other status): only
  that one is required, and the other is dropped on submit (2026-11-16, replacing "an Organization always gives its CIN");
- an Individual gives an Aadhaar number and a date of birth at least 21 years ago that matches the Aadhaar record;
- an Individual's Aadhaar card, or an Organization's PAN card, must be uploaded before submitting (when document storage is configured);
- the date of birth (optional) is saved, returned and shown to LAS once date_of_birth.sql has run, and checked when given.
"""
import sqlite3

import pytest

import app as portal
from portal.api.onboarding import onboarding  # noqa: E402
from conftest import APP_MODULES, patch_app  # noqa: E402,F401
from portal.integrations import verification
from test_application_lifecycle import DETAILS, DUMP, build_database, life, submit  # noqa: F401 - `life` is the fixture
from test_documents import Blob, Container

PERSON = {"vendor_type": "Individual", "aadhaar_no": "234567890123", "date_of_birth": "1990-04-12", "gstin": None,
          "year_established": None, "msme_status": "Not registered", "udyam_number": None, "cin": "U74999MH2011PTC000042"}


def signed_in(life, email="rules@example.test"):
    vid = life.signup(email)
    return vid, life.login(email)


@pytest.fixture(autouse=True)
def no_birth_date_column(monkeypatch):
    # Worked out from each test's database (the lifecycle's has no date_of_birth column), and put back afterwards.
    patch_app(monkeypatch, "_birth_date_columns", ())


def test_an_organization_needs_its_gstin_and_year(life):
    _, headers = signed_in(life)
    r = submit(life, headers, gstin=None)
    assert (r.status_code, r.get_json()["error"]) == (400, "gstin is required for an Organization")
    r = submit(life, headers, year_established=None)
    assert (r.status_code, r.get_json()["error"]) == (400, "year_established is required for an Organization")
    assert submit(life, headers, cin=None).status_code == 200  # a registered MSME Organization gives no CIN (2026-11-16)


def test_a_registered_msme_gives_only_its_udyam_number(life):
    # Every customer type: the Udyam number is required, and a CIN left from an earlier choice (even an invalid one) is dropped.
    for email, details in (("org@example.test", {}), ("person@example.test", {**PERSON, "msme_status": "Registered"})):
        vid, headers = signed_in(life, email)
        r = submit(life, headers, **{**details, "udyam_number": None})
        assert (r.status_code, r.get_json()["error"]) == (400, "udyam_number is required when msme_status is Registered")
        r = submit(life, headers, **{**details, "udyam_number": "UDYAM-MH-01-0000042", "cin": "STALE"})
        assert r.status_code == 200, r.get_json()
        assert life.one("SELECT cin, udyam_number FROM vendor WHERE vendor_id = ?", (vid,)) == {"cin": None, "udyam_number": "UDYAM-MH-01-0000042"}


@pytest.mark.parametrize("status", ["Not registered", "Not applicable"])
def test_any_other_msme_status_gives_only_its_cin(life, status):
    for email, details in (("org@example.test", {}), ("person@example.test", PERSON)):
        vid, headers = signed_in(life, email)
        r = submit(life, headers, **{**details, "msme_status": status, "cin": None})
        assert (r.status_code, r.get_json()["error"]) == (400, "cin is required when msme_status is not Registered")
        r = submit(life, headers, **{**details, "msme_status": status, "cin": "U123"})
        assert (r.status_code, r.get_json()["error"]) == (400, "cin must be a 21-character CIN")
        r = submit(life, headers, **{**details, "msme_status": status, "cin": "U74999MH2011PTC000042", "udyam_number": "UDYAM-MH-01-0000042"})
        assert r.status_code == 200, r.get_json()
        assert life.one("SELECT cin, udyam_number FROM vendor WHERE vendor_id = ?", (vid,)) == {"cin": "U74999MH2011PTC000042", "udyam_number": None}


def test_a_hidden_field_saved_in_a_draft_is_dropped_on_submit_even_when_the_status_is_not_resent(life):
    vid, headers = signed_in(life)
    assert life.client.put("/vendors/me/draft", headers=headers, json={"msme_status": "Registered", "udyam_number": "UDYAM-MH-01-0000042"}).status_code == 200
    with life.db() as conn:  # a CIN left on the row from an earlier choice
        conn.execute("UPDATE vendor SET cin = ? WHERE vendor_id = ?", ("U74999MH2011PTC000042", vid))
    details = {key: value for key, value in DETAILS.items() if key not in ("msme_status", "cin", "udyam_number")}
    r = life.client.post("/vendors/me/submit", headers=headers, json={"details": details})
    assert r.status_code == 200, r.get_json()
    assert life.one("SELECT cin, udyam_number FROM vendor WHERE vendor_id = ?", (vid,)) == {"cin": None, "udyam_number": "UDYAM-MH-01-0000042"}


def test_an_individual_needs_an_aadhaar_number_and_a_date_of_birth_21_years_ago(life, monkeypatch):
    vid, headers = signed_in(life)
    seen = []
    monkeypatch.setattr(verification, "enforce_on_submit", lambda values: seen.append(dict(values)))
    r = submit(life, headers, **{**PERSON, "aadhaar_no": None})
    assert (r.status_code, r.get_json()["error"]) == (400, "aadhaar_no is required for an Individual")
    # A missing date of birth is no longer refused (optional since 2026-11-17, checked only when given: test_customer_fields).
    r = submit(life, headers, **{**PERSON, "date_of_birth": "2010-01-01"})
    assert (r.status_code, r.get_json()["error"]) == (400, "The customer must be at least 21 years old")
    assert not seen  # refused before the verification service is asked
    r = submit(life, headers, **PERSON)
    assert r.status_code == 200, r.get_json()
    # Without the column the date is not kept, but the verification still compared it with the Aadhaar record.
    assert seen[-1]["date_of_birth"] == "1990-04-12" and seen[-1]["vendor_type"] == "Individual"
    assert "date_of_birth" not in life.client.get("/vendors/me", headers=headers).get_json()
    assert life.one("SELECT gstin, year_established FROM vendor WHERE vendor_id = ?", (vid,)) == {"gstin": None, "year_established": None}


def test_the_mandatory_documents_must_be_uploaded(life, monkeypatch):
    vid, headers = signed_in(life)
    container = Container(Blob(f"vendor_{vid}/bank_a.pdf", "bank"))
    patch_app(monkeypatch, "_docs_container", lambda: container)
    # An Individual's mandatory document is the Aadhaar card alone (2026-11-17, vendors.mandatory_document_types).
    r = submit(life, headers, **PERSON)
    assert r.status_code == 400
    assert r.get_json() == {"error": "Attach the Aadhaar Card before submitting: it is mandatory.", "field": "documents"}
    # A PAN card does not stand in for the Aadhaar card of an Individual.
    container.blobs[f"vendor_{vid}/pan_b.pdf"] = Blob(f"vendor_{vid}/pan_b.pdf", "pan")
    r = submit(life, headers, **PERSON)
    assert r.get_json()["error"] == "Attach the Aadhaar Card before submitting: it is mandatory."
    # An Organization gives its PAN card and its GST registration certificate (2026-11-25), and no Aadhaar card.
    r = submit(life, headers)
    assert (r.status_code, r.get_json()) == (400, {"error": "Attach the GST registration certificate before submitting: it is mandatory.", "field": "documents"})
    container.blobs[f"vendor_{vid}/gstin_c.pdf"] = Blob(f"vendor_{vid}/gstin_c.pdf", "gstin")
    assert submit(life, headers).status_code == 200
    assert life.one("SELECT status FROM vendor WHERE vendor_id = ?", (vid,)) == {"status": "Pending"}


def test_switching_from_organization_to_individual_makes_the_aadhaar_card_mandatory_again(life, monkeypatch):
    vid, headers = signed_in(life)
    container = Container(Blob(f"vendor_{vid}/pan_a.pdf", "pan"))
    patch_app(monkeypatch, "_docs_container", lambda: container)
    # Saved as an Organization (no Aadhaar card needed), then submitted as an Individual: the type sent is the one that counts.
    assert life.client.put("/vendors/me/draft", headers=headers, json={"vendor_type": "Organization"}).status_code == 200
    r = submit(life, headers, **PERSON)
    assert (r.status_code, r.get_json()) == (400, {"error": "Attach the Aadhaar Card before submitting: it is mandatory.", "field": "documents"})
    # The type saved in the draft counts when the form does not resend it.
    assert life.client.put("/vendors/me/draft", headers=headers, json={"vendor_type": "Individual"}).status_code == 200
    r = life.client.post("/vendors/me/submit", headers=headers, json={"details": {k: v for k, v in {**DETAILS, **PERSON}.items() if k != "vendor_type"}})
    assert r.get_json()["error"] == "Attach the Aadhaar Card before submitting: it is mandatory."
    assert life.one("SELECT status FROM vendor WHERE vendor_id = ?", (vid,))["status"] != "Pending"
    container.blobs[f"vendor_{vid}/aadhaar_a.pdf"] = Blob(f"vendor_{vid}/aadhaar_a.pdf", "aadhaar")
    assert submit(life, headers, **PERSON).status_code == 200


def test_storage_that_cannot_be_read_does_not_stop_the_submit(life, monkeypatch):
    _, headers = signed_in(life)

    class Down:
        def list_blobs(self, **_):
            raise RuntimeError("storage down")

    patch_app(monkeypatch, "_docs_container", lambda: Down())
    assert submit(life, headers, **PERSON).status_code == 200


@pytest.fixture
def life_with_birth_dates(tmp_path, monkeypatch, life):
    """The lifecycle's database, rebuilt with date_of_birth.sql applied."""
    dump = DUMP.replace("`year_established` varchar(4) DEFAULT NULL,", "`year_established` varchar(4) DEFAULT NULL,\n  `date_of_birth` date DEFAULT NULL,")
    assert dump != DUMP
    life.path.unlink()
    from scripts import import_sqlite
    (tmp_path / "dob.sql").write_text(dump, encoding="utf-8")
    import_sqlite.build(tmp_path / "dob.sql", life.path)
    patch_app(monkeypatch, "_demat_columns", None)
    return life


def test_with_the_column_the_date_of_birth_is_saved_returned_and_shown_to_las(life_with_birth_dates):
    life = life_with_birth_dates
    vid, headers = signed_in(life)
    assert onboarding._birth_date_fields() == ("date_of_birth",)
    r = life.client.put("/vendors/me/draft", headers=headers, json={"vendor_type": "Individual", "date_of_birth": "12/04/1990"})
    assert r.status_code == 200 and r.get_json()["date_of_birth"] == "1990-04-12"
    r = life.client.put("/vendors/me/draft", headers=headers, json={"date_of_birth": "31-02-1990"})
    assert (r.status_code, r.get_json()["error"]) == (400, "date_of_birth must be a valid date (YYYY-MM-DD)")
    # The saved date counts on submit even when the form leaves it out.
    details = {key: value for key, value in PERSON.items() if key != "date_of_birth"}
    assert submit(life, headers, **details).status_code == 200
    application = life.las("get", f"/las/applications/{vid}").get_json()
    assert application["details"]["date_of_birth"] == "1990-04-12"
    with sqlite3.connect(life.path) as conn:
        snapshot = conn.execute("SELECT details_json FROM vendor_submission WHERE vendor_id = ?", (vid,)).fetchone()[0]
    assert '"date_of_birth": "1990-04-12"' in snapshot


def test_the_aadhaar_check_says_whether_the_date_of_birth_matches(life, monkeypatch):
    _, headers = signed_in(life)
    record = {"birth_date": "12-04-1990", "name": "A Person"}
    monkeypatch.setattr(verification, "call", lambda service, value: {"verified": True, "message": "", "data": record})
    verify = lambda **body: life.client.post("/vendors/verify/aadhaar", headers=headers, json={"value": "2345 6789 0123", **body}).get_json()  # noqa: E731
    assert verify(date_of_birth="1990-04-12") == {"verified": True, "message": "Aadhaar number verified.", "birth_date_match": True}
    assert verify(date_of_birth="1990-04-13")["birth_date_match"] is False
    assert verify()["birth_date_match"] is None  # no date entered: nothing to compare
    # The record's own date never reaches the browser.
    assert "1990" not in str(verify(date_of_birth="1991-01-01"))


def test_the_submit_refuses_a_date_of_birth_that_is_not_the_aadhaar_records(monkeypatch):
    monkeypatch.setattr(verification, "call", lambda service, value: {"verified": True, "message": "", "data": {"birth_date": "1990-04-12"}})
    person = {"pan": "ABCDE1234F", "aadhaar_no": "234567890123", "vendor_type": "Individual"}
    assert verification.enforce_on_submit({**person, "date_of_birth": "1990-04-12"}) is None
    assert verification.enforce_on_submit({**person, "date_of_birth": "1991-04-12"}) == ("The date of birth does not match the Aadhaar record.", 422)
    # An Organization's Aadhaar (optional) is verified, but no date of birth is compared.
    assert verification.enforce_on_submit({**person, "vendor_type": "Organization", "date_of_birth": "1991-04-12"}) is None
    # A record without a date of birth gives nothing to compare (LAS aadhaarBirthMismatch).
    monkeypatch.setattr(verification, "call", lambda service, value: {"verified": True, "message": "", "data": {}})
    assert verification.enforce_on_submit({**person, "date_of_birth": "1991-04-12"}) is None


def test_the_resubmit_is_held_to_the_mandatory_documents_but_a_draft_never_is(life, monkeypatch):
    vid, headers = signed_in(life)
    container = Container(Blob(f"vendor_{vid}/pan_a.pdf", "pan"), Blob(f"vendor_{vid}/aadhaar_a.pdf", "aadhaar"))
    patch_app(monkeypatch, "_docs_container", lambda: container)
    assert submit(life, headers, **PERSON).status_code == 200
    r = life.act(vid, role="maker", action="return", by="Maker Mia", remark="Please upload a clearer Aadhaar card.",
                 items=[{"reason_code": "PAN_INVALID", "remark": "Unreadable"}])
    assert r.status_code == 200, r.get_json()
    headers = life.login("rules@example.test")
    container.blobs.pop(f"vendor_{vid}/aadhaar_a.pdf")
    # Saving progress is never held back for a document.
    assert life.client.put("/vendors/me/draft", headers=headers, json={"branch_name": "Fort"}).status_code == 200
    r = submit(life, headers, **PERSON)
    assert (r.status_code, r.get_json()["error"]) == (400, "Attach the Aadhaar Card before submitting: it is mandatory.")
    assert life.one("SELECT status FROM vendor WHERE vendor_id = ?", (vid,)) == {"status": "returned"}
    container.blobs[f"vendor_{vid}/aadhaar_b.pdf"] = Blob(f"vendor_{vid}/aadhaar_b.pdf", "aadhaar")
    assert submit(life, headers, **PERSON).status_code == 200
