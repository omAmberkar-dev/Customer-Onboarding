"""Customer type (Individual or Organization) and what each gives, as LAS's Customer Creation Request asks (vendor-request-rules.mjs):
the Udyam number for a registered MSME and the CIN for any other MSME status, whatever the type (2026-11-16), an Organization's GSTIN
and year of establishment, an Individual's Aadhaar number and date of birth (at least 21 years old)."""
from datetime import date

import app as portal
from portal.api.onboarding import onboarding  # noqa: E402
from portal.services import vendors  # noqa: E402
from conftest import APP_MODULES, patch_app  # noqa: E402,F401

CIN = "U12345MH2014PTC123456"
BASE = {"vendor_type": "Organization", "msme_status": "Not registered", "cin": CIN, "gstin": "27ABCDE1234F1Z5", "year_established": "2014"}
PERSON = {"vendor_type": "Individual", "msme_status": "Not registered", "cin": CIN, "aadhaar_no": "234567890123", "date_of_birth": "1990-04-12"}


def check(values, existing=None):
    return vendors._validate_vendor_values(values, existing)


def test_only_individual_and_organization_are_customer_types():
    assert vendors.VENDOR_TYPES == {"Individual", "Organization"}
    assert check(PERSON) is None
    assert check(BASE) is None
    assert check({**BASE, "vendor_type": "Private limited company"}) == "vendor_type is not a recognised value"


def test_cin_is_required_unless_msme_registered():
    for status in ("Not registered", "Not applicable"):
        assert check({**PERSON, "msme_status": status, "cin": None}) == "cin is required when msme_status is not Registered"
    assert check({**PERSON, "msme_status": "Registered", "udyam_number": "UDYAM-MH-12-1234567", "cin": None}) is None
    assert check({**BASE, "cin": "U123"}) == "cin must be a 21-character CIN"
    # A saved draft may still be missing it.
    assert vendors._validate_vendor_values({**BASE, "cin": None}, draft=True) is None


def test_the_msme_status_alone_decides_between_cin_and_udyam_for_every_type():
    # 2026-11-16: Registered -> the Udyam number only; Not registered / Not applicable -> the CIN only. An Organization included.
    for vendor_type in ("Organization", "Individual", None):
        assert not vendors.cin_applies("Registered", vendor_type)
        assert vendors.cin_applies("Not registered", vendor_type) and vendors.cin_applies("Not applicable", vendor_type)
    registered = {**BASE, "msme_status": "Registered", "udyam_number": "UDYAM-MH-12-1234567"}
    assert check({**registered, "cin": None}) is None  # a registered Organization gives no CIN
    assert check({**registered, "udyam_number": None}) == "udyam_number is required when msme_status is Registered"
    assert check({**PERSON, "msme_status": "Registered", "udyam_number": None, "cin": None}) == "udyam_number is required when msme_status is Registered"
    for status in ("Not registered", "Not applicable"):
        assert check({**BASE, "msme_status": status, "cin": None}) == "cin is required when msme_status is not Registered"
        assert check({**BASE, "msme_status": status, "cin": "U123"}) == "cin must be a 21-character CIN"
        assert check({**BASE, "msme_status": status, "udyam_number": None}) is None


def test_the_field_the_msme_status_does_not_call_for_is_dropped(monkeypatch):
    patch_app(monkeypatch, "_demat_fields", lambda: ())  # both read the database's columns otherwise
    patch_app(monkeypatch, "_birth_date_fields", lambda: ())
    assert vendors.clear_hidden_msme_fields({"cin": CIN, "udyam_number": "U-1"}, "Registered") == {"cin": None, "udyam_number": "U-1"}
    for status in ("Not registered", "Not applicable", None):
        assert vendors.clear_hidden_msme_fields({"cin": CIN, "udyam_number": "U-1"}, status) == {"cin": CIN, "udyam_number": None}
    # The onboarding values drop it whatever the customer type.
    for vendor_type in ("Organization", "Individual"):
        values = onboarding._onboarding_values({"vendor_type": vendor_type, "msme_status": "Registered", "udyam_number": "U-1", "cin": "BAD"})
        assert values["cin"] is None and values["udyam_number"] == "U-1"
        values = onboarding._onboarding_values({"vendor_type": vendor_type, "msme_status": "Not applicable", "udyam_number": "U-1", "cin": CIN})
        assert values["udyam_number"] is None and values["cin"] == CIN


def test_an_organization_gives_its_gstin_and_year():
    assert check({**BASE, "gstin": None}) == "gstin is required for an Organization"
    assert check({**BASE, "year_established": None}) == "year_established is required for an Organization"
    assert check({**BASE, "year_established": "1700"}) == "year_established must be a valid year"
    assert check({**BASE, "year_established": str(date.today().year + 1)}) == "year_established must be a valid year"
    # No Aadhaar is asked of an Organization; a draft may still be missing the rest.
    assert check({**BASE, "aadhaar_no": None}) is None
    assert vendors._validate_vendor_values({**BASE, "gstin": None, "year_established": None}, draft=True) is None


def test_an_individual_gives_an_aadhaar_number_and_a_date_of_birth_at_least_21_years_ago():
    assert check({**PERSON, "aadhaar_no": None}) == "aadhaar_no is required for an Individual"
    # Optional since 2026-11-17 (as LAS): a missing date of birth is not refused, one given must be a real, valid age.
    assert check({**PERSON, "date_of_birth": None}) is None
    assert check({**PERSON, "date_of_birth": "1990-02-30"}) == "date_of_birth must be a valid date (YYYY-MM-DD)"
    assert check({**PERSON, "date_of_birth": "2099-01-01"}) == "The date of birth cannot be in the future"
    young = date.today().replace(year=date.today().year - 20).isoformat()
    assert check({**PERSON, "date_of_birth": young}) == "The customer must be at least 21 years old"
    # No GSTIN or year of establishment is asked of an Individual.
    assert check({**PERSON, "gstin": None, "year_established": None}) is None
    # A draft keeps only a real date, but need not have one yet.
    assert vendors._validate_vendor_values({**PERSON, "date_of_birth": None, "aadhaar_no": None}, draft=True) is None
    assert vendors._validate_vendor_values({"date_of_birth": "12/31/1990"}, draft=True) == "date_of_birth must be a valid date (YYYY-MM-DD)"


def test_dates_read_as_las_reads_them():
    assert vendors.iso_date("1990-04-12") == "1990-04-12"
    assert vendors.iso_date("12-04-1990") == vendors.iso_date("12/04/1990") == "1990-04-12"
    assert vendors.iso_date(date(1990, 4, 12)) == "1990-04-12"
    assert vendors.iso_date("1990-02-30") == vendors.iso_date("soon") == vendors.iso_date(None) == ""
    assert vendors.birth_date_problem("2005-11-16", today=date(2026, 11, 16)) == ""
    assert vendors.birth_date_problem("2005-11-17", today=date(2026, 11, 16)) == "The customer must be at least 21 years old"


def test_the_mandatory_documents_follow_the_customer_type():
    # 2026-11-17 (as LAS, vendors.mandatory_document_types): an Individual's Aadhaar card, an Organization's PAN card; the other is optional.
    assert vendors.mandatory_document_types("Individual") == ["aadhaar"]
    assert vendors.mandatory_document_types("") == []
    assert vendors.mandatory_document_types("Organization") == ["pan", "gstin"]
    # An Organization of legal entity type Other is not asked for a PAN card (2026-11-25).
    assert vendors.mandatory_document_types("Organization", "Other") == ["gstin"]
    assert vendors.mandatory_document_types("Organization", "LLP") == ["pan", "gstin"]
    assert vendors.pan_optional("Organization", "Other") and not vendors.pan_optional("Individual", "Other")


def test_an_older_record_is_not_blocked_by_itself_on_a_profile_update():
    old = {"vendor_type": "Private limited company", "msme_status": "Not registered", "cin": None}
    # Unchanged type and no CIN: the rest can still be updated.
    assert check({"vendor_type": "Private limited company", "msme_status": "Not registered", "city": "Pune"}, old) is None
    # Changing the type, or the MSME status, holds the change to the new rules.
    assert check({"vendor_type": "Partnership"}, old) == "vendor_type is not a recognised value"
    assert check({"msme_status": "Not applicable"}, old) == "cin is required when msme_status is not Registered"
    # An Organization approved before its GSTIN / year were mandatory can still change its city; changing the type to one holds it.
    org = {"vendor_type": "Organization", "msme_status": "Not registered", "cin": CIN, "gstin": None, "year_established": None}
    assert check({"city": "Pune"}, org) is None
    assert check({"vendor_type": "Organization"}, {**org, "vendor_type": "Individual"}) == "gstin is required for an Organization"
    # The date of birth is the onboarding form's: a profile update is never held to it.
    person = {"vendor_type": "Individual", "msme_status": "Not registered", "cin": CIN, "aadhaar_no": "234567890123"}
    assert check({"city": "Pune"}, person) is None
