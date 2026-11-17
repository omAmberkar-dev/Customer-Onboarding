"""The shared services API (SHARED_SERVICES_URL): emails sent from templates, email verification codes, and the
registration / MSME invoice emails built on them. Never raises into a request: a failed email is logged.

Moved out of app.py (2026-11-17 restructure); behaviour unchanged."""
import logging
from datetime import datetime, timedelta
from decimal import Decimal
from urllib.parse import quote

import requests
from flask import jsonify
from mysql.connector import Error as MySQLError

from portal.core.db import get_connection
from portal.integrations import email_otp, las_mail
from portal.services.vendors import EMAIL_API_URL, EMAIL_VERIFICATION_API_URL, ENTERPRISE_APP_URL, FRONTEND_BASE_URL, IST, MAKER_EMAIL, MSME_EVENT_CODE, MSME_INVOICE_TEMPLATE, MSME_PAYMENT_DAYS, REVIEW_DAYS, SUPPORT_EMAIL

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


def _msme_category(msme_status):
    """The category the MSME email shows, or None when the vendor is not an MSME. The portal's own status list is only
    Registered / Not registered / Not applicable (no Micro / Small / Medium), so a "Registered" vendor has no category to give:
    that is sent as "Not specified" rather than guessed. A tier recorded by the enterprise app's form is passed through."""
    status = str(msme_status or "").strip().lower()
    if status in ("micro", "small", "medium"):
        return status.capitalize()
    if status == "registered":
        return "Not specified"
    return None


def _format_amount(value, currency):
    """₹12,50,000.00 for INR (lakh / crore grouping), "USD 1,250,000.00" otherwise: the MSME email shows this verbatim."""
    amount = Decimal(str(value)).quantize(Decimal("0.01"))
    whole, _, fraction = f"{abs(amount):.2f}".partition(".")
    code = (currency or "INR").upper()
    if code == "INR" and len(whole) > 3:
        head, tail, groups = whole[:-3], whole[-3:], []
        while len(head) > 2:
            groups.insert(0, head[-2:])
            head = head[:-2]
        whole = ",".join([head, *groups, tail])
    elif code != "INR":
        whole = f"{int(whole):,}"
    return f"{'-' if amount < 0 else ''}{'₹' if code == 'INR' else code + ' '}{whole}.{fraction}"


def _msme_recipients():
    """Who gets the MSME invoice email: the groups wired to the INVOICE_MSME_RECEIVED event on the enterprise app's
    Configure Emails screen (same database), so one screen controls both apps. Falls back to the maker when the event is not
    set up yet or the lookup fails, so the alert is never silently dropped."""
    conn = cursor = None
    try:
        conn = get_connection()
        cursor = conn.cursor()
        cursor.execute(
            "SELECT DISTINCT m.email_id FROM notification_events e "
            "JOIN notification_event_recipients r ON r.event_id = e.event_id AND r.is_active = 1 "
            "JOIN email_group_members m ON m.group_id = r.group_id AND m.is_active = 1 "
            "WHERE e.event_code = %s AND e.is_active = 1 ORDER BY m.email_id",
            (MSME_EVENT_CODE,),
        )
        emails = [row[0] for row in cursor.fetchall() if row[0]]
    except MySQLError as err:
        log.warning("MSME email recipients lookup failed, using the maker: %s", err)
        emails = []
    finally:
        if cursor is not None:
            cursor.close()
        if conn is not None:
            conn.close()
    return emails or [MAKER_EMAIL]


def _send_msme_invoice_email(vendor, invoice_number, total_amount, currency, invoice_date):
    """Emails the business team that an invoice arrived from an MSME vendor. True when it was sent; False when the vendor
    is not an MSME or the send failed (the caller then falls back to the generic alert).

    The payment deadline is 45 days from the invoice date (today when the invoice carries none), the same rule the enterprise
    app's MSME tracker uses."""
    category = _msme_category(vendor.get("msme_status"))
    if category is None:
        return False
    due = (invoice_date or datetime.now(IST).date()) + timedelta(days=MSME_PAYMENT_DAYS)
    to, *cc = _msme_recipients()
    vendor_name = vendor.get("vendor_legal_name") or ""
    return _send_email(
        to,
        f"MSME invoice received: {vendor_name} {invoice_number}",
        MSME_INVOICE_TEMPLATE,
        {
            "vendor_name": vendor_name,
            "invoice_number": invoice_number,
            "invoice_amount": _format_amount(total_amount, currency) if total_amount is not None else "N/A",
            "msme_category": category,
            "udyam_number": str(vendor.get("udyam_number") or ""),
            "received_at": _now_ist_text(),
            "payment_due_date": due.strftime("%d %b %Y"),
            "review_url": ENTERPRISE_APP_URL,
        },
        cc=cc,
    )


def _send_invoice_emails(vendor_name, vendor_email, invoice_number, total_amount, currency, vendor=None, invoice_date=None):
    """The vendor's receipt, plus the alert to the business team. `vendor` is the vendor row (needs msme_status,
    udyam_number, vendor_legal_name): for an MSME vendor the MSME email replaces the generic "new invoice needs review"
    one, so the maker is not told twice about the same invoice."""
    amount_text = f"{currency or 'INR'} {total_amount:,.2f}" if total_amount is not None else "N/A"
    # The customer's receipt in LAS's template (2026-11-17); the shared service's without SMTP.
    if _send_customer_email(vendor_email, las_mail.invoice_received(vendor_name, invoice_number, amount_text, REVIEW_DAYS, SUPPORT_EMAIL)) is None:
        _send_email(
            vendor_email,
            f"Invoice received - {invoice_number}",
            "invoice_received",
            {
                "vendor_name": vendor_name,
                "invoice_number": invoice_number,
                "invoice_amount": amount_text,
                "review_days": REVIEW_DAYS,
                "support_email": SUPPORT_EMAIL,
            },
        )
    if vendor is not None and _send_msme_invoice_email(vendor, invoice_number, total_amount, currency, invoice_date):
        return
    _send_email(
        MAKER_EMAIL,
        f"New invoice needs review - {invoice_number}",
        "invoice_submitted",
        {
            "vendor_name": vendor_name,
            "invoice_number": invoice_number,
            "invoice_amount": amount_text,
            "submitted_at": _now_ist_text(),
            "review_url": FRONTEND_BASE_URL,
        },
    )
