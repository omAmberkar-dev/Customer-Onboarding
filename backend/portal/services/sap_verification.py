"""One-time codes for e-mail and phone, kept in SAP (T031, service ZFS_SD_LASCORE; plan §4.2). Shared by the WhatsApp code at signup
(api/onboarding/phone_verification.py) and the e-mail code (integrations/email_otp.py).

The portal makes the code and only its keyed hash goes to SAP (`code_hash`: HMAC-SHA256 with the portal's key over "<purpose>:<code>"); the
code and the key never leave this process. SAP owns the rules that must be atomic: the 60 s resend gap and 5-an-hour limit per address
(OTP_RATE_LIMITED, 429), the 5 attempts, the 10 minute life, supersession of an older live code, and single use (OTP_ALREADY_USED).

Names follow the contract sent to LASCC-Re-Architecture (provisional until Stage 2): actions RegisterCode / Verify / Consume / Discard on
LasVerification (sap_core), and the entity's own fields to read a code's state back. Nothing is kept in this process.
"""
import hashlib
import hmac
import os
import secrets
from datetime import datetime, timezone

from portal.integrations import sap_client
from portal.services import sap_core

MAX_ATTEMPTS = 5
VALID_SECONDS = 10 * 60

CHANNEL_EMAIL, CHANNEL_PHONE = "EMAIL", "PHONE"
PURPOSE_SIGNUP_EMAIL, PURPOSE_SIGNUP_PHONE = "SIGNUP_EMAIL", "SIGNUP_PHONE"
PURPOSE_SESSION_TAKEOVER = "SESSION_TAKEOVER"   # the WhatsApp code that signs the account out of another device

# Without AUTH_SECRET_KEY the key is per process: a restart only invalidates codes that are at most VALID_SECONDS old.
_KEY = (os.getenv("AUTH_SECRET_KEY") or secrets.token_hex(32)).encode()



def new_code(length=6):
    return f"{secrets.randbelow(10 ** length):0{length}d}"


def hash_code(purpose, code):
    """The keyed hash SAP stores and compares. It does not need the verification id: SAP compares it only against that row."""
    return hmac.new(_KEY, f"{purpose}:{code}".encode(), hashlib.sha256).hexdigest()


def _now():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def register(channel, address, purpose, code):
    """Start a verification for `code` (made by the caller, to be sent): the VerificationId. Raises sap_client.SapError, OTP_RATE_LIMITED
    (429) when the address asked too soon or too often. Send the message only after this succeeds; discard() if it fails."""
    return sap_core.register_code(channel, address, purpose, hash_code(purpose, code))


def discard(verification_id):
    """Drop a registered code whose message could not be sent (best effort: the code expires anyway)."""
    try:
        sap_core.discard(verification_id)
    except sap_client.SapError:
        pass


def check(verification_id, purpose, code):
    """The state after trying `code`: "verified" | "wrong" | "expired" | "locked" | "superseded" | "not_found" | "already_used".
    SAP only compares hashes, so the purpose is checked here first (a code made for another purpose is "not_found"). SAP counts the attempt
    atomically. Other SAP failures raise sap_client.SapError."""
    record = sap_core.row(verification_id)
    if record is None or record["purpose"] != purpose:
        return "not_found"
    try:
        sap_core.verify(verification_id, hash_code(purpose, code))
        return "verified"
    except sap_client.SapError as err:
        mapped = {"OTP_INVALID": "wrong", "OTP_EXPIRED": "expired", "OTP_LOCKED": "locked", "OTP_SUPERSEDED": "superseded",
                  "OTP_ALREADY_USED": "already_used", "NOT_FOUND": "not_found"}.get(err.code)
        if mapped is None:
            raise
        return mapped


def row(verification_id):
    """The verification's record {channel, address, verified, consumed, superseded, attempts, expired}, or None when SAP has none."""
    record = sap_core.row(verification_id)
    if record is None:
        return None
    expires = record["expires_at"] or ""
    return {"channel": record["channel"], "address": record["address"], "verified": record["verified"], "consumed": record["consumed"],
            "superseded": record["superseded"], "attempts": record["attempts"], "expired": bool(expires) and expires <= _now()}


def state(record):
    """"verified" | "superseded" | "locked" | "expired" | "pending" for a `row`."""
    if record["verified"]:
        return "verified"
    if record["superseded"]:
        return "superseded"
    if record["attempts"] >= MAX_ATTEMPTS:
        return "locked"
    if record["expired"]:
        return "expired"
    return "pending"


def consume(verification_id, channel, address):
    """Use a verified code once (at signup): True when it was verified for exactly this channel and address and not used before. SAP's Consume
    has no parameters, so the channel and address are compared here first; any refusal is False. Other SAP failures raise sap_client.SapError."""
    record = sap_core.row(verification_id)
    if (record is None or record["channel"] != channel or record["address"].strip().lower() != str(address or "").strip().lower()
            or not record["verified"] or record["consumed"] or record["superseded"]):
        return False
    try:
        return sap_core.consume(verification_id)
    except sap_client.SapError as err:
        if err.code in ("OTP_ALREADY_USED", "OTP_NOT_VERIFIED", "OTP_EXPIRED", "OTP_SUPERSEDED", "NOT_FOUND"):
            return False
        raise
