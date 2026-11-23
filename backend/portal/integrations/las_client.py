"""The portal's client for LAS Central's customer-portal API (Loans Against Securities): {LAS}/api/customer-portal/*.

Called server to server with the shared key in X-Portal-Key (PORTAL_JOURNEY_KEY, the same value in LAS's .env); the
browser never sees the key and never calls LAS.

Two LAS servers may be configured, tried in order (2026-11-17):
    LAS_API_URL            the deployed LAS (Azure App Service), always tried first
    LAS_API_URL_FALLBACK   optional: another LAS (e.g. a developer's local one, http://127.0.0.1:3017)

When the next one is tried:
    a read (GET)          the first is unreachable or times out, answers 5xx, or does not have the route (401 / 404 on
                          a route it lacks: an older deployment)
    a write (POST / PUT)  only when the first certainly did not take it: unreachable (the connection was never made),
                          or it does not have the route. Never after a timeout or a 5xx, which may have half-run: the
                          two LAS servers keep separate workflow records, so one request must never land on both.
A server that cannot be reached is skipped for UNREACHABLE_COOLDOWN seconds, and a route a server lacks is remembered
for MISSING_ROUTE_TTL seconds, so a fallback costs one extra call now and then, not one per request.

Every failure is raised as LasUnavailable with its reason, for the log; routes answer the customer in plain words.
"""
import logging
import os
import threading
import time
from urllib.parse import urlsplit

import requests

log = logging.getLogger(__name__)

TIMEOUT_SECONDS = 30
UNREACHABLE_COOLDOWN = 60
MISSING_ROUTE_TTL = 600
_READ = "get"

_lock = threading.Lock()
_down_until = {}        # base -> monotonic time until which it is skipped
_missing_routes = {}    # (base, method, path) -> monotonic time until which it is skipped


class LasUnavailable(Exception):
    """LAS is not set up, did not answer, or refused this backend; the reason is for the log, not the customer."""


def bases():
    """The LAS servers to try, in order, without duplicates or empties."""
    seen = []
    for name in ("LAS_API_URL", "LAS_API_URL_FALLBACK"):
        base = (os.getenv(name) or "").strip().rstrip("/")
        if base and base not in seen:
            seen.append(base)
    return seen


def _route_missing(response):
    """A 404, or the 401 an LAS answers for a customer-portal route it does not have (its generic sign-in guard)."""
    if response.status_code == 404:
        return True
    return response.status_code == 401 and "sign in" in (response.text or "").lower()


def _skip(base, method, path):
    now = time.monotonic()
    with _lock:
        return _down_until.get(base, 0) > now or _missing_routes.get((base, method, path), 0) > now


def _mark_down(base):
    with _lock:
        _down_until[base] = time.monotonic() + UNREACHABLE_COOLDOWN


def _mark_missing(base, method, path):
    with _lock:
        _missing_routes[(base, method, path)] = time.monotonic() + MISSING_ROUTE_TTL


def reset():
    """Forget skipped servers and routes (tests; a configuration change)."""
    with _lock:
        _down_until.clear()
        _missing_routes.clear()


def _host(base):
    return urlsplit(base).netloc or base


def call(method, path, **kwargs):
    """{method} {LAS}/api/customer-portal{path}; the first usable answer, else LasUnavailable."""
    servers = bases()
    key = os.getenv("PORTAL_JOURNEY_KEY", "")
    if not servers or not key:
        raise LasUnavailable("LAS is not set up: LAS_API_URL and PORTAL_JOURNEY_KEY must both be in the backend's .env.")
    route = path.split("?", 1)[0]
    reasons = []
    candidates = [b for b in servers if not _skip(b, method, route)] or servers
    for index, base in enumerate(candidates):
        last = index == len(candidates) - 1
        try:
            send = getattr(requests, method)
            response = send(f"{base}/api/customer-portal{path}", headers={"X-Portal-Key": key}, timeout=TIMEOUT_SECONDS, **kwargs)
        except requests.ConnectionError as err:
            # Never reached LAS (refused, DNS, TLS, or no connection within the timeout: ConnectTimeout is one too), so a
            # write is safe to try on the next one as well.
            _mark_down(base)
            reasons.append(f"{_host(base)} unreachable ({type(err).__name__})")
            continue
        except requests.Timeout as err:
            # Connected but no answer in time (ReadTimeout): a write may have run, so only a read moves on.
            reasons.append(f"{_host(base)} timed out ({type(err).__name__})")
            if method != _READ:
                break
            continue
        except requests.RequestException as err:
            reasons.append(f"{_host(base)} failed ({err})")
            break

        if not last and _route_missing(response):
            _mark_missing(base, method, route)
            reasons.append(f"{_host(base)} has no {route} (HTTP {response.status_code})")
            continue
        if not last and method == _READ and response.status_code >= 500:
            reasons.append(f"{_host(base)} answered HTTP {response.status_code}")
            continue
        if index:
            log.info("LAS_FALLBACK %s %s answered by %s after: %s", method.upper(), route, _host(base), "; ".join(reasons))
        if response.status_code == 401:
            raise LasUnavailable(f"LAS at {_host(base)} refused the key: PORTAL_JOURNEY_KEY must be the same in LAS's .env and this backend's.")
        if response.status_code == 503 and "PORTAL_JOURNEY_KEY" in (response.text or ""):
            raise LasUnavailable(f"LAS at {_host(base)} is not set up for the portal: PORTAL_JOURNEY_KEY is missing from its .env.")
        return response
    raise LasUnavailable("LAS did not answer: " + ("; ".join(reasons) or "no server tried"))


def get(path, **kwargs):
    return call("get", path, **kwargs)


def post(path, **kwargs):
    return call("post", path, **kwargs)


def put(path, **kwargs):
    return call("put", path, **kwargs)
