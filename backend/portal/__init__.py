"""Customer Self Service Portal backend (Flask): the application factory.

    portal/
      config.py        settings from the environment, checked at start-up
      errors.py        one JSON error shape for everything the routes do not answer themselves
      core/            database connection, sessions and access rules, HTML sanitising
      integrations/    outbound services: LAS (las_client), shared services (email, verification), SMTP
      services/        domain logic shared by several routes (the customer record, agreements, history ...)
      api/             the HTTP routes, one blueprint per area

Run:  development  python app.py                     (from backend; Flask's reloader)
      production   gunicorn --config gunicorn.conf.py wsgi:app
"""
import logging

from flask import Flask, jsonify, request
from flask_cors import CORS
from werkzeug.middleware.proxy_fix import ProxyFix

from portal import config, errors


def _wire(settings):
    """Hand the modules that predate the package the helpers they call back into (set once per process)."""
    from portal.api.customer import agreements, change_requests, customer_home, documents, invoices, profile, support_requests
    from portal.api.las import change_requests_review, document_sync, las_integration
    from portal.api.onboarding import onboarding
    from portal.integrations import shared_services
    from portal.services import demat, vendors

    agreements.configure(
        send_email=lambda *args, **kwargs: shared_services._send_email(*args, **kwargs),
        group_emails=lambda *args, **kwargs: change_requests._group_emails(*args, **kwargs),
        email_verification_request=lambda *args, **kwargs: shared_services._email_verification_request(*args, **kwargs),
        verified_email_error=lambda *args, **kwargs: shared_services._verified_email_error(*args, **kwargs),
        docs_container=lambda: documents._docs_container(),
        field_master=lambda *args, **kwargs: change_requests._field_master(*args, **kwargs),
        change_request_email=lambda *args, **kwargs: change_requests._send_change_request_email(*args, **kwargs),
        frontend_url=vendors.FRONTEND_BASE_URL,
        maker_email=vendors.MAKER_EMAIL,
        support_email=vendors.SUPPORT_EMAIL,
    )
    las_integration.configure(
        profile_fields=lambda: [*vendors.VENDOR_RESPONSE_FIELDS, *onboarding._demat_fields(), *onboarding._birth_date_fields()],
        extra_details=lambda *args, **kwargs: onboarding.demat_fallback(*args, **kwargs),
        documents=lambda vendor_id: documents.documents_for_las(vendor_id),
        release_documents=lambda vendor_id: documents.release_documents(vendor_id),
        # The maker's edit (las_integration.edit): the same fields and cleaning the customer's own form uses.
        # The demat fields are always editable: without the vendor table's demat columns, the edit keeps them through
        # save_demat_fallback (audit_log), as the customer's own save does. Gating them on the columns refused LAS's maker.
        editable_fields=lambda: [*onboarding.ONBOARDING_FIELDS, *demat.FIELDS, *onboarding._birth_date_fields()],
        normalise_values=lambda data: (onboarding._onboarding_values(data), {} if onboarding._demat_fields() else onboarding._demat_payload(data)),
        demat_columns=lambda: bool(onboarding._demat_fields()),
        save_demat_fallback=lambda cursor, vendor_id, values: onboarding._save_demat_fallback(vendor_id, values, cursor=cursor),
    )
    customer_home.configure(invoice_ids=lambda cursor, vendor_id: invoices._vendor_invoice_ids(cursor, vendor_id))
    support_requests.configure(
        send_email=lambda *args, **kwargs: shared_services._send_email(*args, **kwargs),
        group_emails=lambda *args, **kwargs: change_requests._group_emails(*args, **kwargs),
        support_email=vendors.SUPPORT_EMAIL,
    )
    document_sync.configure(
        docs_container=lambda: documents._docs_container(),
        document_types=documents.DOCUMENT_TYPES,
        signatures=documents.DOCUMENT_SIGNATURES,
        content_types=documents.DOCUMENT_CONTENT_TYPES,
        max_bytes=documents.DOCUMENT_MAX_BYTES,
        now_text=lambda: shared_services._now_ist_text(),
    )
    change_requests_review.configure(
        profile_fields=lambda: list(profile.PROFILE_FIELDS),
        validate=lambda values, existing: vendors._validate_vendor_values(values, existing),
    )


def _blueprints():
    from portal.api.customer import account, agreements, change_requests, customer_documents, customer_finance, customer_home, customer_journey, customer_loan_closure, customer_readiness, customer_refund_requests, customer_refunds, documents, drawdowns, invoice_versions, invoices, las_forms, loan_applications, notification_center, notifications_feed, profile, support_requests
    from portal.api.las import change_requests_review, document_sync, las_events, las_integration
    from portal.api.onboarding import login_captcha, onboarding, phone_verification
    return [
        # The customer's onboarding and account (formerly app.py's own routes).
        onboarding.bp, change_requests.bp, documents.bp, profile.bp, account.bp, invoices.bp, login_captcha.bp,
        phone_verification.bp, agreements.bp,
        # LAS's maker / checker side of onboarding, and the portal <-> LAS synchronisation.
        las_integration.bp, las_events.bp, document_sync.bp, document_sync.las_bp, change_requests_review.bp, change_requests_review.las_bp,
        notification_center.bp, notification_center.las_bp,
        # The active customer's workspace, read from LAS.
        customer_home.bp, support_requests.bp, customer_journey.bp, customer_documents.bp, customer_finance.bp, customer_refunds.bp, customer_refund_requests.bp, customer_loan_closure.bp, customer_readiness.bp,
        notifications_feed.bp, invoice_versions.bp, loan_applications.bp, drawdowns.bp, las_forms.bp,
    ]


def create_app():
    settings = config.load()
    logging.basicConfig(level=settings.log_level, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    logging.getLogger("mysql.connector").setLevel(logging.WARNING)  # its INFO lines are per connection noise

    app = Flask(__name__)
    app.config["MAX_CONTENT_LENGTH"] = settings.max_upload_bytes
    app.config["JSON_SORT_KEYS"] = False
    app.extensions["portal_settings"] = settings
    if settings.trust_proxy:
        # App Service terminates TLS and forwards: the client's address and scheme come from its X-Forwarded-* headers
        # (the login lockout and the agreement signature record the client IP).
        app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)
    CORS(app, origins=settings.cors_origins)

    _wire(settings)
    for blueprint in _blueprints():
        app.register_blueprint(blueprint)
    errors.register(app)

    @app.get("/health")
    def health():
        """App Service's health check. ?db=1 also opens a database connection."""
        if request.args.get("db") == "1":
            from portal.core.db import get_connection
            conn = get_connection()
            conn.close()
        return jsonify({"status": "ok", "env": settings.env}), 200

    return app
