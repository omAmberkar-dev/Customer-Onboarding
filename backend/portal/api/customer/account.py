"""Signing in and changing the password. The customer is SAP's T009 (sap_customers); the password is T009 PortalPwdHash.

A password hash made before this moved to SAP is the old unsalted SHA-256 hex; it is still accepted, and the first successful login saves a
scrypt hash in its place (plan 17.1). Changing the password sets PwdChangedAt, which ends every token issued before it (auth.vendor_required),
so the response carries a fresh token for the session that changed it."""
from datetime import datetime, timezone

from flask import Blueprint, g, jsonify, request

from portal.core import auth
from portal.api.onboarding import login_captcha, phone_verification
from portal.integrations import sap_client
from portal.services import sap_core, sap_customers, sap_verification, vendors

import logging

log = logging.getLogger(__name__)
bp = Blueprint("account", __name__)


def _too_many(wait):
    response = jsonify({"error": "Too many failed attempts. Please try again in a few minutes."})
    response.status_code = 429
    response.headers["Retry-After"] = str(wait)
    return response


def _now_iso():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


@bp.post("/vendors/login")
def login_vendor():
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify({"error": "Request body must be JSON"}), 400

    email = data.get("email")
    password = data.get("password")
    if not isinstance(email, str) or not email.strip():
        return jsonify({"error": "email is required"}), 400
    if not isinstance(password, str) or not password:
        return jsonify({"error": "password is required"}), 400

    try:
        wait = auth.login_blocked_for(email)
        if wait:
            return _too_many(wait)

        # The security check, issued and checked here (login_captcha.py), before the password is looked at: no sign-in
        # without it, whatever calls this endpoint.
        captcha_problem = login_captcha.verify(data.get("captcha_id"), data.get("captcha"))
        if captcha_problem:
            return jsonify({"error": captcha_problem, "code": "captcha_invalid", "field": "captcha"}), 400

        # Any customer with credentials can sign in; what they can do afterwards depends on their stage. A rejected customer is found too (a live
        # account is preferred), so they are told their application was not approved.
        vendor = sap_customers.by_email(email, include_secrets=True, include_rejected=True)
        stored_hash = vendor.get("password_hash") if vendor else None
        if not stored_hash or not vendors.verify_password(password, stored_hash):
            auth.record_login_failure(email)
            return jsonify({"error": "Invalid email or password"}), 401

        auth.clear_login_failures(email)
        stage = vendor["stage"]
        if stage == auth.STAGE_REJECTED:
            # No session for a rejected application. The customer is told why and can start a new application.
            return jsonify({"error": "Your application was not approved.", "code": "application_rejected"}), 403
        # One session at a time, first come first served: another device already signed in keeps the account (auth.acquire_session).
        sid, held = auth.acquire_session(vendor["vendor_id"], auth.request_session_sid(vendor["vendor_id"]))
        if held:
            return _session_active(vendor, held)
        if vendors.needs_upgrade(stored_hash):
            _upgrade_hash(vendor, password)
        return _signed_in(vendor, sid)
    except auth.SessionLockUnavailable:
        return jsonify({"error": "We can't sign you in right now. Please try again shortly.", "code": "session_unavailable"}), 503
    except sap_client.SapError as err:
        return auth.error_response(err)


def _signed_in(vendor, sid):
    response = jsonify(
        {
            "message": "Login successful",
            "vendor_id": vendor["vendor_id"],
            "email": vendor["email"],
            "status": vendor["status"],
            "stage": vendor["stage"],
            "token": auth.issue_token(vendor["vendor_id"], vendor["email"], sid),
        }
    )
    return auth.set_remember_cookie(response, vendor["vendor_id"], vendor["email"], sid), 200


def _takeover_phone(vendor):
    """The customer's registered mobile number in international form, or '' when there is none the code can go to."""
    phone = phone_verification.normalise_phone(vendor.get("contact_no"))
    return phone if phone_verification.PHONE_RE.match(phone) else ""


def _mask(phone):
    return f"{phone[:3]}{'•' * max(0, len(phone) - 6)}{phone[-3:]}" if phone else ""


def _session_active(vendor, lock):
    """The refusal when another device holds the account: which device (shown on hover) and whether a code can end that session."""
    phone = _takeover_phone(vendor)
    return jsonify({"error": "Another session is already signed in to this account.", "code": "session_active",
                    "device": lock.get("device") or {}, "since": lock.get("at"),
                    "can_sign_out_other": bool(phone), "phone_hint": _mask(phone)}), 409


def _checked_credentials(data):
    """(vendor, None) when the e-mail and password are right (the same throttle as sign-in), else (None, (response, status))."""
    email, password = (data or {}).get("email"), (data or {}).get("password")
    if not isinstance(email, str) or not email.strip() or not isinstance(password, str) or not password:
        return None, (jsonify({"error": "email and password are required"}), 400)
    wait = auth.login_blocked_for(email)
    if wait:
        return None, (_too_many(wait), 429)
    vendor = sap_customers.by_email(email, include_secrets=True, include_rejected=True)
    stored_hash = vendor.get("password_hash") if vendor else None
    if not stored_hash or not vendors.verify_password(password, stored_hash):
        auth.record_login_failure(email)
        return None, (jsonify({"error": "Invalid email or password"}), 401)
    auth.clear_login_failures(email)
    return vendor, None


TAKEOVER_CODES = 2                  # WhatsApp codes allowed to sign the other device out
TAKEOVER_WINDOW_SECONDS = 30 * 60   # the window those codes are counted in


@bp.post("/vendors/session/takeover/send")
def takeover_send():
    """Step 1 of signing the other device out: the right e-mail and password, then a code on WhatsApp to the account's registered mobile."""
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify({"error": "Request body must be JSON"}), 400
    try:
        vendor, problem = _checked_credentials(data)
        if problem:
            return problem
        if auth.read_session_lock(vendor["vendor_id"]) is None:
            return jsonify({"error": "No other session is signed in. Please sign in.", "code": "session_free"}), 409
        phone = _takeover_phone(vendor)
        if not phone:
            return jsonify({"error": "There is no mobile number on this account to send a code to.", "code": "no_phone"}), 400
        # Two WhatsApp codes per takeover window, counted in SAP. The send after the second is refused; the first leaves one attempt.
        counted = sap_core.hit("RATE", f"takeover:{vendor['vendor_id']}", window_seconds=TAKEOVER_WINDOW_SECONDS, maximum=TAKEOVER_CODES)
        if counted["blocked"]:
            wait = counted["retry_after"] or TAKEOVER_WINDOW_SECONDS
            return jsonify({"error": "You have used both code attempts. Please try again later.", "code": "takeover_attempts_used",
                            "retry_after": wait, "attempts_left": 0}), 429
        attempts_left = max(0, TAKEOVER_CODES - counted["count"])
        code = sap_verification.new_code(phone_verification.CODE_LENGTH)
        try:
            verification_id = sap_verification.register(sap_verification.CHANNEL_PHONE, phone, sap_verification.PURPOSE_SESSION_TAKEOVER, code)
        except sap_client.SapError as err:
            if err.code == "OTP_RATE_LIMITED":
                return jsonify({"error": "Please wait a little before asking for another code.", "retry_after": phone_verification.RESEND_SECONDS}), 429
            raise
        try:
            phone_verification._send_whatsapp(phone, code, verification_id)
        except phone_verification.CodeNotSent as err:
            sap_verification.discard(verification_id)
            return jsonify({"error": err.message}), err.status
        return jsonify({"message": "We sent a code to your WhatsApp.", "verification_id": verification_id, "phone_hint": _mask(phone),
                        "resend_after_seconds": phone_verification.RESEND_SECONDS, "expires_in_seconds": sap_verification.VALID_SECONDS,
                        "attempts_left": attempts_left}), 200
    except sap_client.SapError as err:
        return auth.error_response(err)


_TAKEOVER_DEAD = {"expired": ("This code has expired. Send a new one.", 410), "locked": ("Too many incorrect attempts. Send a new code.", 429),
                  "superseded": ("A newer code was sent. Use the latest one.", 409), "already_used": ("A newer code was sent. Use the latest one.", 409),
                  "not_found": ("This verification was not found. Send a new code.", 404)}


@bp.post("/vendors/session/takeover/confirm")
def takeover_confirm():
    """Step 2: the code is right, so the other device is signed out and this one signs in (answers like sign-in)."""
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify({"error": "Request body must be JSON"}), 400
    verification_id, otp = data.get("verification_id"), data.get("otp")
    if not isinstance(verification_id, str) or not verification_id.strip() or not isinstance(otp, str) or not phone_verification.CODE_RE.match(otp.strip()):
        return jsonify({"error": f"Enter the {phone_verification.CODE_LENGTH}-digit code."}), 400
    verification_id, otp = verification_id.strip(), otp.strip()
    try:
        vendor, problem = _checked_credentials(data)
        if problem:
            return problem
        phone = _takeover_phone(vendor)
        outcome = sap_verification.check(verification_id, sap_verification.PURPOSE_SESSION_TAKEOVER, otp)
        if outcome == "wrong":
            return jsonify({"error": "That code is not correct."}), 400
        if outcome != "verified":
            message, status = _TAKEOVER_DEAD.get(outcome, ("This code can't be used. Send a new one.", 400))
            return jsonify({"error": message}), status
        record = sap_verification.row(verification_id)
        if not phone or record is None or record["address"] != phone:
            return jsonify({"error": "This code was not sent to this account."}), 403
        sap_verification.consume(verification_id, sap_verification.CHANNEL_PHONE, phone)
        auth.release_session(vendor["vendor_id"])
        sid, held = auth.acquire_session(vendor["vendor_id"])
        if held:
            return _session_active(vendor, held)
        return _signed_in(vendor, sid)
    except auth.SessionLockUnavailable:
        return jsonify({"error": "We can't sign you in right now. Please try again shortly.", "code": "session_unavailable"}), 503
    except sap_client.SapError as err:
        return auth.error_response(err)


def _upgrade_hash(vendor, password):
    """Replace a legacy hash with a scrypt one. Not part of the sign-in: a failure (a stale ETag after a parallel edit, SAP slow) is only
    logged, and the customer is upgraded at the next login. PwdChangedAt is NOT touched: it would end the session just issued."""
    try:
        sap_customers.patch(vendor["vendor_id"], {}, vendor.get("etag") or "*", secrets={"password_hash": vendors.hash_password(password)})
    except sap_client.SapError as err:
        log.warning("PASSWORD_HASH_UPGRADE_SKIPPED vendor=%s: %s", vendor["vendor_id"], err.code)


_PASSWORD_MIN_LENGTH = 8
_PASSWORD_MAX_LENGTH = 64
_PASSWORD_CHANGE_STAGES = (
    auth.STAGE_DRAFT, auth.STAGE_RETURNED, auth.STAGE_MAKER_REVIEW, auth.STAGE_CHECKER_REVIEW,
    auth.STAGE_AGREEMENT, auth.STAGE_AGREEMENT_SIGNED, auth.STAGE_APPROVED, auth.STAGE_CHANGE_REQUESTED,
    auth.STAGE_ACTIVE,
)


@bp.post("/vendors/me/password")
@auth.vendor_required(*_PASSWORD_CHANGE_STAGES)
def change_vendor_password():
    """A signed-in customer (any stage except rejected) chooses their own password, e.g. instead of the emailed one."""
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify({"error": "Request body must be JSON"}), 400
    current = data.get("current_password")
    new = data.get("new_password")
    if not isinstance(current, str) or not current:
        return jsonify({"error": "current_password is required"}), 400
    if not isinstance(new, str) or not new:
        return jsonify({"error": "new_password is required"}), 400
    if len(new) < _PASSWORD_MIN_LENGTH or len(new) > _PASSWORD_MAX_LENGTH:
        return jsonify({"error": f"The new password must be {_PASSWORD_MIN_LENGTH} to {_PASSWORD_MAX_LENGTH} characters."}), 400
    if new == current:
        return jsonify({"error": "The new password must be different from the current one."}), 400

    vendor_id = g.vendor["vendor_id"]
    email = g.vendor["email"]
    try:
        # Its own counter (PWD_CHANGE_FAIL): a stolen session must not be able to guess the current password, and must not spend the login's tries.
        wait = auth.login_blocked_for(email, auth.PASSWORD_CHANGE)
        if wait:
            return _too_many(wait)

        row = sap_customers.by_email(email, include_secrets=True, include_rejected=True)
        if row is None or row["vendor_id"] != vendor_id:
            row = sap_customers.get(vendor_id, include_secrets=True)
        stored_hash = (row or {}).get("password_hash")
        if not stored_hash or not vendors.verify_password(current, stored_hash):
            auth.record_login_failure(email, auth.PASSWORD_CHANGE)
            return jsonify({"error": "Current password is incorrect"}), 403

        auth.clear_login_failures(email, auth.PASSWORD_CHANGE)
        sap_customers.patch(vendor_id, {}, row.get("etag") or "*",
                            secrets={"password_hash": vendors.hash_password(new), "password_changed_at": _now_iso()})
        response = jsonify({"message": "Your password has been changed.", "token": auth.issue_token(vendor_id, email, g.session_sid)})
        return auth.set_remember_cookie(response, vendor_id, email, g.session_sid), 200
    except sap_client.SapError as err:
        return auth.error_response(err)


@bp.post("/vendors/session/resume")
@auth.vendor_required()
def resume_session():
    """The installed app's start: the remember-me cookie signs the customer in again. Answers the same as sign-in, with a fresh tab token."""
    vendor = g.vendor
    response = jsonify({"vendor_id": vendor["vendor_id"], "email": vendor["email"], "status": vendor["status"], "stage": vendor["stage"],
                        "token": auth.issue_token(vendor["vendor_id"], vendor["email"], g.session_sid)})
    return auth.set_remember_cookie(response, vendor["vendor_id"], vendor["email"], g.session_sid), 200


@bp.post("/vendors/session/end")
def end_session():
    """Sign out: the account is freed for another device, and the remember-me cookie is cleared, so the installed app asks for the password next time."""
    payload, _ = auth._token()
    if payload:
        auth.release_session(payload["vid"], payload.get("sid") or "legacy")
    return auth.clear_remember_cookie(jsonify({"message": "Signed out."})), 200
