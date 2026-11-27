"""Phone number verification at signup: a 6-digit code sent over WhatsApp through the shared service.

Unlike email verification (where the shared service owns the code), the WhatsApp endpoint only delivers a message, so this module makes the
code and sends it with the approved template; the verification itself (a keyed hash of the code, attempts, expiry, resend and hourly limits,
single use) is a row of SAP's T031 (services/sap_verification.py). Nothing is kept in this process.

The browser only ever holds the `verification_id`. Signup re-checks it on the server with `verified_phone_error` and uses it up with
`consume_verification`.
"""
import logging
import os
import re
from datetime import datetime, timedelta, timezone

import requests
from flask import Blueprint, jsonify, request

from portal.integrations import sap_client
from portal.services import sap_verification

log = logging.getLogger(__name__)
bp = Blueprint("phone_verification", __name__)

CODE_LENGTH = 6
VALID_MINUTES = sap_verification.VALID_SECONDS // 60
RESEND_SECONDS = 60
SEND_TIMEOUT_SECONDS = 30

SHARED_SERVICES_URL = os.getenv("SHARED_SERVICES_URL", "https://fs-quad-shared.azurewebsites.net").rstrip("/")
WHATSAPP_MESSAGES_URL = f"{SHARED_SERVICES_URL}/api/whatsapp/messages"
# The approved Meta template: a body parameter with the code, plus a URL-button parameter (the one-tap "copy code").
OTP_TEMPLATE = os.getenv("WHATSAPP_OTP_TEMPLATE", "fsverifyphone")
OTP_TEMPLATE_LANGUAGE = os.getenv("WHATSAPP_OTP_TEMPLATE_LANGUAGE", "en_US")

PHONE_RE = re.compile(r"^\+[1-9][0-9]{7,14}$")
CODE_RE = re.compile(rf"^[0-9]{{{CODE_LENGTH}}}$")

UNAVAILABLE = "Phone verification is unavailable right now. Please try again shortly."
NOT_VERIFIED = "Verify your phone number before continuing."
DEAD_MESSAGES = {
    "expired": ("This code has expired. Send a new one.", 410),
    "locked": ("Too many incorrect attempts. Send a new code.", 429),
    "superseded": ("A newer code was sent. Use the latest one, or send a new code.", 409),
}


class CodeNotSent(Exception):
    def __init__(self, message, status):
        super().__init__(message)
        self.message, self.status = message, status


def normalise_phone(value):
    return re.sub(r"[\s\-]", "", str(value or ""))


def _reply(success, message=None, http_status=200, **extra):
    """`extra` goes into the body, including its own `status` field (pending / verified / expired ...)."""
    body = {"success": success, **extra}
    if message:
        body["message"] = message
    response = jsonify(body)
    response.status_code = http_status
    return response


def _wait_reply(message, seconds):
    seconds = max(1, int(seconds))
    response = _reply(False, message, 429, retry_after=seconds)
    response.headers["Retry-After"] = str(seconds)
    return response


def _send_whatsapp(phone, code, verification_id):
    """Hand the code to the shared WhatsApp service. `accepted` means Meta took it, not that it was delivered."""
    api_key = os.getenv("SHARED_SERVICE_API_KEY", "").strip()
    if not api_key:
        log.error("SHARED_SERVICE_API_KEY is not set; phone verification codes cannot be sent.")
        raise CodeNotSent(UNAVAILABLE, 503)

    payload = {
        "to": phone,
        "type": "template",
        "template": {
            "name": OTP_TEMPLATE,
            "language": OTP_TEMPLATE_LANGUAGE,
            "components": [
                {"type": "body", "parameters": [{"type": "text", "text": code}]},
                {"type": "button", "sub_type": "url", "index": "0", "parameters": [{"type": "text", "text": code}]},
            ],
        },
        "client_reference": f"dsa-otp-{verification_id}",
    }
    try:
        upstream = requests.post(WHATSAPP_MESSAGES_URL, json=payload, headers={"X-API-Key": api_key}, timeout=SEND_TIMEOUT_SECONDS)
    except requests.RequestException as err:
        # Never log the payload: it carries the phone number and the code.
        log.warning("WhatsApp send failed: %s", type(err).__name__)
        raise CodeNotSent(UNAVAILABLE, 503) from err

    try:
        body = upstream.json()
    except ValueError:
        body = None
    body = body if isinstance(body, dict) else {}
    if upstream.ok and body.get("status") == "accepted":
        return
    if upstream.status_code == 400:
        raise CodeNotSent("Enter a valid phone number.", 400)
    if upstream.status_code == 401:
        log.error("The shared service rejected SHARED_SERVICE_API_KEY (is this app registered in WHATSAPP_APPS?).")
        raise CodeNotSent(UNAVAILABLE, 503)
    log.warning("WhatsApp send was not accepted: HTTP %s, provider_error=%s", upstream.status_code, body.get("provider_error"))
    raise CodeNotSent("We couldn't send the code to WhatsApp. Please check the number and try again.", 502)


def _unavailable(err):
    log.warning("Phone verification could not use SAP: %s %s", err.code, err.detail)
    return _reply(False, UNAVAILABLE, 503)


@bp.post("/vendors/phone-verification/send")
def send_code():
    data = request.get_json(silent=True)
    phone = normalise_phone(data.get("phone") if isinstance(data, dict) else None)
    if not PHONE_RE.match(phone):
        return _reply(False, "Enter a valid phone number with its country code.", 400)

    # SAP registers the code first and applies the resend gap and the hourly limit atomically; then the message goes out; a message that
    # cannot be sent drops the registered code again (so a failed send does not use up the customer's hourly allowance).
    code = sap_verification.new_code(CODE_LENGTH)
    try:
        verification_id = sap_verification.register(sap_verification.CHANNEL_PHONE, phone, sap_verification.PURPOSE_SIGNUP_PHONE, code)
    except sap_client.SapError as err:
        if err.code == "OTP_RATE_LIMITED":
            return _wait_reply("Please wait a little before asking for another code.", RESEND_SECONDS)
        return _unavailable(err)
    try:
        _send_whatsapp(phone, code, verification_id)
    except CodeNotSent as err:
        sap_verification.discard(verification_id)
        return _reply(False, err.message, err.status)

    resend_at = datetime.now(timezone.utc) + timedelta(seconds=RESEND_SECONDS)
    return _reply(
        True, "We sent a code to your WhatsApp.",
        verification_id=verification_id,
        resend_available_at=resend_at.isoformat(),
        expires_in_seconds=VALID_MINUTES * 60,
    )


def _dead_reply(status):
    message, http_status = DEAD_MESSAGES[status]
    return _reply(False, message, http_status, status=status)


@bp.post("/vendors/phone-verification/verify-otp")
def verify_otp():
    data = request.get_json(silent=True)
    data = data if isinstance(data, dict) else {}
    verification_id, otp = data.get("verification_id"), data.get("otp")
    if not isinstance(verification_id, str) or not verification_id.strip() or not isinstance(otp, str):
        return _reply(False, "verification_id and otp are required", 400)
    verification_id, otp = verification_id.strip(), otp.strip()
    if not CODE_RE.match(otp):
        return _reply(False, f"Enter the {CODE_LENGTH}-digit code.", 400, status="pending")

    try:
        outcome = sap_verification.check(verification_id, sap_verification.PURPOSE_SIGNUP_PHONE, otp)
        left = None
        if outcome == "wrong":
            record = sap_verification.row(verification_id)
            left = max(0, sap_verification.MAX_ATTEMPTS - (record["attempts"] if record else sap_verification.MAX_ATTEMPTS))
    except sap_client.SapError as err:
        return _unavailable(err)
    if outcome == "verified":
        return _reply(True, "Phone number verified.", status="verified")
    if outcome == "wrong":
        if left <= 0:
            return _dead_reply("locked")
        return _reply(False, "That code is not correct.", 400, status="pending", attempts_remaining=left)
    if outcome == "not_found":
        return _reply(False, "This verification was not found. Send a new code.", 404, status="not_found")
    return _dead_reply({"already_used": "superseded"}.get(outcome, outcome))


@bp.get("/vendors/phone-verification/<verification_id>/status")
def verification_status(verification_id):
    try:
        record = sap_verification.row(verification_id)
    except sap_client.SapError as err:
        return _unavailable(err)
    if record is None:
        return _reply(False, "This verification was not found.", 404, status="not_found")
    return _reply(True, status=sap_verification.state(record))


def verified_phone_error(verification_id, phone):
    """Return (message, http_status) unless `verification_id` is a verified verification of exactly this phone number, not used before.

    SAP is the source of truth, so signup checks it on the server whatever the browser claims. (A code is used up by consume_verification
    once the customer exists, so one verified phone cannot back several sign-ups.)"""
    if not isinstance(verification_id, str) or not verification_id.strip():
        return NOT_VERIFIED, 403
    try:
        record = sap_verification.row(verification_id.strip())
    except sap_client.SapError as err:
        log.warning("Phone verification lookup failed: %s %s", err.code, err.detail)
        return UNAVAILABLE, 503
    if (record is None or record["channel"] != sap_verification.CHANNEL_PHONE or sap_verification.state(record) != "verified"
            or record["consumed"] or record["address"] != normalise_phone(phone)):
        return NOT_VERIFIED, 403
    return None


def consume_verification(verification_id, phone):
    """Use the verification up once the customer exists: True when SAP took it (verified for this phone, not used before)."""
    return sap_verification.consume(verification_id.strip(), sap_verification.CHANNEL_PHONE, normalise_phone(phone))
