"""Email verification done by the portal itself (2026-11-17), so the code reaches the customer in LAS's template
(las_mail.verification_code) instead of the shared service's. Used whenever SMTP is set up; EMAIL_VERIFICATION_VIA=shared
keeps the shared service. The rules are the WhatsApp code's (phone_verification.py) and LAS's own (email-otp.mjs):

    send     a 6-digit code; only a keyed hash of it is kept; a newer code for the same address supersedes the older one
    limits   valid 10 minutes, 5 attempts, a new code after 60 s, 5 codes an hour per address
    verify   the attempt is counted first, then the code compared
    status   pending | verified | expired | locked | superseded | not_found, with the address

The code's record is a row of SAP's T031 (services/sap_verification.py), which applies the limits atomically; nothing is kept in this
process. The address and the code are never logged.

request(method, path, json=...) answers like the shared service's HTTP API (a response with .status_code, .ok, .headers and
.json()), so shared_services._email_verification_request can hand it to every caller unchanged: the onboarding and sign-up
routes, the sign-up's verified-email check and the agreement signing code.
"""
import logging
import os
import re
from urllib.parse import unquote

from portal.integrations import las_mail, sap_client
from portal.services import sap_verification

log = logging.getLogger(__name__)

CODE_LENGTH = 6
MAX_ATTEMPTS = sap_verification.MAX_ATTEMPTS
VALID_SECONDS = sap_verification.VALID_SECONDS
RESEND_SECONDS = 60
UNAVAILABLE = "Email verification is unavailable right now. Please try again shortly."
_DEAD = {
    "expired": ("This code has expired. Send a new one.", 410),
    "locked": ("Too many incorrect attempts. Send a new code.", 429),
    "superseded": ("A newer email was sent. Use the latest one, or send a new code.", 409),
}
_EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_CODE = re.compile(rf"^\d{{{CODE_LENGTH}}}$")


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


def _unavailable(err):
    log.warning("Email verification could not use SAP: %s %s", err.code, err.detail)
    return _reply(False, UNAVAILABLE, 503)


def send_code(address, send=None):
    """Emails a new code to `address`. `send(to, message)` is las_mail.send (replaced in tests). SAP registers the code first (and refuses
    a resend inside 60 s or a sixth in the hour: OTP_RATE_LIMITED); a message that cannot be sent drops the code again."""
    send = send or las_mail.send
    email = str(address or "").strip().lower()
    if not _EMAIL.match(email) or len(email) > 254:
        return _reply(False, "Enter a valid email address.", 400)
    code = sap_verification.new_code(CODE_LENGTH)
    try:
        verification_id = sap_verification.register(sap_verification.CHANNEL_EMAIL, email, sap_verification.PURPOSE_SIGNUP_EMAIL, code)
    except sap_client.SapError as err:
        if err.code == "OTP_RATE_LIMITED":
            return Answer(429, {"success": False, "message": "Please wait a little before asking for another code.", "retry_after": RESEND_SECONDS},
                          RESEND_SECONDS)
        return _unavailable(err)
    if not send([email], las_mail.verification_code(code, VALID_SECONDS // 60)):
        sap_verification.discard(verification_id)
        return _reply(False, UNAVAILABLE, 503)
    return _reply(True, "We sent a code to your email.", 200, verification_id=verification_id, status="pending", expires_in_seconds=VALID_SECONDS)


def verify_code(verification_id, otp):
    vid = str(verification_id or "").strip()
    code = str(otp or "").strip()
    if not vid:
        return _reply(False, "verification_id and otp are required", 400)
    if not _CODE.match(code):
        return _reply(False, f"Enter the {CODE_LENGTH}-digit code.", 400, status="pending")
    try:
        outcome = sap_verification.check(vid, sap_verification.PURPOSE_SIGNUP_EMAIL, code)
        record = sap_verification.row(vid) if outcome in ("verified", "wrong") else None
    except sap_client.SapError as err:
        return _unavailable(err)
    if outcome == "verified":
        return _reply(True, "Email address verified.", 200, status="verified", email=(record or {}).get("address", ""))
    if outcome == "wrong":
        left = max(0, MAX_ATTEMPTS - (record["attempts"] if record else MAX_ATTEMPTS))
        if left <= 0:
            return _reply(False, _DEAD["locked"][0], _DEAD["locked"][1], status="locked")
        return _reply(False, "That code is not correct.", 400, status="pending", attempts_remaining=left)
    if outcome == "not_found":
        return _reply(False, "This verification was not found. Send a new code.", 404, status="not_found")
    state = {"already_used": "superseded"}.get(outcome, outcome)
    return _reply(False, _DEAD[state][0], _DEAD[state][1], status=state)


def code_status(verification_id):
    try:
        record = sap_verification.row(str(verification_id or "").strip())
    except sap_client.SapError as err:
        return _unavailable(err)
    if record is None or record["channel"] != sap_verification.CHANNEL_EMAIL:
        return _reply(False, "This verification was not found.", 404, status="not_found")
    return _reply(True, None, 200, status=sap_verification.state(record), email=record["address"])


def consume(verification_id, email):
    """Use a verified e-mail code up once the customer exists (signup). True when SAP took it. Only for codes made here (enabled())."""
    return sap_verification.consume(str(verification_id or "").strip(), sap_verification.CHANNEL_EMAIL, str(email or "").strip().lower())


def request(method, path, json=None, **_):
    """The shared service's API, answered here: POST /send, POST /verify-otp, GET /<id>/status."""
    body = json if isinstance(json, dict) else {}
    if method == "POST" and path == "/send":
        return send_code(body.get("email"))
    if method == "POST" and path == "/verify-otp":
        return verify_code(body.get("verification_id"), body.get("otp"))
    match = re.fullmatch(r"/([^/]+)/status", path or "")
    if method == "GET" and match:
        return code_status(unquote(match.group(1)))
    return _reply(False, "Not found.", 404)
