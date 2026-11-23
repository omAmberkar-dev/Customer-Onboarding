"""Signing in and changing the password.

Moved out of app.py (2026-11-17 restructure); behaviour unchanged."""
import hashlib
import hmac

from flask import Blueprint, g, jsonify, request
from mysql.connector import Error as MySQLError

from portal.core import auth
from portal.core.db import error_response, get_connection
from portal.api.onboarding import login_captcha

bp = Blueprint("account", __name__)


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

    wait = auth.login_blocked_for(email)
    if wait:
        response = jsonify({"error": "Too many failed attempts. Please try again in a few minutes."})
        response.status_code = 429
        response.headers["Retry-After"] = str(wait)
        return response

    # The security check, issued and checked here (login_captcha.py), before the password is looked at: no sign-in
    # without it, whatever calls this endpoint.
    captcha_problem = login_captcha.verify(data.get("captcha_id"), data.get("captcha"))
    if captcha_problem:
        return jsonify({"error": captcha_problem, "code": "captcha_invalid", "field": "captcha"}), 400

    conn = None
    cursor = None
    try:
        conn = get_connection()
        cursor = conn.cursor(dictionary=True)
        # Any vendor with credentials can sign in; what they can do afterwards depends on their stage.
        cursor.execute(
            "SELECT vendor_id, email, password, status, submission_round FROM vendor "
            "WHERE LOWER(TRIM(email)) = %s AND password IS NOT NULL "
            "ORDER BY (LOWER(status) = 'rejected'), vendor_id DESC LIMIT 1",
            (email.strip().lower(),),
        )
        vendor = cursor.fetchone()

        submitted_hash = hashlib.sha256(password.encode("utf-8")).hexdigest()
        stored_hash = vendor.get("password") if vendor else None
        if not stored_hash or not hmac.compare_digest(str(stored_hash), submitted_hash):
            auth.record_login_failure(email)
            return jsonify({"error": "Invalid email or password"}), 401

        auth.clear_login_failures(email)
        stage = auth.stage_for(vendor["status"], vendor.get("submission_round"))
        if stage == auth.STAGE_REJECTED:
            # No session for a rejected application. The vendor is told why and can start a new application.
            return jsonify({"error": "Your application was not approved.", "code": "application_rejected"}), 403
        return jsonify(
            {
                "message": "Login successful",
                "vendor_id": vendor["vendor_id"],
                "email": vendor["email"],
                "status": vendor["status"],
                "stage": stage,
                "token": auth.issue_token(vendor["vendor_id"], vendor["email"]),
            }
        ), 200
    except MySQLError as err:
        return error_response(err)
    finally:
        if cursor is not None:
            cursor.close()
        if conn is not None:
            conn.close()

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
    """A signed-in vendor (any stage except rejected) chooses their own password, e.g. instead of the emailed one."""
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
    # The same throttle as the login: a stolen session must not be able to guess the current password.
    wait = auth.login_blocked_for(email)
    if wait:
        response = jsonify({"error": "Too many failed attempts. Please try again in a few minutes."})
        response.status_code = 429
        response.headers["Retry-After"] = str(wait)
        return response

    conn = None
    cursor = None
    try:
        conn = get_connection()
        cursor = conn.cursor(dictionary=True)
        cursor.execute("SELECT password FROM vendor WHERE vendor_id = %s", (vendor_id,))
        row = cursor.fetchone()
        stored_hash = row.get("password") if row else None
        submitted_hash = hashlib.sha256(current.encode("utf-8")).hexdigest()
        if not stored_hash or not hmac.compare_digest(str(stored_hash), submitted_hash):
            auth.record_login_failure(email)
            return jsonify({"error": "Current password is incorrect"}), 403

        auth.clear_login_failures(email)
        cursor.execute(
            "UPDATE vendor SET password = %s WHERE vendor_id = %s",
            (hashlib.sha256(new.encode("utf-8")).hexdigest(), vendor_id),
        )
        conn.commit()
        return jsonify({"message": "Your password has been changed."}), 200
    except MySQLError as err:
        return error_response(err)
    finally:
        if cursor is not None:
            cursor.close()
        if conn is not None:
            conn.close()
