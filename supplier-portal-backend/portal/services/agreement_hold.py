"""The agreement hold: an active vendor with no agreement in force is on hold, and every write is refused until a new one starts.

No grace period and no stored status: the state is derived from the dates of the agreements LAS Central reports as signed.
The same rule lives in the enterprise app (agreement_hold.py) - keep the two identical.

  * AGREEMENT_EXPIRY_HOLD (default true; false = never hold).
  * Only vendors whose status is 'active' can be on hold, and only once an agreement has been signed.
  * A signed agreement is in force from its start date to its end date, both inclusive (today = the server date).
  * Nothing in force: reason 'expired' (nothing signed in the future; expired_on = the latest end) or 'between_agreements'
    (a signed one starts later; next_start).
  * A release LAS Central grants (hold_released_until on its agreements list) lifts the hold until that date.
"""
import json
import logging
import os
from datetime import date, datetime, timedelta, timezone
from functools import wraps

from flask import g, jsonify

from portal.integrations import las_central
from portal.services import central_agreements

log = logging.getLogger(__name__)

EXPIRING_DAYS = 60
IST = timezone(timedelta(hours=5, minutes=30))  # dates are IST calendar days, both ends inclusive
HOLD_MESSAGE = "Your agreement has expired. Actions are on hold until a new agreement is signed."


def enabled():
    return (os.getenv("AGREEMENT_EXPIRY_HOLD") or "true").strip().lower() not in ("0", "false", "no", "off")


def _day(value):
    try:
        return date.fromisoformat(str(value)[:10]) if value else None
    except ValueError:
        return None


def _detail(value):
    if isinstance(value, (bytes, bytearray)):
        value = value.decode("utf-8")
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except ValueError:
            return {}
    return value if isinstance(value, dict) else {}


def _periods(signed_rows):
    out = []
    for row in signed_rows:
        start, end = _day(row.get("start_iso")), _day(row.get("end_iso"))
        if start is not None and end is not None:
            out.append((start, end))
    return out


def evaluate(status, signed_rows, release, today, is_enabled=True):
    """The hold state: {on_hold, reason, expired_on, next_start, released_until}. `release` is the latest release event
    ({'event_type', 'detail'}) or None."""
    state = {"on_hold": False, "reason": None, "expired_on": None, "next_start": None, "released_until": None}
    periods = _periods(signed_rows)
    if not is_enabled or str(status or "").strip().lower() != "active" or not periods:
        return state
    if any(start <= today <= end for start, end in periods):
        return state
    future = [start for start, _ in periods if start > today]
    state["reason"] = "between_agreements" if future else "expired"
    state["expired_on"] = max(end for _, end in periods).isoformat()
    state["next_start"] = min(future).isoformat() if future else None
    until = _day(_detail(release.get("detail")).get("until")) if release and release.get("event_type") == "hold_released" else None
    if until is not None and until >= today:
        state["released_until"] = until.isoformat()
        return state
    state["on_hold"] = True
    return state


def expiry_of(signed_rows, today):
    """{end_date, days_left, expiring} of the agreement in force (the one that ends last when several are), else None."""
    in_force = [(start, end) for start, end in _periods(signed_rows) if start <= today <= end]
    if not in_force:
        return None
    end = max(end for _, end in in_force)
    left = (end - today).days
    return {"end_date": end.isoformat(), "days_left": left, "expiring": left <= EXPIRING_DAYS}


def _signed_rows(listing):
    """Central's signed agreements as {start_iso, end_iso} periods (a superseded agreement that was signed still counts
    for the time it covered)."""
    return [
        {"agreement_id": item.get("agreement_id"), "version": item.get("version"),
         "start_iso": item.get("effective_date"), "end_iso": item.get("end_date")}
        for item in listing.get("items", []) if isinstance(item, dict) and item.get("signed")
    ]


def state_for(vendor_id, status, today=None):
    """(hold, expiry) for one customer, from LAS Central's agreements. Fail-open: when Central cannot be reached the
    customer is not put on hold (logged), so an outage at Central never freezes every customer."""
    today = today or datetime.now(IST).date()
    try:
        listing = central_agreements.listing(vendor_id)
    except las_central.CentralUnavailable as err:
        log.warning("Agreement hold not evaluated for customer %s (LAS Central unavailable: %s)", vendor_id, err)
        # TODO(human): decide what an outage at LAS Central means for the hold. Today it fails OPEN (nobody is held, the
        # write goes through). Alternatives: fail closed (refuse writes with 423/503), or fail open only for a grace
        # window using the last listing seen. Return (hold_state, expiry) as evaluate()/expiry_of() do.
        return evaluate(status, [], None, today, False), None
    signed = _signed_rows(listing)
    until = listing.get("hold_released_until")
    release = {"event_type": "hold_released", "detail": {"until": until}} if until else None
    return evaluate(status, signed, release, today, enabled()), expiry_of(signed, today)

UNSIGNED_MESSAGE = "Sign your agreement before you request a drawdown. You can sign it from the Agreements page."


def has_signed(vendor_id):
    """Whether LAS Central holds a signed agreement for the customer. Raises las_central.CentralUnavailable."""
    return any(isinstance(item, dict) and item.get("signed") for item in central_agreements.listing(vendor_id).get("items", []))


def signed_guard(view):
    """Refuse the write with HTTP 423 until the customer has signed an agreement (drawdowns: the portal opens at onboarding
    approval, money moves only under a signed agreement). Fails closed: when Central cannot say, the write waits (503), since
    the drawdown could not be checked against an agreement. Put it under @auth.vendor_required."""
    @wraps(view)
    def wrapper(*args, **kwargs):
        vendor = getattr(g, "vendor", None)
        if vendor is not None:
            try:
                signed = has_signed(vendor["vendor_id"])
            except las_central.CentralUnavailable as err:
                log.warning("Agreement check unavailable for customer %s: %s", vendor["vendor_id"], err)
                return jsonify({"error": "Your agreement can't be checked right now. Please try again in a little while.",
                                "code": "las_unavailable"}), 503
            if not signed:
                return jsonify({"error": UNSIGNED_MESSAGE, "code": "agreement_unsigned"}), 423
        return view(*args, **kwargs)
    return wrapper


def hold_response(hold):
    return jsonify({
        "error": HOLD_MESSAGE, "code": "agreement_expired", "expired_on": hold.get("expired_on"), "reason": hold.get("reason"),
    }), 423


def write_guard(view):
    """Refuse a vendor's write with HTTP 423 while the vendor is on hold. Put it under @auth.vendor_required."""
    @wraps(view)
    def wrapper(*args, **kwargs):
        vendor = getattr(g, "vendor", None)
        if vendor is not None:
            hold, _ = state_for(vendor["vendor_id"], vendor.get("status"))
            if hold and hold["on_hold"]:
                return hold_response(hold)
        return view(*args, **kwargs)
    return wrapper
