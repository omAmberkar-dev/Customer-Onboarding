"""Key individuals of a non-individual customer, and the legal entity type that decides who they are (2026-11-24; the "Key Individuals and
Document Grouping" feature guide, A1-A6 and B1-B4, B7).

  * the legal entity type, its accepted spellings and the role of its key individuals (Partner, Director, Co-Parcener, Trustee);
  * save validation with the guide's exact messages, only for what has been entered, so a draft always saves;
  * the signed attestation that proves a PAN was verified (the browser never says so itself);
  * the completion gate, as one list of sentences the review card, the next-step guard and the submit guard all read;
  * the store: whole-list save, verification that survives only the same PAN.

The rules are pure functions; only the store at the end touches SAP: the people are T023 (LasKeyIndividual) and the legal entity type is
T009 LegalEntityType (plan §3.3). The Aadhaar is kept in full in SAP (owner decision: no masking) and shown to the browser masked."""
import base64
import hashlib
import hmac
import json
import logging
import os
import re
import secrets
from datetime import datetime, timedelta, timezone

from portal.integrations import sap_client
from portal.services.vendors import EXEMPT_LAS_ARRIVALS, SOURCE_SELF_SERVICE

log = logging.getLogger(__name__)

MAX_INDIVIDUALS = 20

# ---- The legal entity type and the role it gives ---------------------------------------------------------------------------------

# What the customer picks, in the order shown (LAS's list). An Individual has none.
LEGAL_ENTITY_TYPES = (
    "Sole proprietorship", "Partnership", "LLP", "Private limited company", "Public limited company", "HUF", "Trust", "Other",
)
# Accepted spellings (compared lower-cased, trimmed, inner spaces collapsed) -> the type as listed above.
_ALIASES = {
    "sole proprietorship": "Sole proprietorship", "proprietorship": "Sole proprietorship", "sole proprietor": "Sole proprietorship",
    "proprietor": "Sole proprietorship", "sole proprietary": "Sole proprietorship",
    "partnership": "Partnership", "partnership firm": "Partnership",
    "llp": "LLP", "limited liability partnership": "LLP",
    "private limited company": "Private limited company", "private limited": "Private limited company",
    "pvt ltd": "Private limited company", "pvt. ltd.": "Private limited company", "private ltd": "Private limited company",
    "public limited company": "Public limited company", "public limited": "Public limited company", "public ltd": "Public limited company",
    "huf": "HUF", "hindu undivided family": "HUF",
    "trust": "Trust",
    "other": "Other",
}
# Entity type -> (singular, plural) for the ones that ask for key individuals.
ROLES = {
    "Partnership": ("Partner", "Partners"),
    "LLP": ("Partner", "Partners"),
    "Private limited company": ("Director", "Directors"),
    "Public limited company": ("Director", "Directors"),
    "HUF": ("Co-Parcener", "Co-Parceners"),
    "Trust": ("Trustee", "Trustees"),
}


def entity_type_of(value):
    """The legal entity type as listed in LEGAL_ENTITY_TYPES for any accepted spelling (case-insensitive), or "" when it is not one."""
    return _ALIASES.get(re.sub(r"\s+", " ", str(value or "").strip().lower()), "")


def role_of(entity_type):
    """(singular, plural) for an entity type that has key individuals, else None. Individual, Sole proprietorship and Other have none."""
    return ROLES.get(entity_type_of(entity_type))


def has_key_individuals(entity_type):
    return role_of(entity_type) is not None


# ---- The attestation: a signed proof that a PAN was verified ----------------------------------------------------------------------

CHECK_PAN = "PAN"
ATTESTATION_VALID_FOR = timedelta(hours=24)
_KEY = (os.getenv("AUTH_SECRET_KEY") or secrets.token_hex(32)).encode()  # per process when no key is set: a restart ends open proofs


def _b64(raw):
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def _unb64(text):
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def _now():
    return datetime.now(timezone.utc)


def issue_attestation(check, value, status="verified", field_key="", now=None):
    """The proof the verification route hands back with a verified PAN: {check, value, status, at, field} signed with the server's key.
    It is sent back (write-only) with the person's row; it is never stored and never echoed."""
    body = {"check": check, "value": str(value), "status": status, "at": (now or _now()).replace(microsecond=0).isoformat(), "field": str(field_key or "")}
    payload = _b64(json.dumps(body, separators=(",", ":"), sort_keys=True).encode())
    signature = _b64(hmac.new(_KEY, payload.encode(), hashlib.sha256).digest())
    return f"{payload}.{signature}"


def verified_by(attestation, pan, now=None):
    """The time a PAN was verified at, when `attestation` is genuine (signed by this server), recent, for the PAN check, says verified and is
    for exactly this PAN; otherwise None. A verified flag in a request means nothing: only this proof does."""
    if not isinstance(attestation, str) or attestation.count(".") != 1:
        return None
    payload, signature = attestation.split(".")
    expected = _b64(hmac.new(_KEY, payload.encode(), hashlib.sha256).digest())
    if not hmac.compare_digest(signature, expected):
        return None
    try:
        body = json.loads(_unb64(payload))
        at = datetime.fromisoformat(body["at"])
    except (ValueError, KeyError, TypeError):
        return None
    if at.tzinfo is None:
        at = at.replace(tzinfo=timezone.utc)
    if body.get("check") != CHECK_PAN or body.get("status") != "verified" or body.get("value") != str(pan or ""):
        return None
    if not timedelta(0) <= (now or _now()) - at <= ATTESTATION_VALID_FOR:
        return None
    return at


# ---- Save validation ----------------------------------------------------------------------------------------------------------

PAN_RE = re.compile(r"^[A-Z]{5}\d{4}[A-Z]$")
AADHAAR_MASK_RE = re.compile(r"^X{4} X{4} \d{4}$", re.I)
ADDRESS_FIELDS = (
    ("addressLine1", "address_line1", 100), ("addressLine2", "address_line2", 100), ("addressLine3", "address_line3", 100),
    ("district", "district", 60), ("city", "city", 60), ("state", "state", 60), ("pinCode", "pin_code", 10),
)


def mask_aadhaar(value):
    """"XXXX XXXX 1234" for 12 digits (spaces and dashes tolerated) or an already masked value; None when it is neither."""
    text = str(value or "").strip()
    if AADHAAR_MASK_RE.match(text):
        return "XXXX XXXX " + text[-4:]
    digits = re.sub(r"[\s-]", "", text)
    return "XXXX XXXX " + digits[-4:] if re.fullmatch(r"\d{12}", digits) else None


def normalise_mobile(value):
    """"+91" plus ten digits for a mobile given with spaces, dashes and an optional +91 / 91 prefix; None when it is not one."""
    text = re.sub(r"[\s-]", "", str(value or ""))
    text = re.sub(r"^(\+91|91)(?=\d{10}$)", "", text)
    return "+91" + text if re.fullmatch(r"[6-9]\d{9}", text) else None


def _text(value, limit):
    return str(value if value is not None else "").strip()[:limit]


def validate(entity_type, payload):
    """Check a key-individuals list as sent and tidy it: (rows, error). `rows` are dicts in the row shape the table holds, plus the
    write-only "attestation" (used by `merge_with_stored`, never stored). An entity type with no key individuals gives []. Only what has
    been entered is checked (a draft saves), the first violation wins."""
    role = role_of(entity_type)
    if role is None:
        return [], None
    singular, plural = role
    if not isinstance(payload, list):
        return None, "Key individuals must be a list"
    if len(payload) > MAX_INDIVIDUALS:
        return None, f"At most {MAX_INDIVIDUALS} {plural.lower()} can be added"
    rows, seen = [], {}
    for n, item in enumerate(payload, start=1):
        who = f"{singular} {n}"
        if not isinstance(item, dict):
            return None, f"{who} is not valid"
        pan = str(item.get("pan") or "").strip().upper()
        if pan and not PAN_RE.match(pan):
            return None, f"{who}: PAN must contain 5 letters, 4 digits and 1 letter"
        if pan and pan in seen:
            return None, f"{who}: this PAN is already entered for {singular} {seen[pan]}"
        if pan:
            seen[pan] = n
        name = str(item.get("name") or "").strip()
        if name and len(name) < 3:
            return None, f"{who}: name must have at least 3 characters"
        row = {"pan": pan, "name": name[:100], "attestation": item.get("attestation")}
        if "aadhaar" in item:
            aadhaar = str(item.get("aadhaar") or "").strip()
            if not aadhaar:
                row["aadhaar"] = ""  # "" clears
            elif not AADHAAR_MASK_RE.match(aadhaar):  # a masked value is the browser echoing what it was shown: unchanged, so the key is not set
                digits = re.sub(r"[\s-]", "", aadhaar)
                if not re.fullmatch(r"\d{12}", digits):
                    return None, f"{who}: Aadhaar must be 12 digits"
                row["aadhaar"] = digits  # kept in full (SAP); to_api masks it for the browser
        mobile = str(item.get("mobile") or "").strip()
        row["mobile"] = ""
        if mobile:
            row["mobile"] = normalise_mobile(mobile)
            if row["mobile"] is None:
                return None, f"{who}: a valid 10-digit mobile number is required"
        address = item.get("address") if isinstance(item.get("address"), dict) else {}
        for wire, column, limit in ADDRESS_FIELDS:
            row[column] = _text(address.get(wire), limit)
        if row["pin_code"] and not re.fullmatch(r"\d{6}", row["pin_code"]):
            return None, f"{who}: pin code must be 6 digits"
        rows.append(row)
    return rows, None


def merge_with_stored(rows, stored, now=None):
    """The rows to keep: `rows` (validate's) with the server's own facts added. Verified is never taken from the request: a row is verified
    when its attestation proves this PAN (verified-at from the proof), or when the same PAN was already verified in the stored rows. A
    changed PAN loses it. An Aadhaar the row left out keeps what the same PAN held; an empty one clears it."""
    held = {row["pan"]: row for row in (stored or []) if row.get("pan")}
    kept = []
    for position, row in enumerate(rows, start=1):
        pan = row["pan"]
        before = held.get(pan)
        verified_at = verified_by(row.get("attestation"), pan, now) if pan else None
        verified = bool(verified_at) or bool(before and before.get("pan_verified"))
        if verified_at is None and before and before.get("pan_verified"):
            verified_at = before.get("pan_verified_at")
        aadhaar = row["aadhaar"] if "aadhaar" in row else (before or {}).get("aadhaar", "")
        kept.append({**{k: v for k, v in row.items() if k not in ("attestation", "aadhaar")}, "row_no": position,
                     "aadhaar": aadhaar, "pan_verified": 1 if verified else 0, "pan_verified_at": verified_at if verified else None})
    return kept


# ---- The completion gate ------------------------------------------------------------------------------------------------------

REQUIRED_ON_COMPLETION = (
    ("pan", "PAN"), ("name", "Name"), ("mobile", "Mobile Number"), ("address_line1", "Address Line 1"),
    ("city", "City"), ("state", "State"), ("pin_code", "Pin Code"),
)


def exempt(source):
    """Whether a customer is exempt from the key individuals requirement: one that arrived from LAS, where this is not yet collected, while
    EXEMPT_LAS_ARRIVALS (vendors.py, the one switch) is on."""
    return bool(EXEMPT_LAS_ARRIVALS and str(source or SOURCE_SELF_SERVICE) != SOURCE_SELF_SERVICE)


def requirements(entity_type, rows, source=SOURCE_SELF_SERVICE):
    """What is still missing, as sentences, for the onboarding "what is missing" list: [] for an entity type without key individuals or
    for an exempt customer. Aadhaar, address lines 2 and 3 and district are optional."""
    role = role_of(entity_type)
    if role is None or exempt(source):
        return []
    singular = role[0]
    if not rows:
        return [f"At least one {singular} is required"]
    problems = []
    for n, row in enumerate(rows, start=1):
        for column, label in REQUIRED_ON_COMPLETION:
            if not str(row.get(column) or "").strip():
                problems.append(f"{singular} {n}: {label}")
        if str(row.get("pan") or "").strip() and not row.get("pan_verified"):
            problems.append(f"{singular} {n}: PAN is not verified")
    return problems


# ---- The store: SAP (T023 for the people, T009 for the legal entity type) --------------------------------------------------------------
# T023: table fields request_id*, row_no* (numc 2), pan, person_name, aadhaar, mobile, address_line1..3, district, city, state_name, pin_code,
# pan_verified, pan_verified_date, pan_verified_time (SAP, 2026-11-27). Its service is ZFS_SD_LASKEYIND (view ZFS_R_LASKEYINDTP); the binding
# name and whether its properties are CamelCase or snake_case are NOT known yet, so the service, binding and property names below are
# The binding is the one LAS built and tested against SAP's $metadata (2026-11-24, config/sap-services.json "lasKeyInd":
# .../odata4/sap/zapi_fs_las_web_t023_o/srvd_a2x/sap/zfs_sd_laskeyind/0001). The earlier guess, zfs_sb_laskeyind_o4_api, is not the name SAP
# publishes here, so its calls fail and the customer sees "Key individuals can't be saved". There is no "replace all" action: replace() writes row by row.
SERVICE = "zfs_sd_laskeyind"
BINDING = "zapi_fs_las_web_t023_o"
ENTITY = "LasKeyIndividual"
_COLUMNS = ("row_no", "pan", "name", "aadhaar", "mobile", "address_line1", "address_line2", "address_line3", "district", "city", "state",
            "pin_code", "pan_verified", "pan_verified_at")
# portal column -> T023 property (PROVISIONAL style). pan_verified_at is two fields in SAP: date and time.
_SAP = {"request_id": "RequestID", "row_no": "RowNo", "pan": "Pan", "name": "PersonName", "aadhaar": "Aadhaar", "mobile": "Mobile",
        "address_line1": "AddressLine1", "address_line2": "AddressLine2", "address_line3": "AddressLine3", "district": "District",
        "city": "City", "state": "StateName", "pin_code": "PinCode", "pan_verified": "PanVerified", "pan_verified_date": "PanVerifiedDate",
        "pan_verified_time": "PanVerifiedTime"}


class KeyIndividualsUnavailable(Exception):
    """SAP cannot be read or written right now."""


def _unavailable(err):
    log.warning("KEY_INDIVIDUALS_SAP %s %s", err.code, err.detail)
    return KeyIndividualsUnavailable(err.message)


def _from_sap(row):
    out = {column: row.get(_SAP[column]) for column in _COLUMNS if column != "pan_verified_at"}
    flag = row.get(_SAP["pan_verified"])
    out["pan_verified"] = 1 if flag is True or str(flag or "").strip().upper() == "X" else 0
    day, clock = row.get(_SAP["pan_verified_date"]), row.get(_SAP["pan_verified_time"])
    out["pan_verified_at"] = f"{day}T{clock}" if day and clock and str(day) != "0000-00-00" else (day or None)
    for column in _COLUMNS:
        if out[column] == "":
            out[column] = None if column == "pan_verified_at" else ""
    out["row_no"] = int(out["row_no"] or 0)
    return out


def _to_sap(row, request_id, row_no):
    body = {_SAP[column]: ("" if row.get(column) is None else row.get(column))
            for column in _COLUMNS if column not in ("row_no", "pan_verified", "pan_verified_at")}
    body[_SAP["request_id"]], body[_SAP["row_no"]] = str(request_id), f"{row_no:02d}"
    body[_SAP["pan_verified"]] = "X" if row.get("pan_verified") else ""
    moment = row.get("pan_verified_at")
    text = moment.isoformat() if hasattr(moment, "isoformat") else (str(moment) if moment else "")
    day, _, clock = text.partition("T")
    # SAP refuses a JSON null for these DATS/TIMS fields (CX_SXML_PARSE_ERROR "Error while parsing an XML stream", tested 2026-12-04), so an
    # unverified row leaves them out; SAP stores its initial value (blank date, 00:00:00).
    if day:
        body[_SAP["pan_verified_date"]] = day
    if clock[:8]:
        body[_SAP["pan_verified_time"]] = clock[:8]
    return body


def available():
    """Whether the store can be used at all: SAP is configured for it (the calls themselves raise KeyIndividualsUnavailable)."""
    return True


def load(vendor_id):
    """The customer's key individuals in the order entered, each row a dict of the stored columns ([] when none)."""
    try:
        rows, _ = sap_client.query(SERVICE, ENTITY, binding=BINDING, orderby=f"{_SAP['row_no']} asc", top=MAX_INDIVIDUALS + 1,
                                   filter=f"{_SAP['request_id']} eq {sap_client.odata_string(vendor_id)}")
    except sap_client.SapError as err:
        raise _unavailable(err) from err
    return [_from_sap(row) for row in rows]


def _plain_rows(rows):
    return [{column: (row.get(column).isoformat() if hasattr(row.get(column), "isoformat") else row.get(column)) for column in _COLUMNS} for row in rows]


def replace(vendor_id, rows, cursor=None, current=None):
    """Make `rows` the customer's whole list (an empty list clears it). Nothing is written when it is what is already kept, so the form's
    autosave does not fill SAP. SAP has no replace action, so it is written row by row and never goes through an empty list: rows 1..n are
    updated in place (or created), then any row beyond n is deleted. A failure part-way leaves a mix of old and new rows, never nothing.
    `cursor` is accepted for older callers and ignored (SAP has no transaction to join)."""
    plain = _plain_rows(rows)
    if _plain_rows(current if current is not None else load(vendor_id)) == plain:
        return
    try:
        existing, _ = sap_client.query(SERVICE, ENTITY, binding=BINDING, top=MAX_INDIVIDUALS + 50,
                                       filter=f"{_SAP['request_id']} eq {sap_client.odata_string(vendor_id)}")
        by_number = {int(row.get(_SAP["row_no"]) or 0): row for row in existing}
        for number, row in enumerate(rows, start=1):
            body = _to_sap(row, vendor_id, number)
            old = by_number.get(number)
            if old is None:
                sap_client.post(SERVICE, ENTITY, body, binding=BINDING)
            else:
                path = sap_client.entity_path(ENTITY, **{_SAP["request_id"]: str(vendor_id), _SAP["row_no"]: f"{number:02d}"})
                payload = {key: value for key, value in body.items() if key not in (_SAP["request_id"], _SAP["row_no"])}
                sap_client.patch(SERVICE, path, payload, old.get("@odata.etag") or "*", binding=BINDING)
        for number, old in by_number.items():
            if number > len(rows):
                path = sap_client.entity_path(ENTITY, **{_SAP["request_id"]: str(vendor_id), _SAP["row_no"]: f"{number:02d}"})
                sap_client.delete(SERVICE, path, old.get("@odata.etag") or "*", binding=BINDING)
    except sap_client.SapError as err:
        raise _unavailable(err) from err


def save(vendor_id, entity_type, payload, stored=None, cursor=None, now=None):
    """Validate and store a request's `keyIndividuals`. (rows_kept, error). An error is a message for the customer."""
    rows, error = validate(entity_type, payload)
    if error:
        return None, error
    if stored is None:
        stored = load(vendor_id)
    kept = merge_with_stored(rows, stored, now)
    replace(vendor_id, kept, current=stored)
    return kept, None


def load_entity(vendor_id, vendor=None):
    """The legal entity type kept for the customer (T009 LegalEntityType), as listed in LEGAL_ENTITY_TYPES ("" when none). Pass the customer's
    record as `vendor` when the caller has just read it, to save the read."""
    from portal.services import sap_customers

    try:
        row = vendor if vendor is not None else sap_customers.get(vendor_id)
    except sap_client.SapError as err:
        raise _unavailable(err) from err
    return entity_type_of((row or {}).get("legal_entity_type"))


def save_entity(vendor_id, entity_type, cursor=None, current=None, etag=None):
    """Keep the legal entity type ("" for none, an Individual's) on T009. Nothing is written when it has not changed. `etag` is the customer's
    current ETag when the caller has it (the record is read again for it otherwise). Returns the new ETag, or None when nothing was written."""
    from portal.services import sap_customers

    entity_type = entity_type_of(entity_type)
    try:
        if etag is None or current is None:
            row = sap_customers.get(vendor_id)
            current, etag = entity_type_of((row or {}).get("legal_entity_type")), (row or {}).get("etag")
        if current == entity_type:
            return None
        _, new_etag = sap_customers.patch(vendor_id, {"legal_entity_type": entity_type}, etag or "*")
        return new_etag
    except sap_client.SapError as err:
        raise _unavailable(err) from err


# ---- The API shape (B7) -------------------------------------------------------------------------------------------------------

def to_api(rows):
    """The rows as the browser reads them: the Aadhaar masked (it is kept in full in SAP), the address as a block, panVerified / panVerifiedAt; no attestation."""
    shaped = []
    for row in rows or []:
        verified_at = row.get("pan_verified_at")
        shaped.append({
            "pan": row.get("pan") or "", "name": row.get("name") or "", "aadhaar": mask_aadhaar(row.get("aadhaar")) or "", "mobile": row.get("mobile") or "",
            "address": {wire: row.get(column) or "" for wire, column, _ in ADDRESS_FIELDS},
            "panVerified": bool(row.get("pan_verified")),
            "panVerifiedAt": verified_at.isoformat() if hasattr(verified_at, "isoformat") else (verified_at or None),
        })
    return shaped
