"""What the customer's record in SAP must hold before the portal lets them apply (human, 2026-11-21): the Demat details before a sanction (loan
application), the Bank account details before a drawdown. They are optional at onboarding. SAP's T009 is the record, read directly:

    GET /vendors/me/readiness       { demat: {ready, missing, request}, bank: {...} }
    sanction and drawdown submits   refused 409 with the shape of the refusal the screens already know (code CUSTOMER_DETAILS_MISSING)
                                    while a detail is missing

A kind is ready when every one of its T009 fields has a value (DEMAT_KEYS / BANK_KEYS). `request` is the customer's latest details request of
that kind (T044 change request, Kind DEMAT or BANK): "Requested" while it waits with LAS's maker or checker, "Applied", or "Declined" with the
reason as `remark`. A request the customer sends is a T044 row (create_request); LAS's maker applies it to T009, and the screens' Apply
buttons open once T009 holds the values.

Nothing is cached: readiness is one read of T009 (and one of T044 only while something is missing). When SAP cannot say, the guard refuses
with a plain 503: with LAS no longer in between to enforce its own rule, nothing is let through on a guess.

T044's service, entity and composition names are provisional (constants below), to the contract proposed to LASCC-Re-Architecture.
"""
import logging

from flask import jsonify

from portal.integrations import sap_client
from portal.services import sap_customers, update_requests

log = logging.getLogger(__name__)

CODE = "CUSTOMER_DETAILS_MISSING"
KINDS = ("demat", "bank")
TITLES = {"demat": "Demat details", "bank": "Bank account details"}
BEFORE = {"demat": "applying for a loan", "bank": "requesting a drawdown"}
# kind -> ((customer field, label shown), ...): the T009 fields that must hold a value
FIELDS = {
    "demat": (("demat_id", "Demat ID"), ("dp_id", "DP ID"), ("bo_id", "BO ID"), ("depository", "Depository")),
    "bank": (("account_holder_name", "Account holder name"), ("bank_name", "Bank name"), ("branch_name", "Branch"),
             ("bank_account_no", "Account number"), ("ifsc_code", "IFSC")),
}

# T044 change requests (service zfs_sd_lasonb): the names and the header-then-values writing live in services/update_requests.py.
OPEN_STATUSES = ("REQUESTED", "FORWARDED")
_STATUS_WORDS = {"REQUESTED": "Requested", "FORWARDED": "Requested", "APPLIED": "Applied", "REJECTED": "Declined", "RETURNED": "Declined", "CANCELLED": "Declined"}


def message(kind, missing, request=None):
    names = [m["label"] for m in missing]
    listed = names[0] if len(names) == 1 else f"{', '.join(names[:-1])} and {names[-1]}"
    if request and request.get("status") == "Requested":
        return f"Your {TITLES[kind].lower()} were sent to LAS and are waiting to be updated. You can go on once LAS has updated them."
    return f"Add your {TITLES[kind].lower()} before {BEFORE[kind]}: {listed} {'is' if len(names) == 1 else 'are'} missing from your record."


def refusal(kind, missing, request=None):
    """The 409 answer, in the shape the screens know (las_refusals.details_missing)."""
    return {"error": message(kind, missing, request), "details": {"code": CODE, "kind": kind, "missing": missing}}


def _missing(vendor, kind):
    return [{"key": key, "label": label} for key, label in FIELDS[kind] if not str((vendor or {}).get(key) or "").strip()]


def _request_of(row):
    if not row:
        return None
    H = update_requests.P_HEADER
    status = str(row.get(H["status"]) or "").upper()
    reason = row.get(H["customer_reason"])
    return {"id": row.get(H["change_req_id"]), "status": _STATUS_WORDS.get(status, status.title()), "requestedAt": row.get(H["requested_at"]) or None,
            "remark": reason if isinstance(reason, str) else ""}


def latest_request(vendor_id, kind):
    """The customer's latest details request for this kind ({id, status, requestedAt, remark}), or None. Demat and Bank details are sent
    as PROFILE change requests (the one Change Requests path, create_request), so the newest PROFILE request that asks for one of this
    kind's fields is its request."""
    keys = {key for key, _ in FIELDS[kind]}
    for row in update_requests._query(vendor_id, update_requests.KIND_PROFILE, top=50):
        cleaned = update_requests._clean(row)
        if keys & set(cleaned["changed_fields"]):
            return _request_of(row)
    return None


def readiness(vendor_id, vendor=None):
    """{demat: {ready, missing, request}, bank: {...}} as T009 holds the record. Raises sap_client.SapError when SAP cannot say (NOT_FOUND when
    there is no such customer). Pass the customer's record as `vendor` when the caller has just read it."""
    vendor = vendor if vendor is not None else sap_customers.get(vendor_id)
    if vendor is None:
        raise sap_client.SapError("NOT_FOUND", "Not found.", 404)
    state = {}
    for kind in KINDS:
        missing = _missing(vendor, kind)
        state[kind] = {"ready": not missing, "missing": missing, "request": latest_request(vendor_id, kind) if missing else None}
    return state


def create_request(vendor_id, kind, values, requested_by):
    """Send the customer's Demat or Bank details to the maker as a PROFILE change request: the same request, review and audit as the Edit
    Details "Portal change" (one path to LAS, 2026-12-11). Returns {id, kind, status, requestedAt}. SapError CR_OPEN (409) when a
    profile request is already open."""
    vendor = sap_customers.get(vendor_id) or {}
    rows = [{"field_key": key, "t009_field": key, "old_value": str(vendor.get(key) or "")[:255], "new_value": str(value)[:255]}
            for key, value in values.items()]
    created = update_requests.create_with_values(vendor_id, update_requests.KIND_PROFILE, requested_by, rows, business_partner=vendor.get("business_partner"))
    request = _request_of({update_requests.P_HEADER["status"]: created.get("sap_status"), update_requests.P_HEADER["change_req_id"]: created.get("request_id"),
                           update_requests.P_HEADER["requested_at"]: created.get("requested_at")}) or {}
    return {"id": request.get("id"), "kind": kind, "status": request.get("status") or "Requested", "requestedAt": request.get("requestedAt")}


def guard(vendor_id, kind, vendor=None):
    """None when the customer may go on (ready); else the (response, status) to return from the submit route: 409 with the refusal while a
    detail is missing, 503 when SAP cannot say."""
    try:
        state = readiness(vendor_id, vendor)
    except sap_client.SapError as err:
        log.warning("READINESS_SAP_UNAVAILABLE vendor=%s: %s %s", vendor_id, err.code, err.detail)
        body, status = err.as_response()
        return jsonify(body), status
    if state[kind]["ready"]:
        return None
    return jsonify(refusal(kind, state[kind]["missing"], state[kind]["request"])), 409
