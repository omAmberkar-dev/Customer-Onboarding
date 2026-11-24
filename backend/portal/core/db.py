"""The portal's database connection.

Every request opens its own connection (get_connection) and closes it when done. Azure Database for MySQL requires
TLS, so the connection asks for TLS 1.2/1.3 explicitly, with a connect timeout.

Transient connection failures are retried a few times with a short backoff before giving up (2026-11-17). The one
seen on the Collateral Master screen was
    2055: Lost connection to MySQL server at 'fsnxtdev-dbserver.mysql.database.azure.com:3306' [SSL: WRONG_VERSION_NUMBER]
which is what the client reports when the server (or the network in between) answers the TLS handshake with a plain
packet instead of TLS: typically a "too many connections" refusal from the shared server, or a connection dropped
while the server is busy or restarting. The drawdown form opens several lookups at once, each its own request and
connection, so a burst like that is where it shows. A retry a moment later normally gets through.

Callers keep catching mysql.connector.Error as before. A connection that still cannot be made raises
DatabaseUnavailable (a mysql.connector.Error), and error_response() turns any database error into the JSON a route
returns: a plain 503 "please try again" for a connection problem (logged with the detail, never shown to the
customer), the old 500 otherwise.

Settings (all optional): DB_CONNECT_TIMEOUT (seconds, default 10), DB_CONNECT_ATTEMPTS (default 3), DB_SSL_CA (a CA
bundle path: the server certificate is then verified; DB_SSL_VERIFY_IDENTITY=false skips the host name check).
"""
import logging
import os
import time
from pathlib import Path

import mysql.connector
from dotenv import load_dotenv
from flask import jsonify
from mysql.connector import Error as MySQLError

load_dotenv(Path(__file__).resolve().parents[2] / ".env", override=False)  # backend/.env, whatever the working directory

log = logging.getLogger(__name__)

# Connection failures worth another try: can't connect, server gone or lost mid-handshake (2055 is the TLS one), and
# the server's own "too many connections" refusals.
TRANSIENT_ERRNOS = frozenset({2003, 2006, 2013, 2055, 1040, 1203})
DB_UNAVAILABLE_MESSAGE = "We couldn't reach our database just now. Please try again in a moment."
_BACKOFF_SECONDS = (0.3, 0.9, 2.0)


class DatabaseUnavailable(MySQLError):
    """The database could not be reached after the retries."""


def _int_env(name, default, low, high):
    try:
        return min(high, max(low, int(os.environ.get(name, default))))
    except ValueError:
        return default


def _config():
    config = {
        "host": os.environ["DB_HOST"],
        "user": os.environ["DB_USER"],
        "password": os.environ["DB_PASSWORD"],
        "database": os.environ["DB_NAME"],
        "port": int(os.environ.get("DB_PORT", 3306)),
        "connection_timeout": _int_env("DB_CONNECT_TIMEOUT", 10, 1, 60),
        # Azure requires TLS: ask for it outright, modern versions only.
        "ssl_disabled": False,
        "tls_versions": ["TLSv1.2", "TLSv1.3"],
    }
    ca = os.environ.get("DB_SSL_CA", "").strip()
    if ca:
        config.update(
            ssl_ca=ca,
            ssl_verify_cert=True,
            ssl_verify_identity=os.environ.get("DB_SSL_VERIFY_IDENTITY", "true").strip().lower() != "false",
        )
    return config


def is_transient(err):
    """True for a connection-level failure (worth a retry, and a 503 to the user), False for a query's own error."""
    if isinstance(err, DatabaseUnavailable):
        return True
    if getattr(err, "errno", None) in TRANSIENT_ERRNOS:
        return True
    text = str(err)
    return "SSL" in text and ("Lost connection" in text or "WRONG_VERSION_NUMBER" in text)


def get_connection():
    # DB_ENGINE=sqlite runs the portal on a local file (sqlite_db.py) instead of the shared MySQL database.
    if os.environ.get("DB_ENGINE", "mysql").lower() == "sqlite":
        from portal.core import sqlite_db

        return sqlite_db.connect()
    config = _config()
    attempts = _int_env("DB_CONNECT_ATTEMPTS", 3, 1, 5)
    for attempt in range(1, attempts + 1):
        try:
            return mysql.connector.connect(**config)
        except MySQLError as err:
            if not is_transient(err):
                raise
            if attempt == attempts:
                log.error("DB_CONNECT_FAILED host=%s attempts=%s: %s", config["host"], attempts, err)
                raise DatabaseUnavailable(msg=f"{DB_UNAVAILABLE_MESSAGE} ({err})", errno=getattr(err, "errno", None)) from err
            delay = _BACKOFF_SECONDS[min(attempt - 1, len(_BACKOFF_SECONDS) - 1)]
            log.warning("DB_CONNECT_RETRY host=%s attempt=%s/%s in %.1fs: %s", config["host"], attempt, attempts, delay, err)
            time.sleep(delay)
    raise AssertionError("unreachable")


def error_response(err):
    """A route's answer to a database error: 503 and a plain message when the database can't be reached (the detail
    goes to the log), the error's text and 500 otherwise (as the routes always answered)."""
    if is_transient(err):
        log.error("DB_UNAVAILABLE %s", err)
        return jsonify({"error": DB_UNAVAILABLE_MESSAGE, "code": "db_unavailable"}), 503
    return jsonify({"error": str(err)}), 500
