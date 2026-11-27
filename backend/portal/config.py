"""The backend's settings, read once from the environment (backend/.env locally; App Service application
settings when deployed). Module-specific settings (SMTP, shared services, Azure Storage...) are still read by the module
that uses them; this file holds what the application as a whole needs, and checks the essentials at start-up.

    APP_ENV                 production | development (default development)
    CORS_ORIGINS            comma-separated origins allowed to call the API (e.g. https://portal.example.com);
                            unset in development = any http://localhost / 127.0.0.1 port
    PORTAL_PUBLIC_URL       the portal's public address (links in emails)
    TRUST_PROXY             1 = behind a reverse proxy (App Service): client IP and scheme from X-Forwarded-*;
                            default 1 in production
    MAX_UPLOAD_MB           largest request body accepted (default 50)
    LOG_LEVEL               INFO by default
    SAP_STORAGE             on = the portal reads and writes SAP; off (default) = the API answers 503 (see portal/__init__.py)
    SAP_BASE_URL, SAP_CLIENT, SAP_USERNAME, SAP_PASSWORD   the single SAP technical user (portal/integrations/sap_client.py)
"""
import logging
import os
from pathlib import Path

from dotenv import load_dotenv

BACKEND_ROOT = Path(__file__).resolve().parents[1]
# The .env next to the backend, whatever the working directory; real environment variables win over it.
load_dotenv(BACKEND_ROOT / ".env", override=False)

log = logging.getLogger(__name__)

DEV_ORIGINS = [r"http://(localhost|127\.0\.0\.1):\d+"]
# Without these the portal cannot run in production at all.
REQUIRED_IN_PRODUCTION = ("AUTH_SECRET_KEY", "SAP_BASE_URL", "SAP_CLIENT", "SAP_USERNAME", "SAP_PASSWORD", "PORTAL_PUBLIC_URL", "CORS_ORIGINS")


def _flag(name, default):
    value = os.getenv(name)
    return default if value is None or value.strip() == "" else value.strip().lower() in ("1", "true", "yes", "on")


class Settings:
    def __init__(self):
        self.env = (os.getenv("APP_ENV") or "development").strip().lower()
        self.production = self.env == "production"
        origins = [o.strip().rstrip("/") for o in (os.getenv("CORS_ORIGINS") or "").split(",") if o.strip()]
        self.cors_origins = origins or ([] if self.production else DEV_ORIGINS)
        self.public_url = (os.getenv("PORTAL_PUBLIC_URL") or "").rstrip("/")
        self.trust_proxy = _flag("TRUST_PROXY", self.production)
        try:
            self.max_upload_bytes = max(1, int(os.getenv("MAX_UPLOAD_MB") or 50)) * 1024 * 1024
        except ValueError:
            self.max_upload_bytes = 50 * 1024 * 1024
        self.log_level = (os.getenv("LOG_LEVEL") or "INFO").upper()

    def missing(self):
        """The required production settings that are not set (SAP_USER is accepted in place of SAP_USERNAME)."""
        missing = [name for name in REQUIRED_IN_PRODUCTION if not (os.getenv(name) or "").strip()]
        if "SAP_USERNAME" in missing and (os.getenv("SAP_USER") or "").strip():
            missing.remove("SAP_USERNAME")
        return missing


def load():
    settings = Settings()
    missing = settings.missing()
    if missing and settings.production:
        raise RuntimeError(f"The portal backend cannot start in production without: {', '.join(missing)}")
    if missing:
        log.info("Settings not set (fine for development): %s", ", ".join(missing))
    return settings
