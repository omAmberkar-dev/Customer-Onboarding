"""The customer's agreements as LAS Central holds them, for every reader in the portal (home, notifications, the hold).

The portal stores no agreement data (docs/LAS-AGREEMENT-INTEGRATION.md): each reader asks Central. A short per-worker
cache (CACHE_SECONDS) keeps one page load from calling Central once per widget; signing clears the customer's entry.
Readers that only decorate a page (home, notification feed) get [] / None when Central is unreachable, never an error.
"""
import logging
import threading
import time
from datetime import date, datetime, timedelta, timezone

from portal.integrations import las_central

log = logging.getLogger(__name__)

CACHE_SECONDS = 30
IST = timezone(timedelta(hours=5, minutes=30))
_lock = threading.Lock()
_cache = {}  # vendor_id -> (monotonic time, body)


def listing(vendor_id, fresh=False):
    """Central's {items, hold_released_until?} for this customer (raises CentralUnavailable)."""
    now = time.monotonic()
    if not fresh:
        with _lock:
            hit = _cache.get(vendor_id)
        if hit and now - hit[0] < CACHE_SECONDS:
            return hit[1]
    body = las_central.list_agreements(vendor_id)
    with _lock:
        _cache[vendor_id] = (now, body)
    return body


def forget(vendor_id):
    with _lock:
        _cache.pop(vendor_id, None)


def items(vendor_id, fresh=False):
    return [item for item in listing(vendor_id, fresh).get("items", []) if isinstance(item, dict)]


def items_or_none(vendor_id):
    """items() for decorative readers: None when Central cannot be reached (logged)."""
    try:
        return items(vendor_id)
    except las_central.CentralUnavailable as err:
        log.warning("LAS Central agreements unavailable for customer %s: %s", vendor_id, err)
        return None


def when(value):
    """An ISO timestamp / date from Central as an aware datetime (UTC), or None."""
    if not value:
        return None
    text = str(value).strip().replace("Z", "+00:00")
    try:
        moment = datetime.fromisoformat(text)
    except ValueError:
        try:
            moment = datetime.combine(date.fromisoformat(text[:10]), datetime.min.time())
        except ValueError:
            return None
    return moment if moment.tzinfo else moment.replace(tzinfo=timezone.utc)


def local(moment):
    """An aware moment as the naive UTC time the portal's own rows use (so timelines sort together). The portal's rule is UTC in, IST on
    screen (frontend utils/serverTime.js reads a zone-less time as UTC): a naive IST time here showed 5 h 30 min late (2026-11-26)."""
    return moment.astimezone(timezone.utc).replace(tzinfo=None) if moment else None


def events(vendor_id):
    """Synthesised timeline rows {event_id, event_type: issued|signed, created_at, agreement_no, version, status, live},
    the shape the notification readers used to read from agreement_event. [] when Central is unreachable."""
    rows = []
    for item in items_or_none(vendor_id) or []:
        ref, version, status = item.get("reference") or item.get("agreement_id"), item.get("version"), item.get("status")
        issued_at = when(item.get("issued_at"))
        if issued_at:
            rows.append({"event_id": f"{item.get('agreement_id')}-v{version}-issued", "event_type": "issued", "created_at": issued_at,
                         "agreement_no": ref, "version": version, "status": status, "live": status == "sent"})
        signed_at = when((item.get("signed") or {}).get("signed_at"))
        if signed_at:
            rows.append({"event_id": f"{item.get('agreement_id')}-v{version}-signed", "event_type": "signed", "created_at": signed_at,
                         "agreement_no": ref, "version": version, "status": status, "live": False})
    return rows


def pending(vendor_id):
    """The newest agreement awaiting signature, or None."""
    for item in items_or_none(vendor_id) or []:
        if item.get("status") == "sent":
            return item
    return None
