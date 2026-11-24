"""PAN, GSTIN, Aadhaar, Udyam and bank-account verification through the third-party verification API (FS TPI).

The endpoint URLs live in verification_endpoints.json (service name -> URL), which is read on every request, so
they can be changed while the server is running. Set VERIFICATION_ENDPOINTS_FILE to use a different file.

The browser never sees the raw responses: the company name registered against a PAN / GSTIN and the address on an
Aadhaar stay on the server. Only the GSTIN result hands back what the form is allowed to fill in (legal name,
address, state, PIN, PAN); an Aadhaar is verified, and says only whether the form's date of birth matches its record.
"""
import json
import os
import re
from datetime import date
from pathlib import Path

import requests

ENDPOINTS_FILE = Path(os.getenv("VERIFICATION_ENDPOINTS_FILE") or Path(__file__).with_name("verification_endpoints.json"))
TIMEOUT_SECONDS = float(os.getenv("VERIFICATION_TIMEOUT_SECONDS", "10"))

PAN_RE = re.compile(r"^[A-Z]{5}[0-9]{4}[A-Z]$")
GSTIN_RE = re.compile(r"^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z]$")
AADHAAR_RE = re.compile(r"^[2-9][0-9]{11}$")
# A Udyam Registration Number: UDYAM-<state, 2 letters>-<district, 2 digits>-<7 digits>, e.g. UDYAM-MH-26-0012345.
UDYAM_RE = re.compile(r"^UDYAM-[A-Z]{2}-[0-9]{2}-[0-9]{7}$")
# A bank account number: 6 to 17 digits (the form's own rule, vendorRequestSchema.js and vendors.py).
BANK_RE = re.compile(r"^[0-9]{6,17}$")

# service -> (name of the field in the request body, normaliser, shape check, label)
SERVICES = {
    "PAN": ("pan", lambda v: str(v or "").strip().upper(), PAN_RE, "PAN"),
    "GSTIN": ("gstin", lambda v: str(v or "").strip().upper(), GSTIN_RE, "GSTIN"),
    "AADHAAR": ("aadhaar", lambda v: re.sub(r"\D", "", str(v or "")), AADHAAR_RE, "Aadhaar number"),
    # Udyam (2026-11-19): FS TPI is sent {"udyam_number": "UDYAM-XX-00-0000000"} and answers as for a PAN:
    # {"verified": bool, "message": str, "data": {...}}. Spaces are dropped, so "udyam-mh-26-0012345 " is the same number.
    "UDYAM": ("udyam_number", lambda v: re.sub(r"\s", "", str(v or "")).upper(), UDYAM_RE, "Udyam Registration Number"),
    # Bank account (2026-11-23): FS TPI /api/v1/verify/bank-account is sent {"account_number": "..."}.
    "BANK": ("account_number", lambda v: re.sub(r"\D", "", str(v or "")), BANK_RE, "Bank account number"),
}
# Udyam and bank-account answers carry the matching record(s) in "records" (not "data"). service -> (the field naming the number in
# a record, the field holding its status, which must read ACTIVE, and what to say when it does not)
RECORD_FIELDS = {
    "UDYAM": ("udyam_number", "registration_status", "This Udyam registration is not active."),
    "BANK": ("account_number", "account_status", "This bank account is not active."),
}
# Services that are checked only once their URL is in verification_endpoints.json: until a URL is added the number is neither
# verified nor required to be, and nothing is blocked (Udyam 2026-11-19; the bank account 2026-11-23). Neither field is mandatory
# on the form (the bank account is only needed at drawdown): they are verified only when filled in.
OPTIONAL_SERVICES = ("UDYAM", "BANK")
NOT_CONFIGURED_MESSAGE = "{label} verification is not available yet. You can continue without it."

UNAVAILABLE_MESSAGE = "Verification is unavailable right now. Please try again shortly."


def normalise(service, value):
    return SERVICES[service][1](value)


def is_well_formed(service, value):
    return bool(SERVICES[service][2].match(normalise(service, value)))


class VerificationUnavailable(Exception):
    """The verification service could not be reached or answered with something unusable."""


def _endpoint(service):
    try:
        endpoints = json.loads(ENDPOINTS_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError) as err:
        raise VerificationUnavailable(f"Could not read {ENDPOINTS_FILE.name}: {err}") from err
    url = endpoints.get(service) if isinstance(endpoints, dict) else None
    if not isinstance(url, str) or not url.strip():
        raise VerificationUnavailable(f"No URL configured for {service} in {ENDPOINTS_FILE.name}")
    return url.strip()


def configured(service):
    """Whether verification_endpoints.json names a URL for `service` (read now, as every call reads it)."""
    try:
        _endpoint(service)
    except VerificationUnavailable:
        return False
    return True


def available_services():
    """The services the form can verify right now: every required one, and an optional one once its URL is configured."""
    return [service for service in SERVICES if service not in OPTIONAL_SERVICES or configured(service)]


def call(service, value):
    """Run one value through the verification API. Returns {"verified": bool, "message": str, "data": dict}.

    Raises VerificationUnavailable when the service is down, times out or returns something that is not the
    documented shape. A definite "no active record" answer is a normal result, not an exception.
    """
    field = SERVICES[service][0]
    url = _endpoint(service)
    try:
        response = requests.post(url, json={field: normalise(service, value)}, timeout=TIMEOUT_SECONDS)
    except requests.RequestException as err:
        raise VerificationUnavailable(str(err)) from err

    try:
        body = response.json()
    except ValueError as err:
        raise VerificationUnavailable(f"{service} verification returned a non-JSON response ({response.status_code})") from err
    if response.status_code >= 500 or not isinstance(body, dict) or not isinstance(body.get("verified"), bool):
        raise VerificationUnavailable(f"{service} verification returned an unexpected response ({response.status_code})")

    data = body.get("data") if isinstance(body.get("data"), dict) else {}
    if service in RECORD_FIELDS and isinstance(body.get("records"), list):
        return _from_records(service, normalise(service, value), body)
    return {"verified": body["verified"], "message": str(body.get("message") or ""), "data": data}


def _from_records(service, value, body):
    """A records-style answer (Udyam, bank account) as {"verified", "message", "data"}: verified only when FS TPI says so AND one of
    its records is for the number asked AND that record is ACTIVE. `data` is that record; it never leaves the server."""
    number_key, status_key, inactive = RECORD_FIELDS[service]
    message = str(body.get("message") or "")
    if not body["verified"] or body.get("found") is False:
        return {"verified": False, "message": message, "data": {}}
    record = next((r for r in body["records"] if isinstance(r, dict) and normalise(service, r.get(number_key)) == value), None)
    if record is None:
        return {"verified": False, "message": f"No active record found for this {SERVICES[service][3]}.", "data": {}}
    if str(record.get(status_key) or "").strip().upper() != "ACTIVE":
        return {"verified": False, "message": inactive, "data": {}}
    return {"verified": True, "message": message, "data": record}


def _name_key(value):
    return re.sub(r"[^A-Z0-9]", "", str(value or "").upper())


def _pan_of_gstin(gstin):
    """The PAN written inside a GSTIN (characters 3-12). By how GSTINs are issued this is the holder's PAN, so it is what we trust; the
    provider's own pan_number field is not used because a record's copy can disagree with the GSTIN itself."""
    return gstin[2:12]


PAN_MISMATCH_MESSAGE = "This PAN does not match the GSTIN. The PAN inside GSTIN {gstin} is {embedded}."
NAME_MISMATCH_MESSAGE = "The name on this PAN's record does not match the name registered for the GSTIN."


def check_pan_belongs_to_gstin(pan, gstin, gstin_data, pan_data=None):
    """Return an error message unless `pan` is the PAN this GSTIN is registered under, else None.

    A company has many GSTINs but one PAN, so the PAN inside the GSTIN must be the PAN given, and when both services name the
    registered holder those names must agree.
    """
    if _pan_of_gstin(gstin) != pan:
        return PAN_MISMATCH_MESSAGE.format(gstin=gstin, embedded=_pan_of_gstin(gstin))
    if pan_data:
        gst_name, pan_name = _name_key(gstin_data.get("name")), _name_key(pan_data.get("name"))
        if gst_name and pan_name and gst_name != pan_name:
            return NAME_MISMATCH_MESSAGE
    return None


BANK_NAME_MISMATCH_MESSAGE = "The account holder name does not match the bank's record for this account."
BANK_INCOMPLETE_MESSAGE = "Enter the IFSC code and the account holder name, then verify the account."
BANK_IFSC_MISMATCH_MESSAGE = "The IFSC does not match this bank account."
BANK_PAN_MISMATCH_MESSAGE = "The PAN of this bank account does not match the customer's PAN."
BANK_NOT_YOURS_MESSAGE = ("This account could not be matched to your PAN, so its details cannot be filled in. "
                          "Enter the IFSC code and the account holder name, then verify the account.")
# What a lookup may fill in, by the form's (LAS's) field names. The holder's PAN is never one of them.
BANK_FILL_FIELDS = {"ifsc": "ifsc_code", "account_holder_name": "account_holder_name", "bank_name": "bank_name", "branch_name": "branch_name"}
UDYAM_PAN_MISMATCH_MESSAGE = "The PAN on this Udyam registration does not match the customer's PAN."

_NAME_WORDS = {"PVT": "PRIVATE", "LTD": "LIMITED", "CO": "COMPANY", "CORP": "CORPORATION"}
_NAME_NOISE = {"M", "S", "MS", "THE", "AND", "OF"}


def _name_words(value):
    words = re.findall(r"[A-Z0-9]+", str(value or "").upper().replace("&", " AND ").replace("M/S", " "))
    return [_NAME_WORDS.get(w, w) for w in words if w not in _NAME_NOISE]


def names_agree(entered, recorded):
    """Whether two names are the same holder as banks and customers write them: capitals and punctuation ignored, PVT / PRIVATE and
    LTD / LIMITED alike, M/S dropped; then equal, one inside the other, or at least half of the words shared. A blank name on
    either side has nothing to compare, so it agrees."""
    a, b = _name_words(entered), _name_words(recorded)
    if not a or not b:
        return True
    ka, kb = "".join(a), "".join(b)
    if ka == kb or ka in kb or kb in ka:
        return True
    return len(set(a) & set(b)) * 2 >= min(len(set(a)), len(set(b)))


def check_bank_matches(record, ifsc=None, holder_name=None, pan=None):
    """The message for the first thing about the entered bank details that disagrees with the bank's record, else None. The record
    (holder name, PAN, IFSC) is never quoted: anyone can type an account number, so what the record holds stays on the server."""
    # Nothing to match against means anyone could verify any account number, so both are needed (the bank details stay optional on the
    # form: this only applies once an account number is entered).
    if not str(ifsc or "").strip() or not str(holder_name or "").strip():
        return BANK_INCOMPLETE_MESSAGE
    record = record or {}
    entered_ifsc, recorded_ifsc = str(ifsc or "").strip().upper(), str(record.get("ifsc") or "").strip().upper()
    if entered_ifsc and recorded_ifsc and entered_ifsc != recorded_ifsc:
        return BANK_IFSC_MISMATCH_MESSAGE
    entered_pan, recorded_pan = str(pan or "").strip().upper(), str(record.get("holder_pan") or "").strip().upper()
    if entered_pan and recorded_pan and entered_pan != recorded_pan:
        return BANK_PAN_MISMATCH_MESSAGE
    if not names_agree(holder_name, record.get("account_holder_name")):
        return BANK_NAME_MISMATCH_MESSAGE
    return None


def bank_details_of_owner(record, pan):
    """{form field: value} of the bank's record to fill in, only when the record carries the customer's own PAN; None otherwise.

    Anyone can type an account number, so the holder name, bank and IFSC of an account are given back only to the customer it belongs
    to. The customer's PAN is the server's (their own record), never the browser's; a record without a PAN cannot be tied to anyone, so
    it fills nothing."""
    record = record or {}
    recorded = str(record.get("holder_pan") or "").strip().upper()
    if not pan or not recorded or recorded != str(pan).strip().upper():
        return None
    fill = {field: str(record.get(source) or "").strip() for source, field in BANK_FILL_FIELDS.items()}
    fill["ifsc_code"] = fill["ifsc_code"].upper()
    return {field: value for field, value in fill.items() if value}


def check_udyam_matches(record, pan=None):
    """The message when the PAN on the Udyam registration is not the customer's PAN (both known), else None."""
    entered, recorded = str(pan or "").strip().upper(), str((record or {}).get("pan") or "").strip().upper()
    return UDYAM_PAN_MISMATCH_MESSAGE if entered and recorded and entered != recorded else None


def _result(verified, message, status=200, **extra):
    return {"verified": verified, "message": message, **extra}, status


def _iso_date(value):
    """A date as "YYYY-MM-DD", from that form or DD-MM-YYYY / DD/MM/YYYY (how an Aadhaar record may give it); "" otherwise."""
    text = str(value or "").strip()
    match = re.match(r"^(\d{4})-(\d{2})-(\d{2})", text) or re.fullmatch(r"(\d{2})[-/](\d{2})[-/](\d{4})", text)
    if not match:
        return ""
    year, month, day = match.groups() if len(match.group(1)) == 4 else (match.group(3), match.group(2), match.group(1))
    try:
        return date(int(year), int(month), int(day)).isoformat()
    except ValueError:
        return ""


BIRTH_MISMATCH_MESSAGE = "The date of birth does not match the Aadhaar record"


def birth_date_matches(entered, aadhaar_data):
    """Whether an entered date of birth is the one on the Aadhaar record (LAS aadhaarBirthMismatch, 2026-11-02): True / False,
    or None when the record gives no date of birth, or none was entered, so there is nothing to compare."""
    recorded = _iso_date((aadhaar_data or {}).get("birth_date"))
    entered = _iso_date(entered)
    if not recorded or not entered:
        return None
    return recorded == entered


def person_prefill(data):
    """The registered name (and the mobile, when the provider has one) of a verified PAN, for a key individual's card: {"name", "mobile"} with
    only what the record gives. Nothing else of the record is returned."""
    record = data if isinstance(data, dict) else {}
    pick = lambda *keys: next((str(record[k]).strip() for k in keys if str(record.get(k) or "").strip()), "")  # noqa: E731
    prefill = {"name": pick("name", "full_name", "registered_name"), "mobile": pick("mobile", "mobile_number", "phone")}
    return {key: value for key, value in prefill.items() if value}


def verify_for_form(service, value, pan=None, gstin=None, date_of_birth=None, ifsc=None, holder_name=None, lookup=False, with_prefill=False):
    """What the form's Verify button needs. Returns (body, http_status); the body never carries raw API data.

    With `lookup` (a bank account number sent without its IFSC and holder name, from a screen that knows the customer's own PAN) the
    account's holder name, bank, branch and IFSC come back in "fill", only when the record carries that PAN.
    `pan` / `gstin` are the other tax identifiers currently in the form, used to check that the PAN belongs to
    the GSTIN. For a GSTIN, "fill" holds the only values the form may auto-fill. For an Aadhaar number,
    `date_of_birth` (the form's) is compared with the record's: "birth_date_match" is True, False or None (nothing to
    compare); the recorded date itself never leaves the server. A bank account is also checked against the `ifsc`, `holder_name` and
    `pan` entered with it, a Udyam number against `pan`: a record that is someone else's is "not verified", and says only that.
    """
    label = SERVICES[service][3]
    value = normalise(service, value)
    if not value:
        return _result(False, f"Enter a {label} first.", 400)
    if not is_well_formed(service, value):
        return _result(False, f"Enter a valid {label}." + (" Format: UDYAM-XX-00-0000000." if service == "UDYAM" else ""), 400)
    if service in OPTIONAL_SERVICES and not configured(service):
        return _result(False, NOT_CONFIGURED_MESSAGE.format(label=label), 503, configured=False)

    try:
        outcome = call(service, value)
        if not outcome["verified"]:
            return _result(False, outcome["message"] or f"No active record found for this {label}.")

        if service == "GSTIN":
            return _verified_gstin(value, outcome["data"])
        if service == "AADHAAR":
            return _result(True, f"{label} verified.", birth_date_match=birth_date_matches(date_of_birth, outcome["data"]))
        if service == "BANK":
            if lookup and not (str(ifsc or "").strip() and str(holder_name or "").strip()):
                # `lookup` is only passed with the signed-in customer's own PAN (read on the server): the account fills in its details.
                fill = bank_details_of_owner(outcome["data"], normalise("PAN", pan))
                return _result(True, f"{label} verified.", fill=fill) if fill else _result(False, BANK_NOT_YOURS_MESSAGE)
            error = check_bank_matches(outcome["data"], ifsc, holder_name, normalise("PAN", pan))
            return _result(False, error) if error else _result(True, f"{label} verified.")
        if service == "UDYAM":
            error = check_udyam_matches(outcome["data"], normalise("PAN", pan))
            return _result(False, error) if error else _result(True, f"{label} verified.")
        if service == "PAN" and with_prefill:
            return _result(True, f"{label} verified.", prefill=person_prefill(outcome["data"]))
        if service == "PAN":
            other = normalise("GSTIN", gstin)
            if other and is_well_formed("GSTIN", other):
                gstin_outcome = call("GSTIN", other)
                if gstin_outcome["verified"]:
                    error = check_pan_belongs_to_gstin(value, other, gstin_outcome["data"], outcome["data"])
                    if error:
                        return _result(False, error)
    except VerificationUnavailable:
        return _result(False, UNAVAILABLE_MESSAGE, 503)
    return _result(True, f"{label} verified.")


def _verified_gstin(gstin, data):
    """A verified (active) GSTIN fills in its details and the PAN written inside it. The GSTIN is verified on its own merits: whether
    that PAN can ALSO be verified is reported separately (pan_verified, and pan_message for the PAN field), never as a GSTIN error."""
    pan = _pan_of_gstin(gstin)
    pan_message = ""
    pan_verified = False
    try:
        pan_outcome = call("PAN", pan) if PAN_RE.match(pan) else None
        if pan_outcome is None:
            pan_message = f"The PAN inside this GSTIN ({pan}) is not a valid PAN."
        elif not pan_outcome["verified"]:
            pan_message = f"PAN {pan} (from your GSTIN) was not found in the PAN records."
        else:
            error = check_pan_belongs_to_gstin(pan, gstin, data, pan_outcome["data"])
            pan_verified = error is None
            pan_message = error or ""
    except VerificationUnavailable:
        pan_message = "PAN verification is unavailable right now. Please press Verify on the PAN in a moment."

    fill = {
        "vendor_legal_name": str(data.get("trade_name") or data.get("name") or "").strip(),
        "street": str(data.get("address") or "").strip(),
        "state": str(data.get("state") or "").strip(),
        "postal_code": str(data.get("pincode") or "").strip(),
        "pan": pan,
    }
    return _result(True, "GSTIN verified.", fill=fill, pan_verified=pan_verified, pan_message=pan_message)


# Which verified service a changed profile field belongs to (a change request checks only what the customer changed).
CHANGED_FIELD_SERVICE = {
    "pan": "PAN", "gstin": "GSTIN", "aadhaar_no": "AADHAAR", "udyam_number": "UDYAM", "msme_status": "UDYAM",
    "bank_account_no": "BANK", "ifsc_code": "BANK", "account_holder_name": "BANK",
}


def services_changed(changed_fields):
    """The services to verify for a change request: the ones whose fields were changed, so an older record is never held up by a value
    the customer did not touch."""
    return {CHANGED_FIELD_SERVICE[field] for field in changed_fields if field in CHANGED_FIELD_SERVICE}


def enforce_on_submit(values, only=None):
    """Server-side guarantee for submit: every PAN / GSTIN / Aadhaar (and a registered MSME's Udyam number and the bank account
    number, once their URLs are configured) that is filled in must verify right now.

    `values` uses the vendor column names (pan, gstin, aadhaar_no, vendor_type, date_of_birth). An Individual's date of birth must
    also match the Aadhaar record (when the record gives one). Returns (message, http_status) or None.
    Fails closed: if the verification service is down the application cannot be submitted.

    `only` (a set of service names) limits the checks to those services, for a change request that touches just them; None checks all.
    """
    pan = normalise("PAN", values.get("pan"))
    gstin = normalise("GSTIN", values.get("gstin"))
    aadhaar = normalise("AADHAAR", values.get("aadhaar_no"))
    checks = [("PAN", pan), ("GSTIN", gstin), ("AADHAAR", aadhaar)]
    # A registered MSME's Udyam number, once FS TPI's Udyam URL is configured (OPTIONAL_SERVICES).
    udyam = normalise("UDYAM", values.get("udyam_number"))
    if udyam and str(values.get("msme_status") or "").strip() == "Registered" and configured("UDYAM"):
        checks.append(("UDYAM", udyam))
    # A bank account number, once FS TPI's bank-account URL is configured, and only when one is entered (the bank details are not
    # mandatory on the form): it must be a live account of this customer.
    bank = normalise("BANK", values.get("bank_account_no"))
    if bank and configured("BANK"):
        checks.append(("BANK", bank))
    if only is not None:
        checks = [(service, value) for service, value in checks if service in only]
    try:
        gstin_data = pan_data = None
        for service, value in checks:
            if not value:
                continue
            label = SERVICES[service][3]
            if not is_well_formed(service, value):
                return f"Enter a valid {label}." + (" Format: UDYAM-XX-00-0000000." if service == "UDYAM" else ""), 400
            outcome = call(service, value)
            if not outcome["verified"]:
                return outcome["message"] or f"The {label} could not be verified.", 422
            if service == "GSTIN":
                gstin_data = outcome["data"]
            elif service == "PAN":
                pan_data = outcome["data"]
            elif service == "AADHAAR" and str(values.get("vendor_type") or "").strip() == "Individual":
                # An Individual's date of birth must be the one on the Aadhaar record (LAS, 2026-11-02).
                if birth_date_matches(values.get("date_of_birth"), outcome["data"]) is False:
                    return f"{BIRTH_MISMATCH_MESSAGE}.", 422
            elif service == "BANK":
                error = check_bank_matches(outcome["data"], values.get("ifsc_code"), values.get("account_holder_name"), pan)
                if error:
                    return error, 422
            elif service == "UDYAM":
                error = check_udyam_matches(outcome["data"], pan)
                if error:
                    return error, 422
        if pan and gstin and (only is None or {"PAN", "GSTIN"} <= set(only)):
            error = check_pan_belongs_to_gstin(pan, gstin, gstin_data or {}, pan_data)
            if error:
                return error, 422
    except VerificationUnavailable:
        return UNAVAILABLE_MESSAGE, 503
    return None
