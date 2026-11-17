"""gunicorn settings for Azure App Service (Linux, Python). App Service sends traffic to PORT (8000 by default)."""
import os

bind = f"0.0.0.0:{os.getenv('PORT', '8000')}"
# One process, several threads: the login lockout, the captcha's single use and the support rate limit are kept in
# memory per process, so more processes would weaken them (raise GUNICORN_WORKERS only once they move to the database).
worker_class = "gthread"
workers = int(os.getenv("GUNICORN_WORKERS", "1"))
threads = int(os.getenv("GUNICORN_THREADS", "8"))
# LAS and the shared services may take up to 30 s; the OCR upload a little longer.
timeout = int(os.getenv("GUNICORN_TIMEOUT", "120"))
graceful_timeout = 30
keepalive = 5
accesslog = "-"
errorlog = "-"
loglevel = os.getenv("LOG_LEVEL", "info").lower()
forwarded_allow_ips = "*"
