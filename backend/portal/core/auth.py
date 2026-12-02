"""Customer session tokens, login throttling and the route guard for the portal. The customer record is SAP's (T009, sap_customers).

A signed token ties every request to the customer who logged in (their RequestID, a string such as CR00000001), and the guard also
enforces which stage of the lifecycle may use an endpoint:

  draft / returned      -> may fill in and submit the onboarding form
  maker_review / checker_review -> wait for the review (read-only)
  active                -> everything else (loans, documents, profile change requests); agreements never gate the portal
  change_requested      -> a change request of the customer's details is with the maker or checker

The stage comes from T009 PortalStatus (ZDO_LAS_PSTAT, plan §10.1), read from SAP on every call, so a customer who is returned or
approved is moved at once. Nothing is stored here: the login throttle is the T032 table (sap_core), not process memory.
"""
import hashlib
import logging
import os
import secrets
import time
from datetime import datetime, timezone
from functools import wraps

from flask import g, jsonify, request
from itsdangerous import BadSignature, SignatureExpired, URLSafeTimedSerializer

from portal.integrations import sap_client
from portal.services import sap_core

log = logging.getLogger(__name__)

TOKEN_MAX_AGE_SECONDS = 12 * 60 * 60

_secret = os.getenv("AUTH_SECRET_KEY")
if not _secret:
    # Tokens still work, but every restart logs everyone out. Set AUTH_SECRET_KEY in .env to keep sessions.
    _secret = secrets.token_hex(32)
    log.warning("AUTH_SECRET_KEY is not set; using a temporary key. Customer sessions end when the server restarts.")
_serializer = URLSafeTimedSerializer(_secret, salt="vendor-portal-session")

# Lifecycle stages a customer can be in, derived from T009 PortalStatus (sap_customers.STAGE_OF_PORTAL_STATUS).
STAGE_DRAFT = "draft"                    # signed up, form not submitted
STAGE_MAKER_REVIEW = "maker_review"
STAGE_CHECKER_REVIEW = "checker_review"
STAGE_APPROVED = "approved"              # kept for callers; the portal opens at approval, so no status maps to it any more
STAGE_ACTIVE = "active"
STAGE_RETURNED = "returned"              # sent back to the customer with the fields to correct
STAGE_REJECTED = "rejected"              # final rejection
STAGE_CHANGE_REQUESTED = "change_requested"  # the customer asked to change details; waiting for the review
STAGE_AGREEMENT = "agreement"                # kept for callers; no status maps to it (agreements no longer gate the portal)
STAGE_AGREEMENT_SIGNED = "agreement_signed"  # kept for callers; likewise

# T009 PortalStatus codes (ZDO_LAS_PSTAT). The STATUS_* names are the ones the portal always used; their values are now the SAP codes, so
# `vendor["status"] == auth.STATUS_ACTIVE` still reads right.
STATUS_DRAFT = "00"
STATUS_MAKER_REVIEW = "01"
STATUS_APPROVED = "02"
STATUS_REJECTED = "03"
STATUS_RETURNED = "04"
STATUS_CHECKER_REVIEW = "05"
STATUS_RESUBMITTED = "06"
STATUS_AGREEMENT_SENT = "07"
STATUS_AGREEMENT_SIGNED = "08"
STATUS_ACTIVE = "09"
STATUS_CHANGE_REQ_MAKER = "10"
STATUS_CHANGE_REQ_CHECKER = "11"
STATUSES_CHANGE_REQUESTED = (STATUS_CHANGE_REQ_MAKER, STATUS_CHANGE_REQ_CHECKER)


def stage_for(status, submission_round=0):
    """Map a T009 PortalStatus code to a lifecycle stage. An unknown or blank code opens nothing (treated as rejected)."""
    from portal.services import sap_customers  # a cycle at import time: sap_customers reads the stage names above

    return sap_customers.stage_for(status)


def error_response(err):
    """The JSON a route answers for a SapError: its plain words and code with the status the client chose (409 for a stale record,
    503 when SAP cannot be reached). The SAP detail is in the log, never in the answer."""
    body, status = err.as_response()
    return jsonify(body), status


SESSION_SCOPE = "SESSION"


def start_session(vendor_id):
    """Records that this customer has just signed in: every session token issued before now stops working (one sign-in at a time, per
    customer). The mark lives in SAP's cache table and lasts as long as the longest session (the remember-me cookie's 30 days)."""
    sap_core.cache_put(f"SESS:{vendor_id}", SESSION_SCOPE, {"at": int(time.time())}, REMEMBER_MAX_AGE_SECONDS)


def _signed_in_elsewhere(vendor_id, issued_at):
    """Whether a later sign-in of this customer replaced the session that issued_at belongs to. An unreadable mark does not end a session
    here (the customer row was read just before, and that check still refuses when SAP is down)."""
    try:
        marker = sap_core.cache_get(f"SESS:{vendor_id}")
    except sap_client.SapError:
        return False
    if not isinstance(marker, dict):
        return False
    return issued_at < float(marker.get("at") or 0)


def issue_token(vendor_id, email):
    return _serializer.dumps({"vid": str(vendor_id), "email": email})


# The remember-me cookie: set at sign-in, read by the installed app to resume its session without typing the password again.
REMEMBER_COOKIE = "cs_session"
REMEMBER_MAX_AGE_SECONDS = 30 * 24 * 60 * 60


def _cookie_options():
    # Secure unless SESSION_COOKIE_SECURE=0 (local http only). SameSite Lax by default; set SESSION_COOKIE_SAMESITE=None
    # when the app and the API are on different sites (then Secure is required).
    return {"httponly": True, "secure": os.getenv("SESSION_COOKIE_SECURE", "1") != "0",
            "samesite": os.getenv("SESSION_COOKIE_SAMESITE", "Lax"), "path": "/"}


def set_remember_cookie(response, vendor_id, email):
    response.set_cookie(REMEMBER_COOKIE, issue_token(vendor_id, email), max_age=REMEMBER_MAX_AGE_SECONDS, **_cookie_options())
    return response


def clear_remember_cookie(response):
    response.delete_cookie(REMEMBER_COOKIE, **_cookie_options())
    return response


def _token(max_age=TOKEN_MAX_AGE_SECONDS):
    """(payload, issued_at as epoch seconds) of a valid session token, or (None, None).

    The token comes from the Authorization header (this tab's session, 12 hours), or else from the remember-me cookie
    (the installed app's session, 30 days). The cookie is HttpOnly: scripts cannot read it, the browser sends it."""
    header = request.headers.get("Authorization", "")
    if header.lower().startswith("bearer "):
        raw = header[7:].strip()
    else:
        raw = request.cookies.get(REMEMBER_COOKIE, "")
        max_age = REMEMBER_MAX_AGE_SECONDS
    if not raw:
        return None, None
    try:
        payload, issued = _serializer.loads(raw, max_age=max_age, return_timestamp=True)
    except (BadSignature, SignatureExpired):
        return None, None
    if not isinstance(payload, dict) or not payload.get("vid"):
        return None, None
    return payload, issued.replace(tzinfo=timezone.utc).timestamp() if isinstance(issued, datetime) else float(issued)


def _token_payload():
    return _token()[0]


def current_vendor_id():
    """The customer's RequestID from a valid token, or None (for public endpoints that behave differently when signed in)."""
    payload = _token_payload()
    return str(payload["vid"]) if payload else None


def _requested_vendor_id():
    """The customer id the caller is asking about, wherever this endpoint takes it."""
    candidates = [
        (request.view_args or {}).get("vendor_id"),
        request.args.get("vendor_id") or request.args.get("vendor"),
        request.form.get("vendor_id"),
    ]
    body = request.get_json(silent=True)
    if isinstance(body, dict):
        candidates.append(body.get("vendor_id"))
    for value in candidates:
        if value not in (None, ""):
            return value
    return None


def _changed_after(password_changed_at, issued_at):
    """Whether the password changed after this token was issued (a token from before a password change is dead)."""
    if not password_changed_at:
        return False
    try:
        changed = datetime.fromisoformat(str(password_changed_at).replace("Z", "+00:00"))
    except ValueError:
        return False
    if changed.tzinfo is None:
        changed = changed.replace(tzinfo=timezone.utc)
    return changed.timestamp() > issued_at + 1  # a second of slack: the token issued with the change itself must live


def vendor_required(*allowed_stages):
    """Require a valid customer token (and, when given, one of `allowed_stages`).

    Sets `g.vendor` to the customer's current {vendor_id, email, status (the PortalStatus code), stage, submission_round, source}, read
    from SAP on every call (one light $select). SAP not answering is a plain 503, never a pass.
    """
    def decorator(view):
        @wraps(view)
        def wrapper(*args, **kwargs):
            payload, issued_at = _token()
            if payload is None:
                return jsonify({"error": "Please sign in again.", "code": "unauthenticated"}), 401

            requested = _requested_vendor_id()
            if requested is not None and str(requested) != str(payload["vid"]):
                return jsonify({"error": "You can only access your own account.", "code": "forbidden"}), 403

            from portal.services import sap_customers

            try:
                row = sap_customers.get_auth_row(payload["vid"])
            except sap_client.SapError as err:
                return error_response(err)
            if row is None or _changed_after(row.get("password_changed_at"), issued_at):
                return jsonify({"error": "Please sign in again.", "code": "unauthenticated"}), 401
            if _signed_in_elsewhere(payload["vid"], issued_at):
                return jsonify({"error": "This account was signed in from another device, so this session has ended. Please sign in again.", "code": "session_replaced"}), 401

            vendor = {
                "vendor_id": row["vendor_id"], "email": row.get("email"), "status": row.get("status"), "stage": row["stage"],
                "submission_round": row.get("submission_round"), "source": row.get("source"), "etag": row.get("etag"),
            }
            if allowed_stages and vendor["stage"] not in allowed_stages:
                return jsonify({
                    "error": "This isn't available for your account yet.",
                    "code": "stage_not_allowed",
                    "stage": vendor["stage"],
                }), 403
            g.vendor = vendor
            return view(*args, **kwargs)
        return wrapper
    return decorator


# --- login throttling -------------------------------------------------------------------------------------
# T032 (sap_core), so the count is the same on every worker and survives a restart. Per e-mail and client address, 5 failures in a 15 minute
# window. A separate counter guards the password change (PWD_CHANGE_FAIL), so a stolen session cannot spend the login's tries.
_MAX_FAILURES = 5
_WINDOW_SECONDS = 15 * 60
_TRIES_ALLOWED = _MAX_FAILURES - 1   # SAP's Hit blocks the try AFTER `limit`: the 5th failure is the first one refused
LOGIN = "LOGIN_FAIL"
PASSWORD_CHANGE = "PWD_CHANGE_FAIL"


def _throttle_key(email):
    return hashlib.sha256(f"{str(email or '').strip().lower()}|{request.remote_addr}".encode("utf-8")).hexdigest()


def login_blocked_for(email, scope=LOGIN):
    """Seconds the caller must still wait, or 0. Raises sap_client.SapError when SAP cannot be asked (the route answers 503)."""
    return sap_core.blocked(scope, _throttle_key(email), maximum=_TRIES_ALLOWED, window_seconds=_WINDOW_SECONDS)


def record_login_failure(email, scope=LOGIN):
    """Count one failure; returns the seconds to wait when this was the one that blocks (else 0)."""
    result = sap_core.hit(scope, _throttle_key(email), window_seconds=_WINDOW_SECONDS, maximum=_TRIES_ALLOWED)
    return result["retry_after"] if result["blocked"] else 0


def clear_login_failures(email, scope=LOGIN):
    sap_core.clear(scope, _throttle_key(email))
