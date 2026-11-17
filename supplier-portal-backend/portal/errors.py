"""One JSON shape for every error the API returns: {"error": "<plain words>", "code": "<machine code>"}.

Routes keep answering their own expected errors (400 / 403 / 409 ...) as before. This catches what they do not:
    an HTTP error raised by Flask (unknown URL, wrong method, body too large ...)   its status, plain words
    a database error that escaped a route                                           503 if unreachable, else 500
    LAS unreachable that escaped a route                                            503
    anything else                                                                   500, logged with a reference
A 500 never shows the exception to the user: the log has it, under the reference the user is given.
"""
import logging
import uuid

from flask import current_app, jsonify, request
from mysql.connector import Error as MySQLError
from werkzeug.exceptions import HTTPException

from portal.core.db import error_response
from portal.integrations.las_client import LasUnavailable

log = logging.getLogger(__name__)

MESSAGES = {
    400: "The request could not be understood.",
    401: "Please sign in again.",
    403: "You can't do that with this account.",
    404: "Not found.",
    405: "That method is not allowed here.",
    413: "The upload is too large.",
    429: "Too many requests. Please wait a moment and try again.",
}
INTERNAL = "Something went wrong on our side. Please try again in a moment."
LAS_UNAVAILABLE = "Loans Against Securities can't be reached right now. Please try again in a little while."


def _propagate():
    """In debug and in tests an unexpected error is raised as it is (the debugger, the test's own traceback)."""
    return current_app.debug or current_app.testing


def register(app):
    @app.errorhandler(HTTPException)
    def http_error(err):
        if err.code is None or err.code < 400:
            return err
        # A message given with abort(code, "...") is kept; Werkzeug's stock wording is replaced by a short plain one.
        custom = err.description and err.description != type(err).description
        message = err.description if custom else (MESSAGES.get(err.code) or "Request failed.")
        return jsonify({"error": message, "code": err.name.lower().replace(" ", "_")}), err.code

    @app.errorhandler(MySQLError)
    def database_error(err):
        log.error("DB_ERROR %s %s: %s", request.method, request.path, err)
        return error_response(err)

    @app.errorhandler(LasUnavailable)
    def las_unavailable(err):
        log.warning("LAS_UNAVAILABLE %s %s: %s", request.method, request.path, err)
        return jsonify({"error": LAS_UNAVAILABLE, "code": "las_unavailable"}), 503

    @app.errorhandler(Exception)
    def unexpected(err):
        if _propagate():
            raise err
        ref = uuid.uuid4().hex[:12]
        log.exception("UNHANDLED ref=%s %s %s", ref, request.method, request.path)
        return jsonify({"error": f"{INTERNAL} (Reference {ref})", "code": "internal_error", "reference": ref}), 500
