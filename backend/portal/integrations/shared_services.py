"""The shared services API (SHARED_SERVICES_URL): emails sent from templates and the email verification codes (when the shared service
answers them: see email_otp.py). Never raises into a request: a failed email is logged.

Invoices are retired (plan §9): the invoice and MSME invoice emails that were built here are gone. Customer e-mails (return, approval,
agreement) are sent by LAS; the portal sends the OTP codes, the sign-up credentials, the registration and change-request notices.

Moved out of app.py (2026-11-17 restructure); behaviour unchanged."""
import logging
from datetime import datetime
from urllib.parse import quote

import requests
from flask import jsonify

from portal.integrations import email_otp, las_mail
from portal.services.vendors import EMAIL_API_URL, EMAIL_VERIFICATION_API_URL, FRONTEND_BASE_URL, IST, MAKER_EMAIL, REVIEW_DAYS, SUPPORT_EMAIL

log = logging.getLogger(__name__)

def _send_email(to, subject, template_name, params, cc=None):
    """Call the shared email service. Never raises: a failed email must not fail the request."""
    body = {
        "to": to,
        "subject": subject,
        "template_name": template_name,
        "params": params,
    }
    if cc:
        body["cc"] = cc
    try:
        requests.post(EMAIL_API_URL, json=body, timeout=10).raise_for_status()
        return True
    except requests.RequestException as err:
        log.warning("Email '%s' to %s failed: %s", template_name, to, err)
        return False


def _email_verification_headers():
    # Kept in one place: when the shared service switches authentication on, this becomes the API key header.
    return {"X-App-Id": "vss"}


def _email_verification_request(method, path, **kwargs):
    """Call the shared email-verification service. Returns the response, or None if it could not be reached.

    With SMTP set up the portal answers it itself (email_otp.py, 2026-11-17), so the code goes out in LAS's template;
    the answer has the same shape, so every caller is unchanged."""
    if email_otp.enabled():
        return email_otp.request(method, path, **kwargs)
    try:
        return requests.request(
            method,
            f"{EMAIL_VERIFICATION_API_URL}{path}",
            headers=_email_verification_headers(),
            # Sending the code can take 20+ seconds on the shared service (it waits for the mail server).
            timeout=45,
            **kwargs,
        )
    except requests.RequestException as err:
        # Never log the request body: it carries the one-time code.
        log.warning("Email verification request (%s) failed: %s", method, err)
        return None


def _email_verification_unavailable():
    return jsonify({"success": False, "message": "Email verification is unavailable right now. Please try again shortly."}), 503


def _relay_email_verification(upstream):
    """Pass the shared service's answer (body, status code, Retry-After) straight back to the browser."""
    if upstream is None:
        return _email_verification_unavailable()
    try:
        body = upstream.json()
    except ValueError:
        return jsonify({"success": False, "message": "Email verification returned an unexpected response."}), 502
    response = jsonify(body)
    response.status_code = upstream.status_code
    if upstream.headers.get("Retry-After"):
        response.headers["Retry-After"] = upstream.headers["Retry-After"]
    return response


def _verified_email_error(verification_id, email):
    """Return (message, status) unless `verification_id` is a verified verification of `email`.

    The shared service's status endpoint is the source of truth, so this is checked on the server whatever
    the browser claims.
    """
    if not isinstance(verification_id, str) or not verification_id.strip():
        return "Verify your email address before submitting.", 403

    upstream = _email_verification_request("GET", f"/{quote(verification_id.strip(), safe='')}/status")
    if upstream is None:
        return "Email verification is unavailable right now. Please try again shortly.", 503
    if upstream.status_code in (400, 404):
        return "Verify your email address before submitting.", 403
    if not upstream.ok:
        return "Email verification could not be confirmed. Please try again.", 502

    try:
        body = upstream.json()
    except ValueError:
        return "Email verification could not be confirmed. Please try again.", 502

    verified_email = str(body.get("email") or "").strip().lower()
    if body.get("status") != "verified" or verified_email != str(email or "").strip().lower():
        return "Verify your email address before submitting.", 403
    return None


def _now_ist_text():
    return datetime.now(IST).strftime("%d %b %Y, %I:%M %p IST")


def _send_customer_email(to, message):
    """A customer's email in LAS's template (las_mail.py) when SMTP is set up: True once sent. None without SMTP, so the
    caller sends the shared service's template instead. Never raises."""
    if not las_mail.configured():
        return None
    try:
        return las_mail.send(to, message)
    except Exception:  # an email problem must never fail the request
        log.exception("Customer email failed")
        return False


def _send_registration_emails(vendor_id, vendor_name, vendor_email, resubmission=False):
    request_id = f"VR-{vendor_id}"
    # The customer's acknowledgement in LAS's template (2026-11-17); the shared service's without SMTP.
    kind = "resubmission" if resubmission else "registration"
    if _send_customer_email(vendor_email, las_mail.request_received(vendor_name, request_id, REVIEW_DAYS, SUPPORT_EMAIL, kind)) is None:
        _send_email(
            vendor_email,
            "We've received your updated application" if resubmission else "We've received your registration request",
            "vendor_registration_received",
            {
                "vendor_name": vendor_name,
                "review_days": REVIEW_DAYS,
                "request_id": request_id,
                "support_email": SUPPORT_EMAIL,
            },
        )
    _send_email(
        MAKER_EMAIL,
        f"Customer application resubmitted - {vendor_name}" if resubmission else f"New customer registration awaiting review - {vendor_name}",
        "vendor_registration_submitted",
        {
            "vendor_name": vendor_name,
            "submitted_by": f"{vendor_name} ({vendor_email})",
            "submitted_at": _now_ist_text(),
            "request_id": request_id,
            "review_url": FRONTEND_BASE_URL,
        },
    )
