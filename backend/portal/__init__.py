"""Customer Self Service Portal backend (Flask): the application factory.

    portal/
      config.py        settings from the environment, checked at start-up
      errors.py        one JSON error shape for everything the routes do not answer themselves
      core/            sessions and access rules, HTML sanitising
      integrations/    outbound services: SAP (sap_client), shared services (email, verification), SMTP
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
    from portal.api.customer import change_requests, support_requests
    from portal.integrations import shared_services
    from portal.services import vendors

    support_requests.configure(
        send_email=lambda *args, **kwargs: shared_services._send_email(*args, **kwargs),
        group_emails=lambda *args, **kwargs: change_requests._group_emails(*args, **kwargs),
        support_email=vendors.SUPPORT_EMAIL,
    )


def _blueprints():
    from portal.api.customer import account, agreements, change_requests, customer_documents, customer_finance, customer_home, customer_journey, customer_loan_closure, customer_readiness, customer_refund_requests, customer_refunds, document_changes, documents, drawdowns, las_forms, loan_applications, notification_center, notifications_feed, profile, support_requests
    from portal.api.onboarding import login_captcha, onboarding, phone_verification
    return [
        # The customer's onboarding and account.
        onboarding.bp, change_requests.bp, documents.bp, document_changes.bp, profile.bp, account.bp, login_captcha.bp, phone_verification.bp, agreements.bp,
        # The active customer's workspace, read from SAP.
        customer_home.bp, support_requests.bp, customer_journey.bp, customer_documents.bp, customer_finance.bp, customer_refunds.bp,
        customer_refund_requests.bp, customer_loan_closure.bp, customer_readiness.bp, notification_center.bp, notifications_feed.bp,
        loan_applications.bp, drawdowns.bp, las_forms.bp,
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
    CORS(app, origins=settings.cors_origins, supports_credentials=True)  # the remember-me cookie crosses from the app to the API

    _wire(settings)
    for blueprint in _blueprints():
        app.register_blueprint(blueprint)
    errors.register(app)

    # The road to SAP (SAP_CONNECTION_MODE: direct | relay | bridge): an unknown value stops start-up. Bridge mode also opens /bridge/connect,
    # the WebSocket the SAP Bridge desktop app joins (needs one process: gunicorn.conf.py).
    from portal.integrations import sap_bridge, sap_transport
    if sap_transport.assert_connection_mode() == "bridge":
        sap_bridge.install(app)

    @app.before_request
    def storage_switch():
        """SAP_STORAGE=on is the one switch that lets the API touch SAP. Off, everything but /health answers 503 (local testing only)."""
        from portal.integrations import sap_client
        if request.path in ("/health", "/bridge/status") or request.method == "OPTIONS" or sap_client.storage_enabled():
            return None
        return jsonify({"error": "The portal's SAP storage is switched off (SAP_STORAGE).", "code": "storage_off"}), 503

    @app.get("/health")
    def health():
        """App Service's health check. It never calls SAP (a wrong password there must not be tried by a probe)."""
        return jsonify({"status": "ok", "env": settings.env}), 200

    return app
