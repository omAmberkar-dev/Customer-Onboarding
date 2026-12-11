"""The portal's client for SAP OData V4 (docs/no-db/SAP-SCHEMA-PLAN.md §12, §17.3 #8, §17.4).

Customer Central's own data comes from SAP, always Frontend -> this backend -> SAP, over the road SAP_CONNECTION_MODE names (direct, relay
or bridge: sap_transport.py). The browser never calls SAP. Nothing here stores data: the only thing kept between calls is the
connection itself (cookies and the CSRF token SAP ties to them), per thread, because SAP refuses a write without them.

Settings (server-side environment only; never logged, never sent to the browser):
    SAP_STORAGE     on / off. Off (default) keeps the portal on its old stores while the SAP side is being built.
    SAP_CONNECTION_MODE direct (default) | relay | bridge, see sap_transport.py; SAP_RELAY_URL (relay), SAP_BRIDGE_USER (bridge, optional)
    SAP_BASE_URL    the real SAP address, e.g. https://host:port
    SAP_CLIENT      e.g. 100, sent as sap-client
    SAP_USER, SAP_PASSWORD
    SAP_TIMEOUT_SECONDS (default 30)
    SAP_VERIFY_SSL (default true), SAP_CA_BUNDLE (path of a CA file for a private CA)
    SAP_SERVICE_URL_<SERVICE>   optional full root of one service, when it is not at the pattern below
Service root pattern: {SAP_BASE_URL}/sap/opu/odata4/sap/<binding>/srvd_a2x/sap/<service>/0001/ (the exact URLs come with Stage 2).

Rules this client keeps:
  * A 401 is NEVER retried. The single technical user locks out after a few bad passwords and takes LAS Central down with
    it. The caller gets SapAuthError and the request fails.
  * A write sends the CSRF token and the cookies of the session that fetched it. If SAP answers 403 "CSRF token required"
    the token is fetched again once and the write is sent once more; nothing else is retried.
  * Optimistic locking: updates send If-Match with the ETag the caller read; SAP's 412 becomes SapError code STALE_VERSION
    (HTTP 409). A caller that has no ETag must say so (etag="*") rather than skip the check by accident.
  * Every failure is a SapError with `code` (SAP's own code, or one of the CODES below), `status` (the HTTP status the
    portal should answer with) and a plain `message`; the SAP detail is for the log, not the customer.
"""
import logging
import os
import re
import threading
import time
from urllib.parse import quote

import requests

from portal.integrations import sap_transport

log = logging.getLogger(__name__)

DEFAULT_TIMEOUT = 30
ODATA_PATH = "/sap/opu/odata4/sap/{binding}/srvd_a2x/sap/{service}/0001/"

# Codes the plan names (§5.3d, §17.4); SAP's own code is passed through when it is one of these.
CODES = {
    "DUPLICATE_KEY": 409, "EMAIL_TAKEN": 409, "CR_OPEN": 409, "STALE_VERSION": 409, "UNANSWERED_ITEMS": 409,
    "ROUND_OPEN": 409, "ROUND_CLOSED": 409,
    "OTP_INVALID": 422, "OTP_LOCKED": 429, "OTP_EXPIRED": 410, "OTP_RATE_LIMITED": 429, "OTP_SUPERSEDED": 409, "OTP_ALREADY_USED": 409,
    "OTP_NOT_VERIFIED": 409,
    # RegisterCode's refusals (message text starts with them, SAP 2026-11-27)
    "RESEND_TOO_SOON": 429, "HOURLY_LIMIT": 429, "INVALID_INPUT": 422, "BUSY_TRY_AGAIN": 503,
    "FILE_TOO_LARGE": 413, "UNSUPPORTED_TYPE": 415,
    "FIELD_NOT_FLAGGABLE": 422, "FIELD_NOT_FLAGGED": 422, "DUPLICATE_FIELD": 422, "TARGET_NOT_ALLOWED": 422,
    "ROLE_MISMATCH": 403, "INVALID_TRANSITION": 409,
}
UNAVAILABLE_MESSAGE = "We couldn't reach our system just now. Please try again in a moment."


class SapError(Exception):
    """SAP refused or could not answer. `status` is what the portal should return, `code` is machine readable."""

    def __init__(self, code, message, status=502, detail=None):
        super().__init__(message)
        self.code, self.message, self.status, self.detail = code, message, status, detail

    def as_response(self):
        """The JSON body and HTTP status for a route to return (errors.py shape)."""
        return {"error": self.message, "code": self.code}, self.status


class SapAuthError(SapError):
    """SAP refused the technical user (401). Never retried; check SAP_USER / SAP_PASSWORD before anything else calls."""

    def __init__(self, detail=None):
        super().__init__("SAP_AUTH", UNAVAILABLE_MESSAGE, 503, detail)


# The lock-out latch (decision of LASCC-Re-Architecture, 2026-11-26): after the first 401 no further call is made in this
# process until it restarts, because every extra bad login brings the single technical user closer to a lock-out that
# also takes LAS Central down. It is one boolean and holds no data. It is per process: with several gunicorn workers each
# latches on its own, so at most one failed login per worker. Keep GUNICORN_WORKERS low (gunicorn.conf.py says 1).
_auth_failed = False


def _latch(detail):
    global _auth_failed
    if not _auth_failed:
        _auth_failed = True
        log.error("SAP_AUTH_LATCHED SAP refused the technical user (%s). No further SAP calls until this process restarts: fix "
                  "SAP_USER / SAP_PASSWORD, then restart.", detail)
    return SapAuthError(detail)


def storage_enabled():
    """SAP_STORAGE=on: the portal's data lives in SAP. Off (default) leaves the old stores in use."""
    return (os.getenv("SAP_STORAGE") or "off").strip().lower() in ("1", "true", "yes", "on")


def odata_string(value):
    """A value as an OData V4 string literal for $filter (quotes doubled), e.g. Email eq 'a@b.com'."""
    return "'" + str(value).replace("'", "''") + "'"


def key_predicate(**keys):
    """The key part of an entity URL: ('RequestID': 'CR1') -> (RequestID='CR1'); numbers and booleans stay bare."""
    parts = []
    for name, value in keys.items():
        if isinstance(value, bool):
            literal = "true" if value else "false"
        elif isinstance(value, (int, float)):
            literal = str(value)
        else:
            literal = odata_string(value)
        parts.append(f"{name}={literal}")
    return "(" + ",".join(parts) + ")"


def _settings():
    base = (os.getenv("SAP_BASE_URL") or "").strip().rstrip("/")
    # SAP_USERNAME is the name LAS's .env uses; SAP_USER is accepted too.
    user, password = os.getenv("SAP_USER") or os.getenv("SAP_USERNAME") or "", os.getenv("SAP_PASSWORD") or ""
    if not base or not user or not password:
        raise SapError("SAP_NOT_CONFIGURED", UNAVAILABLE_MESSAGE, 503,
                       "SAP_BASE_URL, SAP_USER (or SAP_USERNAME) and SAP_PASSWORD must be set in the server's environment.")
    try:
        timeout = float(os.getenv("SAP_TIMEOUT_SECONDS") or DEFAULT_TIMEOUT)
    except ValueError:
        timeout = DEFAULT_TIMEOUT
    return base, (os.getenv("SAP_CLIENT") or "").strip(), (user, password), timeout


def _verify():
    """TLS verification for SAP calls: on by default. SAP_CA_BUNDLE names a CA file for a private CA; SAP_VERIFY_SSL=false turns the
    check off (development only: the technical user's password then travels to whoever answers, so it needs the user's say-so)."""
    if (os.getenv("SAP_VERIFY_SSL") or "true").strip().lower() in ("0", "false", "no", "off"):
        return False
    return (os.getenv("SAP_CA_BUNDLE") or "").strip() or True


def service_root(service, binding=None):
    """The root URL (ending in "/") of one OData service. `binding` defaults to the service's own name."""
    override = (os.getenv(f"SAP_SERVICE_URL_{service.upper()}") or "").strip()
    if override:
        return override if override.endswith("/") else override + "/"
    base = _settings()[0]
    return base + ODATA_PATH.format(binding=binding or service, service=service)


_local = threading.local()


def _connection(root):
    """This thread's requests.Session and the CSRF tokens it fetched, per service root. Connection state, not data."""
    state = getattr(_local, "state", None)
    if state is None:
        state = _local.state = {"session": requests.Session(), "tokens": {}}
    return state


def reset():
    """Forget this thread's session and tokens and lift the lock-out latch (tests only: a real process restarts instead)."""
    global _auth_failed
    _auth_failed = False
    state = getattr(_local, "state", None)
    if state is not None:
        state["session"].close()
    _local.state = None


def _params(params, client):
    merged = dict(params or {})
    if client:
        merged.setdefault("sap-client", client)
    return merged


def _error_from(response):
    """Turn a non-2xx answer into a SapError. SAP's V4 error body is {"error": {"code", "message", "details"}}."""
    status = response.status_code
    if status == 401:
        return _latch(f"HTTP 401 from {response.url}")
    try:
        body = response.json().get("error") or {}
    except (ValueError, AttributeError):
        body = {}
    sap_code = str(body.get("code") or "").strip()
    sap_message = body.get("message")
    if isinstance(sap_message, dict):
        sap_message = sap_message.get("value")
    detail = f"HTTP {status} {sap_code} {sap_message or response.text[:300]}".strip()
    # SAP's behaviour messages are short (50 chars) and carry the code as a word: "UNANSWERED_ITEMS 2", "INVALID_TRANSITION 00>05",
    # "RESEND_TOO_SOON". OData may wrap the text, so the first known code anywhere in the message counts, not only the first word.
    if sap_code not in CODES:
        words = re.findall(r"[A-Z][A-Z_]{3,}", str(sap_message or "").upper())
        sap_code = next((word for word in words if word in CODES), sap_code)
    if status == 412:
        return SapError("STALE_VERSION", "This record changed while you were working. Please reload and try again.", 409, detail)
    if sap_code in CODES:
        return SapError(sap_code, str(sap_message or sap_code), CODES[sap_code], detail)
    if status == 404:
        return SapError("NOT_FOUND", "Not found.", 404, detail)
    if status in (400, 422):
        return SapError(sap_code or "BAD_REQUEST", str(sap_message or "The request was not accepted."), 422, detail)
    if status == 403:
        return SapError("FORBIDDEN", str(sap_message or "Not allowed."), 403, detail)
    if status == 409:
        return SapError(sap_code or "CONFLICT", str(sap_message or "Conflict."), 409, detail)
    return SapError(sap_code or "SAP_ERROR", UNAVAILABLE_MESSAGE, 503 if status >= 500 else 502, detail)


def _csrf_missing(response):
    return response.status_code == 403 and "csrf" in (response.headers.get("x-csrf-token", "") + response.text).lower()


def _fetch_token(root, session, auth, client, timeout):
    try:
        response = sap_transport.send(session, "GET", root, params=_params({}, client), auth=auth, json=None, timeout=timeout, verify=_verify(),
                                      headers={"x-csrf-token": "Fetch", "Accept": "application/json"})
    except (requests.RequestException, sap_transport.TransportError) as err:
        raise SapError("SAP_UNREACHABLE", UNAVAILABLE_MESSAGE, 503, f"{type(err).__name__}: {err}") from err
    if response.status_code == 401:
        raise _latch(f"HTTP 401 fetching a CSRF token from {root}")
    token = response.headers.get("x-csrf-token")
    if not token or token.lower() == "required":
        raise SapError("SAP_NO_CSRF", UNAVAILABLE_MESSAGE, 502, f"HTTP {response.status_code}: no CSRF token from {root}")
    return token


def request(service, method, path="", *, params=None, json=None, etag=None, binding=None, extra_headers=None):
    """One call to SAP. Returns (body, etag): the decoded JSON ({} for 204) and the ETag of the entity, if any.
    `path` is relative to the service root ("LasWebTP(RequestID='CR1')"). `etag` is required for PATCH / PUT / DELETE;
    pass "*" only when the caller knowingly overrides."""
    if _auth_failed:
        raise SapAuthError("blocked: an earlier call was refused with 401 (see SAP_AUTH_LATCHED in the log)")
    method = method.upper()
    write =method in ("POST", "PATCH", "PUT", "DELETE")
    if method in ("PATCH", "PUT", "DELETE") and not etag:
        raise ValueError("An update or delete needs the ETag it read (If-Match); pass etag='*' to override on purpose.")
    root = service_root(service, binding)
    _, client, auth, timeout = _settings()
    state = _connection(root)
    session = state["session"]
    url = root + path.lstrip("/")
    headers = {"Accept": "application/json", **(extra_headers or {})}
    if etag:
        headers["If-Match"] = etag
    if write and json is not None:
        headers["Content-Type"] = "application/json"

    for attempt in (1, 2):
        if write:
            if root not in state["tokens"]:
                state["tokens"][root] = _fetch_token(root, session, auth, client, timeout)
            headers["x-csrf-token"] = state["tokens"][root]
        started = time.monotonic()
        try:
            response = sap_transport.send(session, method, url, params=_params(params, client), json=json, auth=auth, headers=headers, timeout=timeout,
                                          verify=_verify())
        except (requests.RequestException, sap_transport.TransportError) as err:
            log.warning("SAP_CALL_TIMING %s %s -> %s after %.1fs", method, path or service, type(err).__name__, time.monotonic() - started)
            raise SapError("SAP_UNREACHABLE", UNAVAILABLE_MESSAGE, 503, f"{type(err).__name__}: {err}") from err
        # Where the time of a slow request goes: one line per SAP call (no values, only the path).
        log.info("SAP_CALL_TIMING %s %s -> %s in %.1fs", method, (path or service)[:120], response.status_code, time.monotonic() - started)
        if write and attempt == 1 and _csrf_missing(response):
            state["tokens"].pop(root, None)  # the token went stale: fetch it again, once
            continue
        break

    if response.status_code >= 400:
        error = _error_from(response)
        log.warning("SAP_CALL_FAILED %s %s -> %s %s", method, service, error.code, error.detail)
        raise error
    body = {}
    if response.status_code != 204 and response.content:
        try:
            body = response.json()
        except ValueError as err:
            raise SapError("SAP_BAD_RESPONSE", UNAVAILABLE_MESSAGE, 502, f"HTTP {response.status_code} was not JSON: {err}") from err
    return body, response.headers.get("ETag") or (body.get("@odata.etag") if isinstance(body, dict) else None)


def get(service, path="", **kwargs):
    return request(service, "GET", path, **kwargs)


def post(service, path="", json=None, **kwargs):
    return request(service, "POST", path, json=json, **kwargs)


def patch(service, path, json, etag, **kwargs):
    return request(service, "PATCH", path, json=json, etag=etag, **kwargs)


def delete(service, path, etag, **kwargs):
    return request(service, "DELETE", path, etag=etag, **kwargs)


def query(service, entity_set, *, filter=None, select=None, orderby=None, top=None, skip=None, expand=None, count=False, **kwargs):
    """GET a collection: the rows (value) and the total when `count` is set. $top/$skip are always the caller's choice,
    so a screen never pulls an unbounded list."""
    params = {}
    for name, value in (("$filter", filter), ("$select", select), ("$orderby", orderby), ("$top", top), ("$skip", skip), ("$expand", expand)):
        if value not in (None, ""):
            params[name] = value
    if count:
        params["$count"] = "true"
    body, _ = request(service, "GET", entity_set, params=params, **kwargs)
    return body.get("value", []), body.get("@odata.count")


def read_v2_set(service, entity_set):
    """Every row of one entity set of an OData V2 service (d.results), for the few lists SAP only publishes that way (the loan application's
    company codes: ZFS_LAS_SANC_2026_SRV). Read only; the service answers no $top / $filter, so the whole set is read."""
    if _auth_failed:
        raise SapAuthError("blocked: an earlier call was refused with 401 (see SAP_AUTH_LATCHED in the log)")
    base, client, auth, timeout = _settings()
    url = f"{base}/sap/opu/odata/SAP/{service}/{entity_set}"
    try:
        response = sap_transport.send(_connection(base)["session"], "GET", url, params=_params({"$format": "json"}, client), auth=auth,
                                      headers={"Accept": "application/json"}, json=None, timeout=timeout, verify=_verify())
    except (requests.RequestException, sap_transport.TransportError) as err:
        raise SapError("SAP_UNREACHABLE", UNAVAILABLE_MESSAGE, 503, f"{type(err).__name__}: {err}") from err
    if response.status_code >= 400:
        error = _error_from(response)
        log.warning("SAP_CALL_FAILED GET %s -> %s %s", service, error.code, error.detail)
        raise error
    try:
        return ((response.json() or {}).get("d") or {}).get("results") or []
    except ValueError as err:
        raise SapError("SAP_BAD_RESPONSE", UNAVAILABLE_MESSAGE, 502, f"HTTP {response.status_code} was not JSON: {err}") from err


def entity_path(entity_set, **keys):
    return quote(entity_set, safe="") + key_predicate(**keys)
