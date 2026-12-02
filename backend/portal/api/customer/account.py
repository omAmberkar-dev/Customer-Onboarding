"""Signing in and changing the password. The customer is SAP's T009 (sap_customers); the password is T009 PortalPwdHash.

A password hash made before this moved to SAP is the old unsalted SHA-256 hex; it is still accepted, and the first successful login saves a
scrypt hash in its place (plan 17.1). Changing the password sets PwdChangedAt, which ends every token issued before it (auth.vendor_required),
so the response carries a fresh token for the session that changed it."""
from datetime import datetime, timezone

from flask import Blueprint, g, jsonify, request

from portal.core import auth
from portal.api.onboarding import login_captcha
from portal.integrations import sap_client
from portal.services import sap_customers, vendors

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
        # One sign-in at a time: this sign-in ends any session the customer had open elsewhere.
        auth.start_session(vendor["vendor_id"])
        stage = vendor["stage"]
        if stage == auth.STAGE_REJECTED:
            # No session for a rejected application. The customer is told why and can start a new application.
            return jsonify({"error": "Your application was not approved.", "code": "application_rejected"}), 403
        if vendors.needs_upgrade(stored_hash):
            _upgrade_hash(vendor, password)
        response = jsonify(
            {
                "message": "Login successful",
                "vendor_id": vendor["vendor_id"],
                "email": vendor["email"],
                "status": vendor["status"],
                "stage": stage,
                "token": auth.issue_token(vendor["vendor_id"], vendor["email"]),
            }
        )
        return auth.set_remember_cookie(response, vendor["vendor_id"], vendor["email"]), 200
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
        response = jsonify({"message": "Your password has been changed.", "token": auth.issue_token(vendor_id, email)})
        return auth.set_remember_cookie(response, vendor_id, email), 200
    except sap_client.SapError as err:
        return auth.error_response(err)


@bp.post("/vendors/session/resume")
@auth.vendor_required()
def resume_session():
    """The installed app's start: the remember-me cookie signs the customer in again. Answers the same as sign-in, with a fresh tab token."""
    vendor = g.vendor
    response = jsonify({"vendor_id": vendor["vendor_id"], "email": vendor["email"], "status": vendor["status"], "stage": vendor["stage"],
                        "token": auth.issue_token(vendor["vendor_id"], vendor["email"])})
    return auth.set_remember_cookie(response, vendor["vendor_id"], vendor["email"]), 200


@bp.post("/vendors/session/end")
def end_session():
    """Sign out: the remember-me cookie is cleared, so the installed app asks for the password next time."""
    return auth.clear_remember_cookie(jsonify({"message": "Signed out."})), 200
