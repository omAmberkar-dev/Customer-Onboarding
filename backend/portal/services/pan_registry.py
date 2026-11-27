"""Whether a PAN already belongs to another customer (human, 2026-11-20: "the User with same pan is not allowed to register").

Customer Central reads T009 itself now (sap_customers.pan_taken: a $filter on Pan, ignoring the customer's own row, a customer who has only
signed up, and a rejected one), so the old hop through LAS (/api/customer-portal/pan-check) is gone. Nothing is cached: one indexed read
is as cheap as a cache lookup, and a stale "free" is the one answer this check must not give.

Safe over fast: when SAP cannot be asked, the PAN counts as unchecked and the customer cannot go on (PanCheckUnavailable), never as free.

Switch: VENDOR_PAN_SAP_CHECK (on unless false / 0 / no / off).
"""
import logging
import os
import re

from portal.integrations import sap_client
from portal.services import sap_customers

log = logging.getLogger(__name__)

UNAVAILABLE = "Your PAN Could Not Be Checked Against Our Existing Customers Right Now. Please Try Again in a Moment."
TAKEN = "A customer with this PAN already exists."

PAN_PATTERN = re.compile(r"^[A-Z]{5}[0-9]{4}[A-Z]$")


class PanCheckUnavailable(Exception):
    """SAP could not be asked: the PAN is neither taken nor free."""


def sap_check_enabled():
    return (os.getenv("VENDOR_PAN_SAP_CHECK") or "on").strip().lower() not in ("0", "false", "no", "off")


def taken(pan, vendor_id=None):
    """True when another customer than `vendor_id` (a RequestID) holds `pan`, False when none does.
    Raises PanCheckUnavailable when SAP could not be asked."""
    try:
        found = sap_customers.pan_taken(pan, exclude_request_id=vendor_id)
    except sap_client.SapError as err:
        log.warning("PAN_SAP_CHECK_UNAVAILABLE vendor=%s: %s %s", vendor_id, err.code, err.detail)
        raise PanCheckUnavailable(err.message) from err
    if found:
        log.info("PAN_SAP_TAKEN vendor=%s", vendor_id)
    return found
