"""What LAS's record of a customer must hold before the portal lets them apply (human, 2026-11-21: "the request must reach LAS for
update and once that is done then only the further flow goes"): the Demat details before a sanction (loan application), the Bank
account details before a drawdown. They are optional at onboarding. LAS is the source of truth, not the portal's own vendor row:

    GET {LAS}/api/customer-portal/readiness?portalId=
        200 {found, demat: {missing: [{key, label}], request: null | {id, status, requestedAt, remark}}, bank: {same}}
        request.status: "Requested" (with LAS's maker), "Applied", "Declined" (remark = the reason); found false = nothing missing
    POST {LAS}/api/customer-portal/details-update-requests {portalId, kind, values} -> 201 {request}   (customer_readiness.py, api)

    GET /vendors/me/readiness       { demat: {ready, missing, request}, bank: {...}, unavailable }
    sanction and drawdown submits   refused 409 with the shape of LAS's own refusal (code CUSTOMER_DETAILS_MISSING) while LAS says missing

When LAS cannot be reached, or does not have the route yet, readiness is UNAVAILABLE and nothing is blocked on a guess: LAS still
enforces its own CUSTOMER_DETAILS_MISSING refusal on the sanction and the drawdown, and the portal passes it through (las_refusals.py).
LAS's answer is kept for CACHE_SECONDS per customer so the guard and the screen do not both ask; a request sent to LAS clears it.
"""
import logging
import threading
import time

from flask import jsonify

from portal.api.customer import customer_journey
from portal.api.customer.customer_journey import LasUnavailable

log = logging.getLogger(__name__)

CODE = "CUSTOMER_DETAILS_MISSING"
PATH = "/readiness"
KINDS = ("demat", "bank")
CACHE_SECONDS = 15
TITLES = {"demat": "Demat details", "bank": "Bank account details"}
BEFORE = {"demat": "applying for a loan", "bank": "requesting a drawdown"}

_lock = threading.Lock()
_cache = {}  # vendor_id -> (monotonic expiry, state)


def clear_cache(vendor_id=None):
    with _lock:
        if vendor_id is None:
            _cache.clear()
        else:
            _cache.pop(str(vendor_id), None)


def message(kind, missing, request=None):
    names = [m["label"] for m in missing]
    listed = names[0] if len(names) == 1 else f"{', '.join(names[:-1])} and {names[-1]}"
    if request and request.get("status") == "Requested":
        return f"Your {TITLES[kind].lower()} were sent to LAS and are waiting to be updated. You can go on once LAS has updated them."
    return f"Add your {TITLES[kind].lower()} before {BEFORE[kind]}: {listed} {'is' if len(names) == 1 else 'are'} missing from your record."


def refusal(kind, missing, request=None):
    """The 409 answer, in the shape LAS's own refusal is passed on in (las_refusals.details_missing)."""
    return {"error": message(kind, missing, request), "details": {"code": CODE, "kind": kind, "missing": missing}}


def _missing(items):
    out = []
    for item in items:
        if isinstance(item, dict) and (item.get("key") or item.get("label")):
            out.append({"key": str(item.get("key") or ""), "label": str(item.get("label") or item.get("key") or "")})
    return out


def _request(item):
    if not isinstance(item, dict) or not item.get("status"):
        return None
    return {"id": item.get("id"), "status": str(item["status"]), "requestedAt": item.get("requestedAt"),
            "remark": item.get("remark") if isinstance(item.get("remark"), str) else ""}


def _read(vendor_id):
    """LAS's readiness as {demat: {ready, missing, request}, bank: {...}}, or LasUnavailable."""
    response = customer_journey._las(PATH, params={"portalId": vendor_id})
    try:
        body = response.json() if response.status_code == 200 else None
    except ValueError:
        body = None
    if not isinstance(body, dict) or not isinstance(body.get("found"), bool):
        raise LasUnavailable(f"LAS answered HTTP {response.status_code} ({response.headers.get('Content-Type', '')}) for {PATH}")
    state = {}
    for kind in KINDS:
        part = body.get(kind) if body["found"] else {}
        part = part if isinstance(part, dict) else {}
        if body["found"] and not isinstance(part.get("missing"), list):
            raise LasUnavailable(f"LAS's readiness has no {kind} section")
        missing = _missing(part.get("missing") or [])
        state[kind] = {"ready": not missing, "missing": missing, "request": _request(part.get("request"))}
    return state


def readiness(vendor_id):
    """{demat: {ready, missing, request}, bank: {...}} as LAS holds the record, or None when LAS cannot say."""
    key = str(vendor_id)
    now = time.monotonic()
    with _lock:
        hit = _cache.get(key)
        if hit and hit[0] > now:
            return hit[1]
    try:
        state = _read(vendor_id)
    except LasUnavailable as err:
        # Info, not a warning: nothing fails (the submit goes on to LAS, which warns itself if it is really down, and enforces its own rule).
        log.info("READINESS_LAS_UNAVAILABLE vendor=%s: %s", vendor_id, err)
        return None
    with _lock:
        _cache[key] = (time.monotonic() + CACHE_SECONDS, state)
    return state


def guard(vendor_id, kind):
    """None when the customer may go on (ready, or LAS cannot say); else the (response, 409) to return from the submit route."""
    state = readiness(vendor_id)
    if state is None or state[kind]["ready"]:
        return None
    return jsonify(refusal(kind, state[kind]["missing"], state[kind]["request"])), 409
