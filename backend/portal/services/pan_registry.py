"""Whether a PAN already belongs to an existing customer in SAP (human, 2026-11-20: "the User with same pan is not allowed
to register ... it is checked against the existing user in the SAP and then only next steps allowed").

The portal never talks to SAP itself: LAS answers, read only, from SAP's business partners (GET
/api/customer-portal/pan-check, LAS server/integrations/sap/pan-lookup.mjs: the partners whose IN2 tax number is the
PAN, leaving out this customer's own PORTAL-<vendor id> partner).

Safe over fast: when SAP cannot be asked (LAS or its SAP relay down, LAS without the route yet), the PAN counts as
unchecked and the customer cannot go on (PanCheckUnavailable), never as free. A short cache keeps the form's live check,
its Continue and the final submit from asking SAP three times for one PAN.

Switch: VENDOR_PAN_SAP_CHECK (on unless false / 0 / no / off).
"""

import logging
import os
import re
import threading
import time

from portal.integrations import las_client

log = logging.getLogger(__name__)

UNAVAILABLE = "Your PAN Could Not Be Checked Against Our Existing Customers Right Now. Please Try Again in a Moment."
TAKEN = "A customer with this PAN already exists."

PAN_PATTERN = re.compile(r"^[A-Z]{5}[0-9]{4}[A-Z]$")
CACHE_SECONDS = 120
_cache = {}  # (pan, vendor_id) -> (at, taken)
_lock = threading.Lock()


class PanCheckUnavailable(Exception):
    """SAP could not be asked: the PAN is neither taken nor free."""


def sap_check_enabled():
    return (os.getenv("VENDOR_PAN_SAP_CHECK") or "on").strip().lower() not in ("0", "false", "no", "off")


def _normalise(pan):
    return str(pan or "").strip().upper()


def taken_in_sap(pan, vendor_id=None):
    """True when a customer in SAP other than this vendor already holds `pan`, False when none does.
    Raises PanCheckUnavailable when SAP could not be asked."""
    value = _normalise(pan)
    key = (value, vendor_id)
    now = time.monotonic()
    with _lock:
        hit = _cache.get(key)
        if hit and now - hit[0] < CACHE_SECONDS:
            return hit[1]

    params = {"pan": value}
    if vendor_id is not None:
        params["portalId"] = vendor_id
    try:
        response = las_client.get("/pan-check", params=params)
    except las_client.LasUnavailable as err:
        log.warning("PAN_SAP_CHECK_UNAVAILABLE vendor=%s: %s", vendor_id, err)
        raise PanCheckUnavailable(str(err)) from err
    try:
        body = response.json() if response.status_code == 200 else None
    except ValueError:
        body = None
    if not isinstance(body, dict) or not isinstance(body.get("exists"), bool):
        log.warning("PAN_SAP_CHECK_UNAVAILABLE vendor=%s: LAS answered HTTP %s", vendor_id, response.status_code)
        raise PanCheckUnavailable(f"LAS answered HTTP {response.status_code}")

    taken = body["exists"]
    with _lock:
        _cache[key] = (now, taken)
        if len(_cache) > 2000:
            _cache.clear()
    if taken:
        log.info("PAN_SAP_TAKEN vendor=%s", vendor_id)
    return taken


def clear_cache():
    with _lock:
        _cache.clear()
