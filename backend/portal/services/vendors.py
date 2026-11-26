"""The customer (vendor) record: its fields, the rules a submitted application is held to, duplicate checks,
row serialisation and credentials. Shared by the onboarding, profile, account and invoice routes.

Moved out of app.py (2026-11-17 restructure); behaviour unchanged."""
import hashlib
import json
import os
import re
import secrets
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation

from mysql.connector import Error as MySQLError

from portal.core.db import get_connection
from portal.services import demat


# Deployed shared-services API (email + invoice OCR). Override with SHARED_SERVICES_URL in .env if needed.
SHARED_SERVICES_URL = os.getenv("SHARED_SERVICES_URL", "https://fs-quad-shared.azurewebsites.net").rstrip("/")
EMAIL_API_URL = f"{SHARED_SERVICES_URL}/api/email/send"
INVOICE_OCR_API_URL = f"{SHARED_SERVICES_URL}/api/invoice/ocr"
EMAIL_VERIFICATION_API_URL = f"{SHARED_SERVICES_URL}/api/email-verification"

# The portal's public address, for the links in emails (PORTAL_PUBLIC_URL; the Vite dev server when unset).
FRONTEND_BASE_URL = (os.getenv("PORTAL_PUBLIC_URL") or "http://localhost:5173").rstrip("/") + "/"
SUPPORT_EMAIL = "support@fourthsignal.com"
MAKER_EMAIL = "soham.m@fourthsignal.com"
REVIEW_DAYS = 3
# Where the business team reviews invoices (the enterprise app), for the link in the MSME invoice email.
ENTERPRISE_APP_URL = os.getenv("ENTERPRISE_APP_URL", FRONTEND_BASE_URL)
# Invoice from an MSME vendor: emailed to the groups wired to this event on the enterprise app's Configure Emails screen.
MSME_INVOICE_TEMPLATE = "invoice_msme_received"
MSME_EVENT_CODE = "INVOICE_MSME_RECEIVED"
MSME_PAYMENT_DAYS = 45
MAKER_VENDOR_ID = "maker"
# The credentials email is the same template that used to go out when a checker approved a vendor (it already
# carries the username, password and login link).
SIGNUP_CREDENTIALS_TEMPLATE = "vendor_account_onboarding"
SOURCE_SELF_SERVICE = "self_service"
STATUS_REGISTERED = "registered"
STATUS_PENDING = "Pending"
IST =timezone(timedelta(hours=5, minutes=30))

VENDOR_FIELDS = [
    "title",
    "name",
    "email",
    "contact_no",
    "vendor_legal_name",
    "vendor_type",
    "year_established",
    "currency",
    "registration_number",
    "msme_status",
    "udyam_number",
    "assigned_rm",
    "gstin",
    "pan",
    "aadhaar_no",
    "cin",
    "street",
    "city",
    "district",
    "region",
    "postal_code",
    "account_holder_name",
    "bank_name",
    "branch_name",
    "bank_account_no",
    "ifsc_code",
    "status",
]

VENDOR_RESPONSE_FIELDS = [
    "vendor_id",
    *VENDOR_FIELDS,
    "created_at",
    "updated_at",
    "sap_vendor",
    "source",
    "submission_round",
    "submitted_at",
    "returned_at",
    "correction_fields",
]

INVOICE_JSON_FIELDS = {
    "vendor_gstin_data",
    "customer_gstin_data",
    "matched_invoice_ids",
    "duplicate_reasons",
    "score_breakdown",
    "duplicate_check_data",
    "raw_response",
}

LINE_ITEM_JSON_FIELDS = {"raw_item_data"}

REQUIRED_FIELDS = [
    "vendor_legal_name",
    "email",
    "contact_no",
    "currency",
    "msme_status",
    "vendor_type",
    # No company registration number: removed from the Request Customer form (2026-11-17), as in LAS.
    "pan",
    "street",
    "city",
    "district",
    "region",
    "postal_code",
    # Bank details are optional on the Request Customer form (2026-11-17); a given account number is still checked below.
]


MSME_STATUSES = {"Registered", "Not registered", "Not applicable"}
# Relationship managers a vendor can be assigned to (the same list as the portal's "Assigned RM" dropdown).
ASSIGNED_RMS = {"Priya Nair", "Arjun Verma", "Kavita Rao"}
# Customer types (2026-10-28). A customer onboarded earlier may still hold an older type ("Private limited company"); it is only
# checked when it is changed, so that record is not blocked by itself.
VENDOR_TYPES = {"Individual", "Organization"}
# THE ONE SWITCH for the key individuals exemption (key individuals feature guide, A3 / B3 / C6): a customer that arrived from LAS (its source is
# not self_service), where partners / directors / co-parceners / trustees are not collected yet, is not asked for them. Set it to False, here
# and nowhere else, once LAS collects them; every such customer then needs at least one verified key individual like any other.
EXEMPT_LAS_ARRIVALS = True
# THE ONE SWITCH that makes the legal entity type required of an Organization on submit. Off until the form asks for it (the form's field ships with
# the key individuals step); with it off a customer without one simply has no key individuals step and the unmapped checklist.
REQUIRE_LEGAL_ENTITY_TYPE = False


def cin_applies(msme_status, vendor_type=None):
    """The CIN is asked for, and required, unless the customer is a registered MSME, who gives the Udyam number instead. The
    same for every customer type (2026-11-16: only the field the MSME status calls for is shown; this replaces the 2026-11-15
    rule that an Organization always gives its CIN). `vendor_type` is kept for callers and ignored."""
    return msme_status != "Registered"


def clear_hidden_msme_fields(values, msme_status):
    """Drop the field the MSME status does not call for, so a value left over from an earlier choice is neither validated nor
    stored: a registered MSME keeps only its Udyam number, any other status only its CIN."""
    if msme_status == "Registered":
        values["cin"] = None
    else:
        values["udyam_number"] = None
    return values


def is_organization(vendor_type):
    return str(vendor_type or "").strip() == "Organization"


def is_individual(vendor_type):
    return str(vendor_type or "").strip() == "Individual"


# An Individual gives a date of birth and must be at least this old (LAS vendor-request-rules.mjs MIN_AGE, 2026-11-02).
MIN_AGE = 21


def iso_date(value):
    """A date as "YYYY-MM-DD", from that form (or a date / datetime) or DD-MM-YYYY / DD/MM/YYYY (how an Aadhaar record may give
    it); "" for anything else or a day that does not exist. The same reading as LAS's isoDate."""
    if isinstance(value, datetime):
        return value.date().isoformat()
    if isinstance(value, date):
        return value.isoformat()
    text = str(value or "").strip()
    match = re.match(r"^(\d{4})-(\d{2})-(\d{2})", text) or re.fullmatch(r"(\d{2})[-/](\d{2})[-/](\d{4})", text)
    if not match:
        return ""
    year, month, day = match.groups() if len(match.group(1)) == 4 else (match.group(3), match.group(2), match.group(1))
    try:
        return date(int(year), int(month), int(day)).isoformat()
    except ValueError:
        return ""


def birth_date_problem(value, today=None):
    """An Individual's date of birth: what is wrong with it, or "" (valid, not in the future, at least MIN_AGE years old)."""
    birth = iso_date(value)
    if not birth:
        return "Enter a valid date of birth"
    today = today or datetime.now(IST).date()
    born = date.fromisoformat(birth)
    if born > today:
        return "The date of birth cannot be in the future"
    age = today.year - born.year - ((today.month, today.day) < (born.month, born.day))
    if age < MIN_AGE:
        return f"The customer must be at least {MIN_AGE} years old"
    return ""


def pan_optional(vendor_type, legal_entity_type):
    """An Organization whose legal entity type is "Other" is not required to give a PAN (human, 2026-11-25); a PAN given is still checked."""
    return is_organization(vendor_type) and str(legal_entity_type or "").strip().lower() == "other"


def mandatory_document_types(vendor_type, legal_entity_type=None):
    """The supporting document an application cannot be submitted without (2026-11-17, as LAS): an Individual's Aadhaar
    card, an Organization's PAN card and GST registration certificate (2026-11-25; no PAN card when its legal entity type is Other);
    the rest are optional. No customer type yet: none."""
    if is_individual(vendor_type):
        return ["aadhaar"]
    if not is_organization(vendor_type):
        return []
    return ["gstin"] if pan_optional(vendor_type, legal_entity_type) else ["pan", "gstin"]


def _clean_tax_id(value):
    """Strip stray leading punctuation OCR sometimes captures (e.g. ':29AAD...')."""
    if not isinstance(value, str):
        return value
    return value.strip().lstrip(":;.- 	").strip() or None


# Who holds a PAN or an email. A PAN is claimed only by a SUBMITTED application: not a maker's saved draft (is_draft = 1), not a vendor
# who has only signed up and is still filling the form ('registered'), not a rejected one. The email is the login, so any real account
# holds it (a signed-up 'registered' vendor included), but not a maker's draft or a rejected application.
PAN_CLAIMED_SQL = "is_draft = 0 AND LOWER(status) NOT IN ('registered', 'rejected')"
EMAIL_HELD_SQL = "is_draft = 0 AND LOWER(status) <> 'rejected'"


def pan_duplicate_check_enabled():
    """Whether a PAN already held by a submitted vendor is refused (VENDOR_PAN_DUPLICATE_CHECK: true / 1 / yes / on).

    TODO: re-enable after testing. It is OFF by default for now (testing and demos reuse one vendor's PAN); the email checks, the PAN / GSTIN /
    Aadhaar verification and the PAN-belongs-to-GSTIN checks are not affected by this switch."""
    return (os.getenv("VENDOR_PAN_DUPLICATE_CHECK") or "").strip().lower() in ("1", "true", "yes", "on")


def _find_duplicate_identity(values, exclude_vendor_id=None):
    """Return a message if the PAN or email in `values` already belongs to another vendor."""
    checks = [
        ("pan", "PAN", lambda v: str(v).strip().upper(), "UPPER(TRIM(pan))", PAN_CLAIMED_SQL),
        ("email", "email", lambda v: str(v).strip().lower(), "LOWER(TRIM(email))", EMAIL_HELD_SQL),
    ]
    conn = cursor = None
    try:
        conn = get_connection()
        cursor = conn.cursor(dictionary=True)
        for field, label, normalise, column_sql, holds_sql in checks:
            if not values.get(field) or not str(values[field]).strip():
                continue
            if field == "pan" and not pan_duplicate_check_enabled():
                continue  # TODO: re-enable after testing
            cursor.execute(
                f"SELECT vendor_id FROM vendor WHERE {column_sql} = %s AND vendor_id <> %s AND {holds_sql} LIMIT 1",
                (normalise(values[field]), exclude_vendor_id if exclude_vendor_id is not None else -1),
            )
            if cursor.fetchone():
                return f"A customer with this {label} already exists."
    except MySQLError:
        return None  # the INSERT below will surface a real database problem
    finally:
        if cursor is not None:
            cursor.close()
        if conn is not None:
            conn.close()
    return None


def _validate_vendor_values(values, existing=None, draft=False):
    """Return an error message for invalid vendor data, or None.

    `draft`: saving progress, not submitting. Only what would break the database is refused (the CIN / Udyam lengths); the business
    rules (required, allowed values, Udyam when registered, CIN when not) are enforced when the application is submitted.

    `values` holds the fields being written; `existing` is the stored row (PATCH)
    so cross-field rules can see the final state.
    """
    def changed(field):
        return field in values and str(values[field] or "").strip() != str((existing or {}).get(field) or "").strip()

    for field in REQUIRED_FIELDS:
        if not draft and field in values and not str(values[field] or "").strip():
            return f"{field} cannot be empty"

    if not draft and values.get("msme_status") and values["msme_status"] not in MSME_STATUSES:
        return "msme_status must be one of: " + ", ".join(sorted(MSME_STATUSES))
    if not draft and values.get("vendor_type") and values["vendor_type"] not in VENDOR_TYPES and (existing is None or changed("vendor_type")):
        return "vendor_type is not a recognised value"
    if not draft and values.get("assigned_rm") and values["assigned_rm"] not in ASSIGNED_RMS:
        return "assigned_rm is not a recognised value"

    final = {**(existing or {}), **values}
    if not draft and final.get("msme_status") == "Registered" and not str(final.get("udyam_number") or "").strip():
        return "udyam_number is required when msme_status is Registered"
    cin = str(final.get("cin") or "").strip()
    vendor_type = final.get("vendor_type")
    # On a profile update only a changed MSME status, CIN or customer type is held to this, so an older record without a CIN can
    # still update the rest.
    if (not draft and cin_applies(final.get("msme_status"), vendor_type) and not cin
            and (existing is None or changed("msme_status") or changed("cin") or changed("vendor_type"))):
        return "cin is required when msme_status is not Registered"
    # CIN is a 21-character code and the Udyam number column holds 30: anything else would only fail in the database.
    if cin and not re.fullmatch(r"[A-Za-z0-9]{21}", cin):
        return "cin must be a 21-character CIN"
    if len(str(final.get("udyam_number") or "").strip()) > 30:
        return "udyam_number is too long"
    # What the customer type asks for (LAS vendor-request-rules.mjs, 2026-11-02 and 2026-11-15): an Organization gives its GSTIN
    # and year of establishment, and no Aadhaar; an Individual its Aadhaar number (and, on submit, a date of birth). As with the
    # CIN, a profile update is only held to them when it changes the type or the field itself.
    def type_rule(field):
        return not draft and (existing is None or changed("vendor_type") or changed(field))

    if is_organization(vendor_type):
        if type_rule("gstin") and not str(final.get("gstin") or "").strip():
            return "gstin is required for an Organization"
        if type_rule("year_established") and not str(final.get("year_established") or "").strip():
            return "year_established is required for an Organization"
    if is_individual(vendor_type) and type_rule("aadhaar_no") and not str(final.get("aadhaar_no") or "").strip():
        return "aadhaar_no is required for an Individual"
    year = str(final.get("year_established") or "").strip()
    if (not draft and year and not is_individual(vendor_type) and (existing is None or changed("year_established"))
            and not (re.fullmatch(r"\d{4}", year) and 1800 <= int(year) <= datetime.now(IST).year)):
        return "year_established must be a valid year"
    # The date of birth is the onboarding form's alone (not a profile field): a draft keeps only a real date (the column is a DATE),
    # and the submit checks an Individual's, when one is given.
    birth = final.get("date_of_birth")
    if "date_of_birth" in values and str(birth or "").strip() and not iso_date(birth):
        return "date_of_birth must be a valid date (YYYY-MM-DD)"
    # Optional since 2026-11-17 (as LAS): checked only when given.
    if not draft and existing is None and is_individual(vendor_type) and str(birth or "").strip():
        problem = birth_date_problem(birth)
        if problem:
            return problem
    # The bank details are optional (2026-11-20, LAS asks for them before a drawdown), but one that is given must be well formed. The
    # vendor is created in SAP from the account number, whose BankAccount holds 18 characters: a longer or non-numeric one is refused
    # there. Checked on submit and on a change request (when the value is being written), not on a draft, which may be partial.
    account = str(values.get("bank_account_no") or "").strip()
    if not draft and account and not re.fullmatch(r"\d{6,17}", account):
        return "bank_account_no must be 6 to 17 digits (digits only)"
    ifsc = str(values.get("ifsc_code") or "").strip()
    if not draft and ifsc and not re.fullmatch(r"[A-Z]{4}0[A-Z0-9]{6}", ifsc):
        return "ifsc_code must be a valid IFSC, e.g. HDFC0001234"
    return demat.validation_error(final, draft=draft)


def _serialize_row(row, json_fields=()):
    """Convert DB-native types (Decimal, date/datetime, JSON text) to JSON-safe values."""
    serialized = {}
    for key, value in row.items():
        if key in json_fields and isinstance(value, (str, bytes, bytearray)):
            try:
                serialized[key] = json.loads(value)
            except (TypeError, ValueError):
                serialized[key] = value
        elif isinstance(value, Decimal):
            serialized[key] = float(value)
        elif isinstance(value, (datetime, date)):
            serialized[key] = value.isoformat()
        else:
            serialized[key] = value
    return serialized


def _decimal_value(value):
    """Convert OCR currency, percentage, and number strings to Decimal."""
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float, Decimal)):
        return Decimal(str(value))

    text = str(value).strip()
    if not text:
        return None

    negative = text.startswith("(") and text.endswith(")")
    normalized = re.sub(r"[^0-9.\-]", "", text.replace(",", ""))
    if not normalized or normalized in {"-", ".", "-."}:
        return None
    try:
        result = Decimal(normalized)
        return -result if negative and result > 0 else result
    except InvalidOperation:
        return None


def _date_value(value):
    if not value:
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    try:
        return date.fromisoformat(str(value).strip()[:10])
    except ValueError:
        return None


def _datetime_value(value):
    if not value:
        return None
    if isinstance(value, datetime):
        parsed = value
    else:
        try:
            parsed = datetime.fromisoformat(str(value).strip().replace("Z", "+00:00"))
        except ValueError:
            return None
    if parsed.tzinfo is not None:
        parsed = parsed.astimezone(timezone.utc).replace(tzinfo=None)
    return parsed


def _json_value(value):
    return json.dumps(value, default=str, ensure_ascii=False)


# SAP stores this value in the document's Reference field (BKPF-XBLNR), which is only 16
# characters wide — anything longer is silently cut off in SAP (FB03 showed every invoice as
# "INV-20261001-000"). The reference is therefore built to always fit in 16 characters, so the
# value shown in the app is exactly what SAP stores.
SAP_REFERENCE_MAX_LENGTH = 16


def _generate_invoice_reference(invoice_id):
    """Reference that traces an invoice from upload to its SAP posting:
    INV + YYMMDD + 7-digit invoice id (e.g. INV2610010000032), 16 characters."""
    return f"INV{datetime.now(IST).strftime('%y%m%d')}{int(invoice_id):07d}"


def _normalized_invoice_number(value):
    if not value:
        return None
    return re.sub(r"[^A-Z0-9]", "", str(value).upper()) or None


def generate_unique_password(cursor):
    """Return a six-digit password and its unused SHA-256 hash."""
    for _ in range(100):
        password = f"{secrets.randbelow(1_000_000):06d}"
        password_hash = hashlib.sha256(password.encode("utf-8")).hexdigest()

        cursor.execute(
            "SELECT 1 FROM vendor WHERE password = %s LIMIT 1",
            (password_hash,),
        )
        if cursor.fetchone() is None:
            return password, password_hash

    raise RuntimeError("Unable to generate a unique vendor password")


# No look-alike characters (0/O, 1/l/I), since the vendor types this password in from an email.
_PASSWORD_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnpqrstuvwxyz23456789"


def generate_password():
    """A random 10-character password and its SHA-256 hash (the hash format login and the maker/checker app share)."""
    password = "".join(secrets.choice(_PASSWORD_ALPHABET) for _ in range(10))
    return password, hashlib.sha256(password.encode("utf-8")).hexdigest()
