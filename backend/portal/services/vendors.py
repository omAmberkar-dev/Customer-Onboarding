"""The customer (vendor) record's rules: its fields, what a submitted application is held to, duplicate checks and credentials. Shared
by the onboarding, profile and account routes. The record itself is SAP's T009 (services/sap_customers.py); nothing is stored here."""
import hashlib
import hmac
import os
import re
import secrets
from datetime import date, datetime, timedelta, timezone

from portal.services import demat


# Deployed shared-services API (email + invoice OCR). Override with SHARED_SERVICES_URL in .env if needed.
SHARED_SERVICES_URL = os.getenv("SHARED_SERVICES_URL", "https://fs-quad-shared.azurewebsites.net").rstrip("/")
EMAIL_API_URL = f"{SHARED_SERVICES_URL}/api/email/send"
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
# The credentials email is the same template that used to go out when a checker approved a vendor (it already
# carries the username, password and login link).
SIGNUP_CREDENTIALS_TEMPLATE = "vendor_account_onboarding"
# T009 Source for a customer who signed up in the portal (the old `source` text was "self_service"); any other value arrived from LAS.
SOURCE_SELF_SERVICE = "SELF_SERVICE"
# T009 PortalStatus codes under the names these always had: registered = 00 (signed up, form not submitted), Pending = 01 (with the maker).
STATUS_REGISTERED = "00"
STATUS_PENDING = "01"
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

# What a customer's own record carries to the browser (sap_customers.to_portal has more: SAP's own fields stay on the server). `status` is
# the T009 PortalStatus code; the screens branch on `stage`. `created_at` is T009 RegisteredAt.
VENDOR_RESPONSE_FIELDS = [
    "vendor_id",
    *VENDOR_FIELDS,
    "created_at",
    "source",
    "submission_round",
    "submitted_at",
    "returned_at",
]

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


def pan_duplicate_check_enabled():
    """Whether a PAN already held by another customer is refused. On unless VENDOR_PAN_SAP_CHECK is off (the one switch now that the check
    is a direct read of T009: the old portal-only VENDOR_PAN_DUPLICATE_CHECK is retired)."""
    from portal.services import pan_registry

    return pan_registry.sap_check_enabled()


def _find_duplicate_identity(values, exclude_vendor_id=None):
    """Return a message if the PAN or e-mail in `values` already belongs to another customer in SAP, else None.

    The e-mail is the login, so any live account holds it (a signed-up customer included, a rejected one not). A PAN is claimed only by a
    submitted application. SAP not answering raises pan_registry.PanCheckUnavailable / sap_client.SapError: a duplicate is never guessed free."""
    from portal.services import pan_registry, sap_customers

    own = str(exclude_vendor_id) if exclude_vendor_id is not None else None
    if str(values.get("email") or "").strip():
        found = sap_customers.by_email(values["email"])
        if found and found["vendor_id"] != own:
            return "A customer with this email already exists."
    if str(values.get("pan") or "").strip() and pan_duplicate_check_enabled():
        if pan_registry.taken(values["pan"], own):
            return "A customer with this PAN already exists."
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


# No look-alike characters (0/O, 1/l/I), since the customer types this password in from an email.
_PASSWORD_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnpqrstuvwxyz23456789"

# T009 PortalPwdHash is CHAR 128. A new hash is "scrypt$<log2 N>$<r>$<p>$<salt hex>$<hash hex>" (111 characters). The hash an existing customer
# has is the old unsalted SHA-256 hex (64 characters): it is still accepted, and replaced by a scrypt one at the next login (plan 17.1).
_SCRYPT = {"n_log2": 14, "r": 8, "p": 1}
_LEGACY_HASH = re.compile(r"^[0-9a-f]{64}$")


def hash_password(password):
    """The scrypt hash string kept in T009 PortalPwdHash."""
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(password.encode("utf-8"), salt=salt, n=1 << _SCRYPT["n_log2"], r=_SCRYPT["r"], p=_SCRYPT["p"], dklen=32)
    return f"scrypt${_SCRYPT['n_log2']}${_SCRYPT['r']}${_SCRYPT['p']}${salt.hex()}${digest.hex()}"


def verify_password(password, stored):
    """True when `password` is the one `stored` (a scrypt string or the legacy SHA-256 hex) was made from. Constant time."""
    stored = str(stored or "")
    if stored.startswith("scrypt$"):
        try:
            _, n_log2, r, p, salt, digest = stored.split("$")
            computed = hashlib.scrypt(password.encode("utf-8"), salt=bytes.fromhex(salt), n=1 << int(n_log2), r=int(r), p=int(p), dklen=len(digest) // 2)
            return hmac.compare_digest(computed.hex(), digest)
        except (ValueError, TypeError):
            return False
    if _LEGACY_HASH.match(stored):
        return hmac.compare_digest(hashlib.sha256(password.encode("utf-8")).hexdigest(), stored)
    return False


def needs_upgrade(stored):
    """True for a hash that should be replaced after a successful login: the legacy SHA-256 hex, or scrypt with weaker settings."""
    stored = str(stored or "")
    if not stored.startswith("scrypt$"):
        return True
    parts = stored.split("$")
    return len(parts) != 6 or parts[1:4] != [str(_SCRYPT["n_log2"]), str(_SCRYPT["r"]), str(_SCRYPT["p"])]


def generate_password():
    """A random 10-character password and its hash (hash_password's scrypt string)."""
    password = "".join(secrets.choice(_PASSWORD_ALPHABET) for _ in range(10))
    return password, hash_password(password)
