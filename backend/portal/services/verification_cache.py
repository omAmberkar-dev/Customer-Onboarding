"""What a customer has already verified (PAN, GSTIN, Aadhaar, Udyam, bank account), kept in the SAP cache table T088 for a while.

A value that passed verification is remembered against the signed-in customer, so reloading the form (or pressing Verify on the same value
again) is answered from SAP instead of calling the third-party verification API again. Only a passed check is kept, and only the answer the
form already gets (verified, message, the values it may fill): never the provider's record. The value itself is not stored, only a hash of it
with the other values the check depends on (the PAN beside a GSTIN, the IFSC and holder name beside a bank account, ...). It is a cache: a
SAP failure here is logged and the check simply goes to the provider.
"""
import hashlib
import json
import logging

from portal.services import sap_core

log = logging.getLogger(__name__)

SCOPE = "VERIFY"
TTL_SECONDS = 7 * 24 * 3600
# Whatever else the answer depends on, per service: a changed context is a different check.
CONTEXT = {
    "PAN": ("gstin",),
    "GSTIN": (),
    "AADHAAR": ("date_of_birth",),
    "UDYAM": ("pan",),
    "BANK": ("ifsc", "holder_name", "pan"),
    "DEMAT": (),
}


def _key(vendor_id, service, value, context):
    parts = [service, str(value or "").strip().upper()] + [str((context or {}).get(name) or "").strip().upper() for name in CONTEXT.get(service, ())]
    digest = hashlib.sha256("|".join(parts).encode("utf-8")).hexdigest()[:24]
    return f"VER:{vendor_id}:{service[:3]}:{digest}"


def recall(vendor_id, service, value, context=None):
    """The answer kept for this exact check, or None."""
    if service not in CONTEXT or not vendor_id:
        return None
    try:
        hit = sap_core.cache_get(_key(vendor_id, service, value, context))
    except Exception:  # noqa: BLE001 - a cache that cannot be read is a miss
        log.warning("VERIFY_CACHE_READ_FAILED vendor=%s service=%s", vendor_id, service)
        return None
    return hit if isinstance(hit, dict) and hit.get("verified") is True else None


def remember(vendor_id, service, value, body, context=None):
    """Keep a passed check (a failed one is never kept)."""
    if service not in CONTEXT or not vendor_id or not isinstance(body, dict) or body.get("verified") is not True:
        return
    kept = {key: item for key, item in body.items() if key != "_data"}
    try:
        sap_core.cache_put(_key(vendor_id, service, value, context), SCOPE, kept, TTL_SECONDS)
    except Exception:  # noqa: BLE001 - only a cache
        log.warning("VERIFY_CACHE_WRITE_FAILED vendor=%s service=%s", vendor_id, service)
