"""Signing an agreement LAS Central issued, without storing anything (docs/LAS-AGREEMENT-INTEGRATION.md, section 4).

The portal keeps no agreement data, so the WhatsApp code and its proof travel as signed, short-lived tokens:

    send    -> otp_token   = sign({vid, agreement_id, issued_sha256, phone, code_hmac, nonce})          valid OTP_TTL s
    verify  -> proof_token = sign({vid, agreement_id, issued_sha256, phone, verified_at, proof_id})     valid PROOF_TTL s
    sign    -> the proof must match the session's customer, the agreement, Central's CURRENT issued_sha256 and signatory
               phone; Central refuses a proof_id it has seen before (single use) and an issued_sha256 that is not current
               (a re-issue invalidates every code sent for the old document).

Attempt counts, resend waits and rate limits are kept in this worker's memory: approximate across gunicorn workers and
restarts (documented trade-off of "the portal stores nothing"). The code itself is never stored, only an HMAC of it.
"""
import hashlib
import hmac
import os
import re
import secrets
import threading
import time
import uuid
from datetime import datetime, timedelta, timezone

from itsdangerous import BadSignature, SignatureExpired, URLSafeTimedSerializer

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


# --- in-memory limits ------------------------------------------------------------------------------------------------
_lock = threading.Lock()
_hits = {}       # key -> [monotonic times] (sliding one-hour windows)
_attempts = {}   # otp nonce -> wrong guesses
_next_send = {}  # (vid, agreement_id) -> monotonic time the next code may be sent


def _prune(now):
    for key in [k for k, times in _hits.items() if not times or now - times[-1] > 3600]:
        _hits.pop(key, None)
    for key in [k for k, at in _next_send.items() if at < now]:
        _next_send.pop(key, None)
    if len(_attempts) > 10000:
        _attempts.clear()


def allow(key, limit, window=3600, now=None):
    """True (and the call is counted) while `key` has made fewer than `limit` calls in the last `window` seconds."""
    now = time.monotonic() if now is None else now
    with _lock:
        _prune(now)
        recent = [t for t in _hits.get(key, []) if now - t < window]
        if len(recent) >= limit:
            _hits[key] = recent
            return False
        recent.append(now)
        _hits[key] = recent
        return True


def reset_limits():
    with _lock:
        _hits.clear()
        _attempts.clear()
        _next_send.clear()


# --- phone -----------------------------------------------------------------------------------------------------------
def normalise_mobile(mobile):
    """Central's {dialCode, number} (or a bare 10-digit Indian number) as E.164, or None when it is not a mobile."""
    if isinstance(mobile, dict):
        dial = re.sub(r"\D", "", str(mobile.get("dialCode") or "91"))
        number = re.sub(r"\D", "", str(mobile.get("number") or ""))
    else:
        dial, number = "91", re.sub(r"\D", "", str(mobile or ""))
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


def issue_code(vid, agreement_id, issued_sha256, phone, now=None):
    """A new 6-digit code and its otp_token. Raises SigningError otp_resend_wait / rate_limited."""
    now = time.monotonic() if now is None else now
    key = (vid, agreement_id)
    with _lock:
        wait = _next_send.get(key, 0) - now
    if wait > 0:
        raise SigningError("otp_resend_wait", "Please wait before asking for a new code.", 429, retry_after_seconds=int(wait) + 1)
    if not allow(("otp-send", vid), SENDS_PER_HOUR, now=now):
        raise SigningError("rate_limited", "Too many codes were requested. Please try again later.", 429)
    with _lock:
        _next_send[key] = now + RESEND_AFTER
    code = f"{secrets.randbelow(10 ** CODE_LENGTH):0{CODE_LENGTH}d}"
    nonce = uuid.uuid4().hex
    token = _otp_tokens.dumps({"v": int(vid), "a": agreement_id, "h": issued_sha256, "p": phone, "c": _code_hmac(nonce, code), "n": nonce})
    return code, token


def release_resend_wait(vid, agreement_id):
    """The WhatsApp send failed: the customer must not be made to wait for a code that never went out."""
    with _lock:
        _next_send.pop((vid, agreement_id), None)


def verify_code(vid, agreement_id, otp_token, otp, now_utc=None):
    """The proof_token for a correct code. Raises SigningError otp_expired / otp_attempts_exceeded / invalid_otp."""
    try:
        data = _otp_tokens.loads(str(otp_token or ""), max_age=OTP_TTL)
    except SignatureExpired:
        raise SigningError("otp_expired", "This code has expired. Send a new one.", 410)
    except BadSignature:
        raise SigningError("otp_required", "Send a code to your mobile first.", 403)
    if data.get("v") != int(vid) or data.get("a") != agreement_id:
        raise SigningError("otp_required", "Send a code to your mobile first.", 403)
    nonce = data["n"]
    with _lock:
        used = _attempts.get(nonce, 0)
        if used >= MAX_ATTEMPTS:
            locked = True
        else:
            locked = False
            _attempts[nonce] = used + 1  # counted BEFORE comparing, so parallel guesses cannot pass the limit
    if locked:
        raise SigningError("otp_attempts_exceeded", "Too many incorrect attempts. Send a new code.", 429)
    code = re.sub(r"\s", "", str(otp or ""))
    if not re.fullmatch(rf"[0-9]{{{CODE_LENGTH}}}", code) or not hmac.compare_digest(_code_hmac(nonce, code), data["c"]):
        left = MAX_ATTEMPTS - (used + 1)
        if left <= 0:
            raise SigningError("otp_attempts_exceeded", "Too many incorrect attempts. Send a new code.", 429)
        raise SigningError("invalid_otp", "That code is not correct.", 400, attempts_remaining=left)
    with _lock:
        _attempts[nonce] = MAX_ATTEMPTS  # a code verifies once
    verified_at = (now_utc or datetime.now(timezone.utc)).isoformat(timespec="milliseconds").replace("+00:00", "Z")
    proof = _proof_tokens.dumps({"v": int(vid), "a": agreement_id, "h": data["h"], "p": data["p"], "t": verified_at, "id": uuid.uuid4().hex})
    return proof, verified_at


def check_proof(vid, agreement_id, proof_token, issued_sha256, phone):
    """The proof's {verified_at, proof_id} when it still holds for this exact document and phone, else SigningError otp_required."""
    try:
        data = _proof_tokens.loads(str(proof_token or ""), max_age=PROOF_TTL)
    except (BadSignature, SignatureExpired):
        raise SigningError("otp_required", "Verify your mobile again to sign.", 403)
    if (data.get("v"), data.get("a"), data.get("h"), data.get("p")) != (int(vid), agreement_id, issued_sha256, phone):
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
