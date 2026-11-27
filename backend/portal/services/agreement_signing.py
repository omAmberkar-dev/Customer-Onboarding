"""Signing an agreement, with the codes and the limits kept in SAP, not in this process (SAP-SCHEMA-PLAN §4.2, §4.3, §6.1).

The WhatsApp code is a T031 verification (purpose AGREEMENT): the portal sends the code and registers only an HMAC of it, SAP counts the
attempts and the resend wait atomically. The proof that a code was right travels as a signed, short-lived token and is single use
because T047's creation claims its proof id in SAP (T032 OTP_PROOF) in the same step as the signature. Limits per hour are T032 hits.

    send    -> otp_token   = sign({vid, agreement_id, issued_sha256, phone, nonce, verification_id})         valid OTP_TTL s
    verify  -> proof_token = sign({vid, agreement_id, issued_sha256, phone, verified_at, proof_id})          valid PROOF_TTL s
    sign    -> the proof must match the session's customer, the agreement's CURRENT issued_sha256 and the signatory's phone.

The code itself is never stored, only an HMAC of it. Nothing here keeps state between requests.
"""
import hashlib
import hmac
import os
import re
import secrets
import uuid
from datetime import datetime, timedelta, timezone

from itsdangerous import BadSignature, SignatureExpired, URLSafeTimedSerializer

from portal.integrations import sap_client
from portal.services import sap_core

CODE_LENGTH = 6
OTP_TTL = int(os.getenv("AGREEMENT_OTP_TTL_SECONDS") or 600)
RESEND_AFTER = int(os.getenv("AGREEMENT_OTP_RESEND_SECONDS") or 60)
MAX_ATTEMPTS = int(os.getenv("AGREEMENT_OTP_MAX_ATTEMPTS") or 5)
PROOF_TTL = int(os.getenv("AGREEMENT_OTP_VERIFIED_TTL_SECONDS") or 900)
SENDS_PER_HOUR = 10
SIGNS_PER_HOUR = 10
PREVIEWS_PER_HOUR = 30

IST = timezone(timedelta(hours=5, minutes=30))
_secret = os.getenv("AGREEMENT_OTP_SECRET") or os.getenv("AUTH_SECRET_KEY") or secrets.token_hex(32)
_otp_tokens = URLSafeTimedSerializer(_secret, salt="las-agreement-otp")
_proof_tokens = URLSafeTimedSerializer(_secret, salt="las-agreement-otp-proof")


class SigningError(Exception):
    """A refusal with a machine code for the UI (signingErrors) and the HTTP status to answer."""

    def __init__(self, code, message, status=400, **extra):
        super().__init__(message)
        self.code, self.message, self.status, self.extra = code, message, status, extra


# --- limits (T032, atomic in SAP) -------------------------------------------------------------------------------------
def allow(scope, subject, limit, window=3600):
    """True (and the call is counted) while `subject` has made at most `limit` calls of this kind in the last `window` seconds. An SAP
    outage refuses the call (SigningError sap_unavailable) rather than letting it through uncounted."""
    try:
        return not sap_core.hit("RATE", f"{scope}:{subject}", window_seconds=window, maximum=limit)["blocked"]
    except sap_client.SapError as err:
        raise SigningError("sap_unavailable", "Signing is unavailable right now. Please try again in a few minutes.", 503) from err


# --- phone -----------------------------------------------------------------------------------------------------------
def normalise_mobile(mobile):
    """{dialCode, number} (or a bare 10-digit Indian number) as E.164, or None when it is not a mobile."""
    if isinstance(mobile, dict):
        dial = re.sub(r"\D", "", str(mobile.get("dialCode") or "91"))
        number = re.sub(r"\D", "", str(mobile.get("number") or ""))
    else:
        raw = str(mobile or "").strip()
        digits = re.sub(r"\D", "", raw)
        if raw.startswith("+") and len(digits) > 10:
            dial, number = digits[:-10], digits[-10:]
        else:
            dial, number = "91", digits[-10:] if len(digits) > 10 else digits
    phone = f"+{dial}{number}"
    return phone if re.fullmatch(r"\+[1-9][0-9]{7,14}", phone) and len(number) >= 6 else None


def mask(phone):
    """'+919876543210' -> '+91 ******3210'."""
    if not phone:
        return ""
    digits = phone[-10:] if len(phone) > 10 else phone
    return f"{phone[:-len(digits)]} {'*' * (len(digits) - 4)}{digits[-4:]}".strip()


# --- codes and proofs ------------------------------------------------------------------------------------------------
def _code_hmac(nonce, code):
    return hmac.new(_secret.encode(), f"{nonce}:{code}".encode(), hashlib.sha256).hexdigest()


def issue_code(vid, agreement_id, issued_sha256, phone):
    """(code, otp_token, verification_id). SAP applies the resend wait and the hourly limit (SigningError otp_resend_wait / rate_limited)."""
    allow("agr-otp-send", vid, SENDS_PER_HOUR)
    code = f"{secrets.randbelow(10 ** CODE_LENGTH):0{CODE_LENGTH}d}"
    nonce = uuid.uuid4().hex
    try:
        verification_id = sap_core.register_code("PHONE", phone, "AGREEMENT", _code_hmac(nonce, code), subject_ref=f"{vid}:{agreement_id}", ttl_seconds=OTP_TTL)
    except sap_client.SapError as err:
        if err.code in ("OTP_RATE_LIMITED", "OTP_RESEND_WAIT"):
            raise SigningError("otp_resend_wait", "Please wait before asking for a new code.", 429, retry_after_seconds=RESEND_AFTER) from err
        raise SigningError("sap_unavailable", "Signing is unavailable right now. Please try again in a few minutes.", 503) from err
    token = _otp_tokens.dumps({"v": str(vid), "a": agreement_id, "h": issued_sha256, "p": phone, "n": nonce, "i": verification_id})
    return code, token, verification_id


def release_resend_wait(verification_id):
    """The WhatsApp send failed: drop the registered code so the customer is not made to wait for one that never went out."""
    try:
        sap_core.discard(verification_id)
    except sap_client.SapError:
        pass


def verify_code(vid, agreement_id, otp_token, otp, now_utc=None):
    """The proof_token for a correct code. Raises SigningError otp_expired / otp_attempts_exceeded / invalid_otp / otp_required."""
    try:
        data = _otp_tokens.loads(str(otp_token or ""), max_age=OTP_TTL)
    except SignatureExpired:
        raise SigningError("otp_expired", "This code has expired. Send a new one.", 410)
    except BadSignature:
        raise SigningError("otp_required", "Send a code to your mobile first.", 403)
    if data.get("v") != str(vid) or data.get("a") != agreement_id:
        raise SigningError("otp_required", "Send a code to your mobile first.", 403)
    code = re.sub(r"\s", "", str(otp or ""))
    if not re.fullmatch(rf"[0-9]{{{CODE_LENGTH}}}", code):
        raise SigningError("invalid_otp", "That code is not correct.", 400)
    try:
        sap_core.verify(data["i"], _code_hmac(data["n"], code))
    except sap_client.SapError as err:
        if err.code in ("OTP_EXPIRED", "OTP_SUPERSEDED"):
            raise SigningError("otp_expired", "This code has expired. Send a new one.", 410) from err
        if err.code == "OTP_ALREADY_USED":
            raise SigningError("otp_required", "Send a code to your mobile first.", 403) from err
        if err.code == "OTP_LOCKED":
            raise SigningError("otp_attempts_exceeded", "Too many incorrect attempts. Send a new code.", 429) from err
        if err.code == "OTP_INVALID":
            raise SigningError("invalid_otp", "That code is not correct.", 400) from err
        raise SigningError("sap_unavailable", "Signing is unavailable right now. Please try again in a few minutes.", 503) from err
    verified_at = (now_utc or datetime.now(timezone.utc)).isoformat(timespec="milliseconds").replace("+00:00", "Z")
    proof = _proof_tokens.dumps({"v": str(vid), "a": agreement_id, "h": data["h"], "p": data["p"], "t": verified_at, "id": uuid.uuid4().hex})
    return proof, verified_at


def check_proof(vid, agreement_id, proof_token, issued_sha256, phone):
    """The proof's {verified_at, proof_id} when it still holds for this exact document and phone, else SigningError otp_required."""
    try:
        data = _proof_tokens.loads(str(proof_token or ""), max_age=PROOF_TTL)
    except (BadSignature, SignatureExpired):
        raise SigningError("otp_required", "Verify your mobile again to sign.", 403)
    if (data.get("v"), data.get("a"), data.get("h"), data.get("p")) != (str(vid), agreement_id, issued_sha256, phone):
        raise SigningError("otp_required", "Verify your mobile again to sign.", 403)
    return {"verified_at": data["t"], "proof_id": data["id"]}


def proof_valid_until(proof_token):
    """Seconds the proof still holds (for the UI to resume at the Sign step after a reload), or 0."""
    try:
        _, issued = _proof_tokens.loads(str(proof_token or ""), max_age=PROOF_TTL, return_timestamp=True)
    except (BadSignature, SignatureExpired):
        return 0
    return max(0, int(PROOF_TTL - (datetime.now(timezone.utc) - issued).total_seconds()))


def ist_text(at):
    """'18 Nov 2026, 04:35 PM IST'."""
    return at.astimezone(IST).strftime("%d %b %Y, %I:%M %p IST")
