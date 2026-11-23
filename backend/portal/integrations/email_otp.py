"""Email verification done by the portal itself (2026-11-17), so the code reaches the customer in LAS's template
(las_mail.verification_code) instead of the shared service's. Used whenever SMTP is set up; EMAIL_VERIFICATION_VIA=shared
keeps the shared service. The rules are the WhatsApp code's (phone_verification.py) and LAS's own (email-otp.mjs):

    send     a 6-digit code; only a keyed hash of it is kept; a newer code for the same address supersedes the older one
    limits   valid 10 minutes, 5 attempts, a new code after 60 s, 5 codes an hour per address
    verify   the attempt is counted first, then the code compared in constant time
    status   pending | verified | expired | locked | superseded | not_found, with the address

request(method, path, json=...) answers like the shared service's HTTP API (a response with .status_code, .ok, .headers and
.json()), so shared_services._email_verification_request can hand it to every caller unchanged: the onboarding and sign-up
routes, the sign-up's verified-email check and the agreement signing code. Kept in this process's memory (one gunicorn
process; gunicorn.conf.py): a restart only drops codes at most 10 minutes old. Never logged: the address and the code.
"""
import hashlib
import hmac
import os
import re
import secrets
import threading
import time
import uuid

from portal.integrations import las_mail

CODE_LENGTH = 6
MAX_ATTEMPTS = 5
VALID_SECONDS = 10 * 60
RESEND_SECONDS = 60
MAX_SENDS_PER_HOUR = 5
KEEP_SECONDS = 24 * 60 * 60
UNAVAILABLE = "Email verification is unavailable right now. Please try again shortly."
_DEAD = {
    "expired": ("This code has expired. Send a new one.", 410),
    "locked": ("Too many incorrect attempts. Send a new code.", 429),
    "superseded": ("A newer email was sent. Use the latest one, or send a new code.", 409),
}
_EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_CODE = re.compile(rf"^\d{{{CODE_LENGTH}}}$")
_KEY = (os.getenv("AUTH_SECRET_KEY") or secrets.token_hex(32)).encode("utf-8")
_records = {}  # verification id -> {email, hash, attempts, at, verified_at, superseded_at}
_lock = threading.Lock()


def enabled():
    return las_mail.configured() and (os.getenv("EMAIL_VERIFICATION_VIA") or "").strip().lower() != "shared"


class Answer:
    """What requests.Response offers the callers: status_code, ok, headers and json()."""

    def __init__(self, status, body, retry_after=None):
        self.status_code = status
        self.ok = 200 <= status < 400
        self.headers = {"Retry-After": str(retry_after)} if retry_after else {}
        self._body = body

    def json(self):
        return self._body


def _reply(ok, message=None, http_status=200, **extra):
    return Answer(http_status, {"success": ok, **({"message": message} if message else {}), **extra})


def _hash(verification_id, code):
    return hmac.new(_KEY, f"email:{verification_id}:{code}".encode("utf-8"), hashlib.sha256).hexdigest()


def _status(record, now):
    if record["verified_at"]:
        return "verified"
    if record["superseded_at"]:
        return "superseded"
    if record["attempts"] >= MAX_ATTEMPTS:
        return "locked"
    if now - record["at"] >= VALID_SECONDS:
        return "expired"
    return "pending"


def _wait_text(seconds):
    return f"{seconds} seconds" if seconds <= 90 else f"{-(-seconds // 60)} minutes"


def send_code(address, now=None, send=None):
    """Emails a new code to `address`. `send(to, message)` is las_mail.send (replaced in tests)."""
    send = send or las_mail.send
    email = str(address or "").strip().lower()
    if not _EMAIL.match(email) or len(email) > 254:
        return _reply(False, "Enter a valid email address.", 400)
    t = now if now is not None else time.time()
    with _lock:
        for key in [k for k, r in _records.items() if t - r["at"] > KEEP_SECONDS]:
            del _records[key]
        recent = [r for r in _records.values() if r["email"] == email and t - r["at"] < 3600]
        if recent:
            last = max(r["at"] for r in recent)
            if t - last < RESEND_SECONDS:
                wait = max(1, int(RESEND_SECONDS - (t - last) + 0.999))
                return Answer(429, {"success": False, "message": f"Please wait {_wait_text(wait)} before asking for another code.",
                                    "retry_after": wait}, wait)
            if len(recent) >= MAX_SENDS_PER_HOUR:
                wait = max(1, int(3600 - (t - min(r["at"] for r in recent)) + 0.999))
                return Answer(429, {"success": False, "message": f"Too many codes were requested for this address. Try again in {_wait_text(wait)}.",
                                    "retry_after": wait}, wait)
    verification_id = uuid.uuid4().hex
    code = f"{secrets.randbelow(10 ** CODE_LENGTH):0{CODE_LENGTH}d}"
    if not send([email], las_mail.verification_code(code, VALID_SECONDS // 60)):
        return _reply(False, UNAVAILABLE, 503)
    with _lock:
        # The email is out: an older pending code for this address stops working.
        for r in _records.values():
            if r["email"] == email and not r["verified_at"] and not r["superseded_at"]:
                r["superseded_at"] = t
        _records[verification_id] = {"email": email, "hash": _hash(verification_id, code), "attempts": 0, "at": t,
                                     "verified_at": 0, "superseded_at": 0}
    return _reply(True, "We sent a code to your email.", 200, verification_id=verification_id, status="pending",
                  resend_available_at=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(t + RESEND_SECONDS)),
                  expires_in_seconds=VALID_SECONDS)


def verify_code(verification_id, otp, now=None):
    vid = str(verification_id or "").strip()
    code = str(otp or "").strip()
    if not vid:
        return _reply(False, "verification_id and otp are required", 400)
    if not _CODE.match(code):
        return _reply(False, f"Enter the {CODE_LENGTH}-digit code.", 400, status="pending")
    t = now if now is not None else time.time()
    with _lock:
        record = _records.get(vid)
        if record is None:
            return _reply(False, "This verification was not found. Send a new code.", 404, status="not_found")
        state = _status(record, t)
        if state == "verified":
            return _reply(True, "Email address verified.", 200, status="verified", email=record["email"])
        if state != "pending":
            return _reply(False, _DEAD[state][0], _DEAD[state][1], status=state)
        record["attempts"] += 1  # counted first, so guesses cannot get past the limit
        if hmac.compare_digest(_hash(vid, code), record["hash"]):
            record["verified_at"] = t
            return _reply(True, "Email address verified.", 200, status="verified", email=record["email"])
        left = MAX_ATTEMPTS - record["attempts"]
    if left <= 0:
        return _reply(False, _DEAD["locked"][0], _DEAD["locked"][1], status="locked")
    return _reply(False, "That code is not correct.", 400, status="pending", attempts_remaining=left)


def code_status(verification_id, now=None):
    t = now if now is not None else time.time()
    with _lock:
        record = _records.get(str(verification_id or "").strip())
        if record is None:
            return _reply(False, "This verification was not found.", 404, status="not_found")
        return _reply(True, None, 200, status=_status(record, t), email=record["email"])


def request(method, path, json=None, **_):
    """The shared service's API, answered here: POST /send, POST /verify-otp, GET /<id>/status."""
    body = json if isinstance(json, dict) else {}
    if method == "POST" and path == "/send":
        return send_code(body.get("email"))
    if method == "POST" and path == "/verify-otp":
        return verify_code(body.get("verification_id"), body.get("otp"))
    match = re.fullmatch(r"/([^/]+)/status", path or "")
    if method == "GET" and match:
        from urllib.parse import unquote
        return code_status(unquote(match.group(1)))
    return _reply(False, "Not found.", 404)


def clear():
    with _lock:
        _records.clear()
