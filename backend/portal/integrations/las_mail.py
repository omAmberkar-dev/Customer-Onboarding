"""The customer's emails in LAS's own template (2026-11-17: "use existing LAS email templates for all customer-facing
emails; customer creation and verification code (OTP) emails must follow LAS templates").

The layout is LAS's (Loans-Against-Securities server/services/customer-emails.mjs): the Fourth Signal mark and the
product name with the date, a red rule, a heading, the greeting, a details table, a green note, an optional button, then
"Regards" and the automated-message footer. The product named is the portal's own (SMTP_FROM_NAME, default "Customer
Central"), since that is where the customer signs in. Sent through the mailbox in SMTP_* (the same settings LAS's mailer
and support_email.py read), with the logo attached inline (cid:las-logo).

Used whenever SMTP is set up (configured()); without it the callers fall back to the shared service's templates. Every
value is escaped in the HTML and kept to one line in headers. Nothing is logged but the failure's kind: never the
address, the password or the code.
"""
import html
import logging
import os
import smtplib
import ssl
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage
from email.utils import formataddr
from pathlib import Path

log = logging.getLogger(__name__)

TIMEOUT_SECONDS = 20
LOGO_CID = "las-logo"
LOGO = Path(__file__).with_name("assets") / "fs-logo.png"
IST = timezone(timedelta(hours=5, minutes=30))


def configured():
    return all((os.getenv(name) or "").strip() for name in ("SMTP_HOST", "SMTP_USER", "SMTP_PASS"))


def _one_line(value):
    return " ".join(str(value or "").split())


def brand():
    return _one_line(os.getenv("SMTP_FROM_NAME")) or "Customer Self Service Portal"


def _date(at):
    return at.astimezone(IST).strftime("%d %b %Y").lstrip("0")


def _html(c, rows, at):
    esc = lambda v: html.escape(str(v if v is not None else ""), quote=True)  # noqa: E731
    cell = "padding:14px 18px;border-top:1px solid #e5e7eb;font-size:15px;"
    table = "".join(
        f'<tr><td style="{cell}{"" if i else "border-top:0;"}color:#6b7280;width:42%;">{esc(k)}</td>'
        f'<td style="{cell}{"" if i else "border-top:0;"}color:#111827;font-weight:700;">{esc(v)}</td></tr>'
        for i, (k, v) in enumerate(rows)
    )
    code = (
        '<tr><td style="padding:0 32px 22px;"><div style="border:1px solid #e5e7eb;background:#f9fafb;text-align:center;padding:20px 18px;">'
        '<div style="font-size:13px;color:#6b7280;letter-spacing:.04em;text-transform:uppercase;padding-bottom:8px;">Verification code</div>'
        f'<div style="font-size:34px;font-weight:700;letter-spacing:10px;color:#111827;font-family:\'Courier New\',Courier,monospace;">{esc(c["code"])}</div>'
        "</div></td></tr>"
        if c.get("code") else ""
    )
    details = (
        '<tr><td style="padding:0 32px;"><table role="presentation" width="100%" cellpadding="0" cellspacing="0" '
        f'style="border:1px solid #e5e7eb;">{table}</table></td></tr>'
        if rows else ""
    )
    action = (
        f'<tr><td style="padding:8px 32px 0;"><a href="{esc(c["action"][1])}" style="display:inline-block;background:#c8102e;'
        'color:#ffffff;text-decoration:none;font-weight:600;font-size:15px;padding:11px 22px;border-radius:6px;">'
        f'{esc(c["action"][0])}</a></td></tr>'
        if c.get("action") else ""
    )
    name = esc(brand())
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><title>{esc(c["title"])}</title></head>
<body style="margin:0;padding:0;background:#f3f4f6;font-family:Arial,Helvetica,sans-serif;color:#1f2937;">
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="background:#f3f4f6;padding:24px 12px;"><tr><td align="center">
<table role="presentation" width="640" cellpadding="0" cellspacing="0" style="max-width:640px;width:100%;background:#ffffff;border:1px solid #e5e7eb;">
  <tr><td style="padding:18px 32px;border-bottom:3px solid #c8102e;">
    <table role="presentation" width="100%" cellpadding="0" cellspacing="0"><tr>
      <td style="vertical-align:middle;"><img src="cid:{LOGO_CID}" alt="" height="40" style="height:40px;vertical-align:middle;border:0;"><span style="font-size:22px;font-weight:700;color:#111827;vertical-align:middle;padding-left:14px;">{name}</span></td>
      <td align="right" style="vertical-align:middle;font-size:14px;color:#6b7280;white-space:nowrap;">{esc(_date(at))}</td>
    </tr></table>
  </td></tr>
  <tr><td style="padding:32px 32px 0;">
    <h1 style="margin:0 0 20px;font-size:24px;line-height:1.3;color:#111827;">{esc(c["title"])}</h1>
    <p style="margin:0 0 14px;font-size:16px;line-height:1.6;">Dear {esc(c["greeting"])},</p>
    <p style="margin:0 0 22px;font-size:16px;line-height:1.6;">{esc(c["body"])}</p>
  </td></tr>
  {code}
  {details}
  <tr><td style="padding:22px 32px 0;">
    <div style="background:#eef6f1;border-left:4px solid #1e7b47;padding:16px 18px;font-size:15px;line-height:1.5;color:#1f2937;">{esc(c["note"])}</div>
  </td></tr>
  {action}
  <tr><td style="padding:28px 32px 24px;font-size:15px;line-height:1.6;">Regards,<br><strong>{name}</strong> · Fourth Signal</td></tr>
  <tr><td style="padding:14px 32px;background:#f9fafb;border-top:1px solid #e5e7eb;font-size:12px;color:#9ca3af;">This is an automated message from {name}. Please do not reply to this email.</td></tr>
</table>
</td></tr></table>
</body></html>"""


def _message(subject, c, rows=(), at=None):
    """{subject, text, html} of one email in the LAS layout."""
    at = at or datetime.now(IST)
    rows = [(k, v) for k, v in rows if str(v if v is not None else "").strip()]
    text = "\n".join([
        c["title"], "", f"Dear {c['greeting']},", "", c["body"], "",
        *([f"Verification code: {c['code']}", ""] if c.get("code") else []),
        *[f"{k}: {v}" for k, v in rows], *([""] if rows else []),
        c["note"], *(["", f"{c['action'][0]}: {c['action'][1]}"] if c.get("action") else []),
        "", "Regards,", f"{brand()} · Fourth Signal",
    ])
    return {"subject": _one_line(subject)[:200], "text": text, "html": _html(c, rows, at)}


# ---- The customer's emails -------------------------------------------------------------------------------------------

def verification_code(code, minutes=10, at=None):
    """The email-verification code (onboarding, sign-up, signing an agreement)."""
    c = {
        "title": "Verify your email address",
        "greeting": "Customer",
        "body": f"Use the verification code below to confirm your email address with {brand()}.",
        "code": str(code),
        "note": f"This code expires in {minutes} minutes and can be used once. If you did not ask for it, you can ignore this "
                "email: nothing changes until the code is entered.",
    }
    return _message(f"{code} is your {brand()} verification code", c, at=at)


def account_created(email, password, login_url, support_email, at=None):
    """Customer creation: the account is made and its login details sent (the shared service's vendor_account_onboarding)."""
    c = {
        "title": "Your customer account has been created",
        "greeting": "Customer",
        "body": f"Thank you for choosing us. Your {brand()} account has been created. Sign in with the details below to "
                "complete your customer onboarding request.",
        "note": "For your security, keep these details private and change the temporary password after you sign in. "
                + (f"Questions? Write to us at {support_email}." if support_email else ""),
        "action": ("Sign in", login_url) if login_url else None,
    }
    rows = [("Login email", email), ("Temporary password", password), ("Sign-in address", login_url)]
    return _message(f"Your {brand()} account has been created", c, rows, at)


def request_received(customer_name, request_id, review_days, support_email, kind="registration", at=None):
    """The customer's acknowledgement: a registration, its resubmission, or a profile update request."""
    what = {
        "registration": ("Your customer onboarding request has been received",
                         "Your customer onboarding request has been submitted and is now being reviewed by our team."),
        "resubmission": ("Your updated customer onboarding request has been received",
                         "Your corrected customer onboarding request has been submitted and is back with our team for review."),
        "update": ("Your update request has been received",
                   "Your request to update your customer details has been submitted and is now being reviewed by our team."),
    }[kind]
    c = {
        "title": what[0],
        "greeting": customer_name or "Customer",
        "body": f"Thank you. {what[1]} We will write to you again as soon as it has been decided.",
        "note": "No action is needed from you at this stage."
                + (f" Questions? Write to us at {support_email}." if support_email else ""),
    }
    rows = [("Request No.", request_id), ("Customer name", customer_name),
            ("Expected review", f"Within {review_days} working days" if review_days else ""), ("Status", "Pending review")]
    return _message(f"{what[0]}: {customer_name or request_id}", c, rows, at)


def invoice_received(customer_name, invoice_number, amount_text, review_days, support_email, at=None):
    c = {
        "title": "Your invoice has been received",
        "greeting": customer_name or "Customer",
        "body": "We have received the invoice below. Our team will review it and update you.",
        "note": "No action is needed from you at this stage." + (f" Questions? Write to us at {support_email}." if support_email else ""),
    }
    rows = [("Invoice No.", invoice_number), ("Amount", amount_text),
            ("Expected review", f"Within {review_days} working days" if review_days else ""), ("Status", "Received")]
    return _message(f"Invoice received: {invoice_number}", c, rows, at)


def agreement_signed(customer_name, agreement_no, signed_at, portal_url, at=None):
    c = {
        "title": "Your agreement has been signed",
        "greeting": customer_name or "Customer",
        "body": "Thank you. Your agreement below has been signed and recorded.",
        "note": f"You can view and download the signed agreement in {brand()} at any time.",
        "action": ("Open " + brand(), portal_url) if portal_url else None,
    }
    rows = [("Agreement No.", agreement_no), ("Signed on", signed_at), ("Status", "Signed")]
    return _message(f"Agreement {agreement_no} signed", c, rows, at)


# ---- Sending ---------------------------------------------------------------------------------------------------------

def send(to, message):
    """Sends `message` ({subject, text, html}) to `to` (an address or a list). True once the mail server accepted it;
    False (logged without the content) otherwise. Never raises."""
    recipients = [r for r in ([to] if isinstance(to, str) else list(to or [])) if _one_line(r)]
    if not recipients or not configured():
        return False
    user = os.getenv("SMTP_USER", "").strip()
    msg = EmailMessage()
    msg["Subject"] = message["subject"]
    msg["From"] = formataddr((brand(), user))
    msg["To"] = ", ".join(_one_line(r) for r in recipients)
    msg.set_content(message["text"])
    msg.add_alternative(message["html"], subtype="html")
    try:
        msg.get_payload()[1].add_related(LOGO.read_bytes(), maintype="image", subtype="png", cid=f"<{LOGO_CID}>",
                                         filename="fs-logo.png")
    except OSError:
        log.warning("LAS_MAIL logo missing at %s: sent without it", LOGO)

    host = os.getenv("SMTP_HOST", "").strip()
    secure = (os.getenv("SMTP_SECURE", "true").strip().lower() != "false")
    port = int(os.getenv("SMTP_PORT") or (465 if secure else 587))
    context = ssl.create_default_context()
    try:
        server = (smtplib.SMTP_SSL(host, port, timeout=TIMEOUT_SECONDS, context=context) if secure
                  else smtplib.SMTP(host, port, timeout=TIMEOUT_SECONDS))
        with server:
            if not secure:
                server.starttls(context=context)
            server.login(user, os.getenv("SMTP_PASS", ""))
            refused = server.send_message(msg)
    except (smtplib.SMTPException, OSError) as err:
        log.warning("LAS_MAIL_SMTP_FAILED: %s", type(err).__name__)
        return False
    if refused:
        log.warning("LAS_MAIL_SMTP_PARTLY_REFUSED refused=%d", len(refused))
    return True
