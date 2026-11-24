"""Key individuals of a non-individual customer, and the legal entity type that decides who they are (2026-11-24; the "Key Individuals and
Document Grouping" feature guide, A1-A6 and B1-B4, B7).

  * the legal entity type, its accepted spellings and the role of its key individuals (Partner, Director, Co-Parcener, Trustee);
  * save validation with the guide's exact messages, only for what has been entered, so a draft always saves;
  * the signed attestation that proves a PAN was verified (the browser never says so itself);
  * the completion gate, as one list of sentences the review card, the next-step guard and the submit guard all read;
  * the store: whole-list save, the masked Aadhaar only, verification that survives only the same PAN.

The rules are pure functions; only the store at the end touches the database: audit_log, no table of its own (SAP is the only database)."""
import base64
import hashlib
import hmac
import json
import logging
import os
import re
import secrets
from datetime import datetime, timedelta, timezone

from mysql.connector import Error as MySQLError

from portal.core.db import get_connection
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
            masked = mask_aadhaar(aadhaar) if aadhaar else ""
            if masked is None:
                return None, f"{who}: Aadhaar must be 12 digits"
            row["aadhaar"] = masked  # "" clears; a key that is absent is not set here (merge_with_stored keeps what the PAN held)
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


# ---- The store: audit_log, no portal table (decision B, human 2026-11-24) ----------------------------------------------------------
# SAP is the only database. Until the customer sends the request there is no SAP row to hold what has been typed, so the draft is kept the way
# the demat fallback keeps its values: one audit_log row per change (entity_type 'vendor'), the latest row of an action being the current value.
# Nothing is migrated in the portal; at Send request the people and the entity type go to LAS, which writes them to SAP.
ACTION_PEOPLE = "key_individuals_saved"
ACTION_ENTITY = "legal_entity_type_saved"
_COLUMNS = ("row_no", "pan", "name", "aadhaar", "mobile", "address_line1", "address_line2", "address_line3", "district", "city", "state",
            "pin_code", "pan_verified", "pan_verified_at")


class KeyIndividualsUnavailable(Exception):
    """audit_log cannot be read or written right now."""


def available():
    """Always: audit_log is the portal's own, existing table."""
    return True


def _latest(vendor_id, action):
    """The `after_value` of the latest audit row of `action` for the customer: a dict, or None when there is none."""
    conn = None
    try:
        conn = get_connection()
        cursor = conn.cursor()
        cursor.execute(
            "SELECT after_value FROM audit_log WHERE entity_type = 'vendor' AND entity_id = %s AND action = %s ORDER BY id DESC LIMIT 1",
            (str(vendor_id), action),
        )
        row = cursor.fetchone()
    except MySQLError as err:
        raise KeyIndividualsUnavailable(str(err)) from err
    finally:
        if conn is not None:
            conn.close()
    if not row:
        return None
    after = row[0]
    try:
        after = json.loads(after) if isinstance(after, (str, bytes, bytearray)) else after
    except ValueError:
        return None
    return after if isinstance(after, dict) else None


def _write(vendor_id, action, after, cursor=None):
    from portal.services import application_history  # a cycle otherwise: application_history reads vendors

    if cursor is not None:
        application_history.audit(cursor, vendor_id, action, "vendor", None, after)
        return
    conn = None
    try:
        conn = get_connection()
        own = conn.cursor()
        application_history.audit(own, vendor_id, action, "vendor", None, after)
        conn.commit()
        own.close()
    except MySQLError as err:
        if conn is not None:
            conn.rollback()
        raise KeyIndividualsUnavailable(str(err)) from err
    finally:
        if conn is not None:
            conn.close()


def load(vendor_id):
    """The customer's key individuals in the order entered, each row a dict of the stored columns ([] when none)."""
    after = _latest(vendor_id, ACTION_PEOPLE) or {}
    rows = after.get("rows") if isinstance(after.get("rows"), list) else []
    return [{**{column: row.get(column) for column in _COLUMNS}, "pan_verified": 1 if row.get("pan_verified") else 0}
            for row in rows if isinstance(row, dict)]


def _plain_rows(rows):
    return [{column: (row.get(column).isoformat() if hasattr(row.get(column), "isoformat") else row.get(column)) for column in _COLUMNS} for row in rows]


def replace(vendor_id, rows, cursor=None, current=None):
    """Make `rows` the customer's whole list (an empty list clears it). Nothing is written when it is what is already kept, so the form's
    autosave does not fill the log. With `cursor`, inside the caller's transaction."""
    plain = _plain_rows(rows)
    if _plain_rows(current if current is not None else load(vendor_id)) == plain:
        return
    _write(vendor_id, ACTION_PEOPLE, {"rows": plain}, cursor=cursor)


def save(vendor_id, entity_type, payload, stored=None, cursor=None, now=None):
    """Validate and store a request's `keyIndividuals`. (rows_kept, error). An error is a message for the customer."""
    rows, error = validate(entity_type, payload)
    if error:
        return None, error
    if stored is None:
        stored = load(vendor_id)
    kept = merge_with_stored(rows, stored, now)
    replace(vendor_id, kept, cursor=cursor, current=stored)
    return kept, None


def load_entity(vendor_id):
    """The legal entity type kept for the customer, as listed in LEGAL_ENTITY_TYPES ("" when none)."""
    return entity_type_of((_latest(vendor_id, ACTION_ENTITY) or {}).get("legal_entity_type"))


def save_entity(vendor_id, entity_type, cursor=None, current=None):
    """Keep the legal entity type ("" for none, an Individual's). Nothing is written when it has not changed."""
    entity_type = entity_type_of(entity_type)
    if (load_entity(vendor_id) if current is None else current) == entity_type:
        return
    _write(vendor_id, ACTION_ENTITY, {"legal_entity_type": entity_type}, cursor=cursor)


# ---- The API shape (B7) -------------------------------------------------------------------------------------------------------

def to_las(rows):
    """The rows as LAS reads them (its portal.mjs key_individuals): snake_case address, mobile as one string, pan_verified true only when the
    portal itself verified the PAN (LAS trusts it because the call is authenticated), the masked Aadhaar only when there is one."""
    out = []
    for row in rows or []:
        verified_at = row.get("pan_verified_at")
        item = {
            "pan": row.get("pan") or "", "name": row.get("name") or "", "mobile": row.get("mobile") or "",
            "address": {"address_line_1": row.get("address_line1") or "", "address_line_2": row.get("address_line2") or "",
                        "address_line_3": row.get("address_line3") or "", "district": row.get("district") or "", "city": row.get("city") or "",
                        "state": row.get("state") or "", "pin_code": row.get("pin_code") or ""},
        }
        if row.get("pan_verified"):
            item["pan_verified"] = True
            item["pan_verified_at"] = verified_at.isoformat() if hasattr(verified_at, "isoformat") else (verified_at or None)
        if row.get("aadhaar"):
            item["aadhaar_masked"] = row["aadhaar"]
        out.append(item)
    return out


def to_api(rows):
    """The rows as the browser reads them: the masked Aadhaar, the address as a block, panVerified / panVerifiedAt; no attestation."""
    shaped = []
    for row in rows or []:
        verified_at = row.get("pan_verified_at")
        shaped.append({
            "pan": row.get("pan") or "", "name": row.get("name") or "", "aadhaar": row.get("aadhaar") or "", "mobile": row.get("mobile") or "",
            "address": {wire: row.get(column) or "" for wire, column, _ in ADDRESS_FIELDS},
            "panVerified": bool(row.get("pan_verified")),
            "panVerifiedAt": verified_at.isoformat() if hasattr(verified_at, "isoformat") else (verified_at or None),
        })
    return shaped
