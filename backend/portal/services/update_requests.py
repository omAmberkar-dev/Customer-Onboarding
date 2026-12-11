"""Change requests in SAP: T044 (header) and T045 (values), service zfs_sd_lasweb (SAP-SCHEMA-PLAN §5.4, §5.5, §12). Replaces the portal's
`vendor_update_request` table, `vendor.correction_fields` and the enterprise app's details requests.

One table for every kind (`Kind`): PROFILE (an active customer's change to their details), CORRECTION (an application-level correction asked
for while the application is with the maker or checker; field keys only). An active customer never overwrites their own T009 row from the
profile screen: "Send request" stores the old and new values of the changed fields in T045, and only the checker's approval applies them
(inside SAP, in one LUW with the status change, T030 and the event).

The public functions keep the shapes the portal's screens always had (legacy status words, `request_id`, `vendor_id`, JSON lists), so the
routes and the Home / Notifications readers do not change. The maker and checker act in LAS Central, which writes SAP directly; the portal
only creates a request, cancels its own correction, and reads.

Status words (SAP -> the old plain text): REQUESTED "update requested" (the maker's queue), FORWARDED "sent for approval" (the checker's),
APPLIED "approved", REJECTED "rejected", RETURNED "returned", CANCELLED "cancelled".

Before disbursement only: once any drawdown of the customer is disbursed or settled, a request can neither be sent nor approved, and when SAP
cannot be read the answer is "not now" (the restriction fails closed). `disbursement_lock` lives here for every writer that needs it.
"""
import logging
import threading
from datetime import datetime, timezone

from portal.integrations import sap_client

log = logging.getLogger(__name__)

# ---- SAP names -------------------------------------------------------------------------------------------------------------------
# PROVISIONAL (contract proposed to LASCC-Re-Architecture, 2026-11-26): snake_case guesses. Not yet checked against the generated
# $metadata. Change the names HERE only.
SERVICE = "zfs_sd_lasonb"                 # verified (SAP, 2026-11-27): T041, T044-T046
BINDING = "zfs_sb_lasonb_o4"                 # verified
ENTITY_HEADER = "LasChangeRequest"        # verified, T044
ENTITY_VALUES = "LasChangeRequestValue"   # verified, T045
NAV_VALUES = "_values"                    # in-memory key only: T044 has NO composition (SAP, 2026-11-27); values are T045 rows read separately
ACTION_CANCEL = "cancel"                  # PROVISIONAL, bound action on T044

# T044 header: portal key -> SAP property
P_HEADER = {
    "change_req_id": "change_req_id", "customer_id": "customer_id", "kind": "kind", "origin": "origin", "status": "status",
    "customer_reason": "customer_reason", "requested_by_user": "requested_by_user", "requested_at": "requested_at",
    "maker_user": "maker_user", "maker_at": "maker_at", "checker_user": "checker_user", "checker_at": "checker_at",
    "origin_status": "origin_status", "applied_at": "applied_at", "business_partner": "business_partner",
}  # PROVISIONAL (business_partner read live 2026-11-30 on LasChangeRequest)
# T045 value: portal key -> SAP property
P_VALUE = {"field_key": "field_key", "t009_field": "t009_field", "old_value": "old_value", "new_value": "new_value"}  # T045 (SAP, 2026-11-27)
P_VALUE_KEYS = {"change_req_id": "change_req_id"}  # the T045 key that points at its T044 header

# T004 drawdown, read only for the disbursement lock. ASSUMED: the service and the status words; T004's Status is still an open question
# (plan Q9). Owned by the T004 workstream; move these with it.
DRAWDOWN_SERVICE = "zfs_sd_lasdrawdown"        # ASSUMED
DRAWDOWN_BINDING = "zfs_sb_lasdrawdown_o4_api"  # ASSUMED
DRAWDOWN_SET = "LasDrawdown"                    # ASSUMED
P_DRAWDOWN = {"status": "status", "portal_customer_id": "portal_customer_id"}  # ASSUMED

# Details a customer may NOT ask to change through a change request (decided by the user, 2026-12-07; the same list is in LAS Central). Used for
# change requests ONLY, never for onboarding. Edit it here and nowhere else: the server refuses a request that changes one of them (400 naming
# the field, api/customer/profile.py) and the form shows them read-only (the list comes with the eligibility answer).
CHANGE_REQUEST_LOCKED_FIELDS = (
    "vendor_legal_name", "vendor_type", "year_established", "pan", "gstin", "msme_status", "cin", "udyam_number", "registration_number",
    "aadhaar_no", "street", "region", "postal_code",
)

# Domain values (not names)
KIND_PROFILE, KIND_CORRECTION = "PROFILE", "CORRECTION"
SAP_OPEN = ("REQUESTED", "FORWARDED")
DISBURSED = ("disbursed", "settled")

STATUS_REQUESTED = "update requested"
STATUS_SENT = "sent for approval"
STATUS_APPROVED = "approved"
STATUS_REJECTED = "rejected"
STATUS_RETURNED = "returned"
STATUS_CANCELLED = "cancelled"
OPEN_STATUSES = (STATUS_REQUESTED, STATUS_SENT)
_TEXT = {"REQUESTED": STATUS_REQUESTED, "FORWARDED": STATUS_SENT, "APPLIED": STATUS_APPROVED, "REJECTED": STATUS_REJECTED,
         "RETURNED": STATUS_RETURNED, "CANCELLED": STATUS_CANCELLED}
MAX_VALUE = 255  # T045 OldValue / NewValue are CHAR 255
LOCKED_AFTER_DISBURSEMENT = "Your details can't be changed after your loan has been disbursed. Please contact support if something is wrong."
CANNOT_CHECK = "We can't confirm your loan status right now, so your details can't be changed at the moment. Please try again later."


def status_text(sap_status):
    """The legacy status word for a SAP change-request status."""
    return _TEXT.get(str(sap_status or "").strip().upper(), str(sap_status or "").strip().lower())


def _lit(value):
    return sap_client.odata_string(value)


def _eq(names, key, value):
    """`<SAP property> eq '<value>'` for one portal key."""
    return f"{names[key]} eq {_lit(value)}"


def _text(value):
    value = "" if value is None else str(value)
    return value if len(value) <= MAX_VALUE else value[:MAX_VALUE]


def _field_name(value):
    """The field a T045 row changes: T009Field when it is set, else the form key."""
    return value.get(P_VALUE["t009_field"]) or value.get(P_VALUE["field_key"])


def _clean(row):
    """A T044 row (with its T045 values when expanded) as the dict the portal always had."""
    values = row.get(NAV_VALUES) or []
    old = {_field_name(v): v.get(P_VALUE["old_value"]) for v in values}
    new = {_field_name(v): v.get(P_VALUE["new_value"]) for v in values}
    return {
        "request_id": row.get(P_HEADER["change_req_id"]),
        "vendor_id": row.get(P_HEADER["customer_id"]),
        "kind": row.get(P_HEADER["kind"]),
        "status": status_text(row.get(P_HEADER["status"])),
        "sap_status": row.get(P_HEADER["status"]),
        "old_values": old,
        "new_values": new,
        "changed_fields": [v.get(P_VALUE["field_key"]) for v in values],
        "requested_by": row.get(P_HEADER["requested_by_user"]),
        "requested_at": row.get(P_HEADER["requested_at"]),
        "maker_actor": row.get(P_HEADER["maker_user"]),
        "checker_actor": row.get(P_HEADER["checker_user"]),
        "rejection_reason": row.get(P_HEADER["customer_reason"]),
        "origin_status": row.get(P_HEADER["origin_status"]),
        "applied_at": row.get(P_HEADER["applied_at"]),
        "updated_at": (row.get(P_HEADER["applied_at"]) or row.get(P_HEADER["checker_at"]) or row.get(P_HEADER["maker_at"])
                       or row.get(P_HEADER["requested_at"])),
        "etag": row.get("@odata.etag"),
    }


def _attach_values(headers):
    """Read the T045 value rows of these T044 headers (flat entities: no $expand) and put them on each header under NAV_VALUES."""
    ids = [h.get(P_HEADER["change_req_id"]) for h in headers if h.get(P_HEADER["change_req_id"])]
    by_id = {}
    for start in range(0, len(ids), 20):
        clause = " or ".join(_eq(P_VALUE_KEYS, "change_req_id", i) for i in ids[start:start + 20])
        rows, _ = sap_client.query(SERVICE, ENTITY_VALUES, binding=BINDING, filter=clause, top=500)
        for value in rows:
            by_id.setdefault(value.get(P_VALUE_KEYS["change_req_id"]), []).append(value)
    return [{**h, NAV_VALUES: by_id.get(h.get(P_HEADER["change_req_id"]), [])} for h in headers]


def _query(customer_id, kind, statuses=None, *, top=100):
    clause = f"{_eq(P_HEADER, 'customer_id', customer_id)} and {_eq(P_HEADER, 'kind', kind)}"
    if statuses:
        clause += " and (" + " or ".join(_eq(P_HEADER, "status", s) for s in statuses) + ")"
    rows, _ = sap_client.query(SERVICE, ENTITY_HEADER, binding=BINDING, filter=clause, orderby=f"{P_HEADER['requested_at']} desc", top=top)
    return _attach_values(rows)


def _business_partner(vendor_id, business_partner=None):
    """The customer's SAP business partner (LAS reads it off the request, to find the customer without a second lookup). "" when the customer
    has none yet or SAP cannot say: a request is never held back for it."""
    if business_partner:
        return str(business_partner).strip()
    try:
        from portal.services import sap_customers  # here, not at the top: sap_customers is a heavier module than this one needs on import
        me = sap_customers.get(vendor_id) or {}
        partner = str(me.get("business_partner") or "").strip()
        if not partner and me.get("email"):
            # A migrated customer's own row has no partner; LAS holds it on its maker row with the same e-mail (the same lookup the loans use,
            # sap_loans.customer). Written as T009 holds it, 9 or 10 digits, without padding.
            partner = str(sap_customers.partner_by_email(me["email"]) or "").strip()
        return partner
    except sap_client.SapError:
        return ""


def create_with_values(vendor_id, kind, requested_by, values, business_partner=None):
    """Create one change request the way SAP's flat entities need it: the T044 header first, then one T045 row per value (T044/T045 have no
    composition, 2026-11-27). `values` are T045 rows as dicts of P_VALUE keys. The header carries the customer's business partner and starts
    as REQUESTED with its time (read live 2026-11-30: without them a new request had a blank status, so it sat in neither LAS queue and the
    CR_OPEN guard never saw it as open). SAP numbers the header (change_req_id comes back), sets the customer's PortalStatus and writes T030;
    it refuses a second open request (CR_OPEN 409). If a value row fails, the header is withdrawn (best effort) and the error is raised.
    Returns the request as _clean shapes it. Raises sap_client.SapError."""
    body = {P_HEADER["customer_id"]: str(vendor_id), P_HEADER["kind"]: kind, P_HEADER["origin"]: "portal", P_HEADER["requested_by_user"]: requested_by or "",
            P_HEADER["business_partner"]: _business_partner(vendor_id, business_partner)}
    started = {P_HEADER["status"]: "REQUESTED", P_HEADER["requested_at"]: datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")}
    try:
        header, etag = sap_client.post(SERVICE, ENTITY_HEADER, binding=BINDING, json={**body, **started})
    except sap_client.SapError as err:
        # SAP's own determination may own the status and the time: when it refuses them as input, send the request without (as before).
        if err.status not in (400, 422) or err.code in ("CR_OPEN", "STALE_VERSION"):
            raise
        log.warning("CHANGE_REQUEST_STATUS_REFUSED customer=%s kind=%s: %s", vendor_id, kind, err.code)
        header, etag = sap_client.post(SERVICE, ENTITY_HEADER, binding=BINDING, json=body)
    request_id = header.get(P_HEADER["change_req_id"])
    if not request_id:
        raise sap_client.SapError("SAP_NO_KEY", "We couldn't record your request. Please try again.", 502,
                                  "T044 answered without change_req_id: SAP numbering for T044 is not live yet")
    written = []
    try:
        for value in values:
            body, _ = sap_client.post(SERVICE, ENTITY_VALUES, binding=BINDING, json={
                P_VALUE_KEYS["change_req_id"]: request_id, **{P_VALUE[k]: v for k, v in value.items()}})
            written.append(body or {P_VALUE_KEYS["change_req_id"]: request_id, **{P_VALUE[k]: v for k, v in value.items()}})
    except sap_client.SapError:
        try:
            path = sap_client.entity_path(ENTITY_HEADER, **{P_HEADER["change_req_id"]: str(request_id)})
            sap_client.delete(SERVICE, path, header.get("@odata.etag") or etag or "*", binding=BINDING)
        except sap_client.SapError as undo:
            log.error("CHANGE_REQUEST_UNDO_FAILED request=%s: %s", request_id, undo.code)
        raise
    return _clean({**header, "@odata.etag": header.get("@odata.etag") or etag, NAV_VALUES: written})


def create_request(vendor_id, old_values, new_values, changed_fields, requested_by):
    """Send a profile change for review (T044 header + T045 rows); returns the request. SAP refuses a second open one (CR_OPEN 409)
    and an invalid value, and sets PortalStatus, T030 and the event itself. Raises sap_client.SapError."""
    values = [{"field_key": key, "t009_field": key, "old_value": _text((old_values or {}).get(key)),
               "new_value": _text((new_values or {}).get(key))} for key in changed_fields]
    return create_with_values(vendor_id, KIND_PROFILE, requested_by, values)


def get_request(request_id):
    """One change request (with its values), or None."""
    path = sap_client.entity_path(ENTITY_HEADER, **{P_HEADER["change_req_id"]: str(request_id)})
    try:
        body, etag = sap_client.get(SERVICE, path, binding=BINDING)
    except sap_client.SapError as err:
        if err.code == "NOT_FOUND":
            return None
        raise
    return _clean(_attach_values([{**body, "@odata.etag": body.get("@odata.etag") or etag}])[0])


def list_requests(vendor_id):
    """The customer's profile change requests, newest first."""
    return [_clean(row) for row in _query(vendor_id, KIND_PROFILE)]


def get_open_request(vendor_id):
    """The customer's open profile request (REQUESTED or FORWARDED), or None."""
    rows = _query(vendor_id, KIND_PROFILE, SAP_OPEN, top=1)
    return _clean(rows[0]) if rows else None


DETAIL_KINDS = (KIND_PROFILE, "BANK", "DEMAT")  # the kinds that change T009 details; LAS lists each kind on its own and never de-duplicates
_customer_locks, _locks_guard = {}, threading.Lock()


def customer_lock(customer_id):
    """One lock per customer: the open-request check and the create of a details change run as one step in this process, so a double click or
    a retry cannot slip a second request in between. Across workers SAP's CR_OPEN refusal is still the backstop."""
    with _locks_guard:
        return _customer_locks.setdefault(str(customer_id), threading.Lock())


def open_overlapping(customer_id, field_keys):
    """The customer's open (REQUESTED or FORWARDED) PROFILE, BANK or DEMAT request that carries any of these field keys, else None. LAS lists
    every kind separately, so the same detail must never be open under two kinds (2026-12-10: a bank change reached LAS as both)."""
    wanted = {str(k) for k in field_keys}
    clause = f"{_eq(P_HEADER, 'customer_id', customer_id)} and (" + " or ".join(_eq(P_HEADER, "status", s) for s in SAP_OPEN) + ")"
    rows, _ = sap_client.query(SERVICE, ENTITY_HEADER, binding=BINDING, filter=clause, orderby=f"{P_HEADER['requested_at']} desc", top=100)
    rows = [r for r in rows if str(r.get(P_HEADER["kind"]) or "").upper() in DETAIL_KINDS]
    for row in _attach_values(rows) if rows else []:
        carried = {_field_name(v) for v in row.get(NAV_VALUES, [])} | {v.get(P_VALUE["field_key"]) for v in row.get(NAV_VALUES, [])}
        if wanted & carried:
            return _clean(row)
    return None


# --- application-level corrections (while the application is with the maker or checker) -----------------------------------------

def create_correction(vendor_id, field_keys, requested_by):
    """Ask to change these fields while the application is under review (Kind CORRECTION: field keys only, no values). SAP moves the
    customer to PortalStatus 10 (the maker's queue) or 11 (the checker's) and remembers the queue it came from in OriginStatus.
    Raises sap_client.SapError (INVALID_TRANSITION / STALE_VERSION 409: the application has just moved on)."""
    return create_with_values(vendor_id, KIND_CORRECTION, requested_by, [{"field_key": key, "t009_field": key} for key in field_keys])


def open_correction(vendor_id):
    """The customer's open correction request (fields asked for and whose queue it is in), or None."""
    rows = _query(vendor_id, KIND_CORRECTION, SAP_OPEN, top=1)
    return _clean(rows[0]) if rows else None


def cancel_correction(vendor_id):
    """Withdraw the customer's open correction: SAP restores the queue from OriginStatus. False when there is none (a reviewer got there
    first). Raises sap_client.SapError."""
    request = open_correction(vendor_id)
    if request is None:
        return False
    path = sap_client.entity_path(ENTITY_HEADER, **{P_HEADER["change_req_id"]: str(request["request_id"])}) + f"/{ACTION_CANCEL}"
    sap_client.post(SERVICE, path, json={}, etag=request["etag"] or "*", binding=BINDING)
    return True


# --- the disbursement lock -------------------------------------------------------------------------------------------------------

def disbursement_lock(vendor_id):
    """(locked, reason): locked is True after disbursement and also when SAP cannot be read (fail closed)."""
    status_clause = " or ".join(_eq(P_DRAWDOWN, "status", s) for s in DISBURSED)
    try:
        rows, _ = sap_client.query(
            DRAWDOWN_SERVICE, DRAWDOWN_SET, binding=DRAWDOWN_BINDING, top=1, select=P_DRAWDOWN["status"],
            filter=f"{_eq(P_DRAWDOWN, 'portal_customer_id', vendor_id)} and ({status_clause})")
    except sap_client.SapError as err:
        log.warning("DISBURSEMENT_LOCK_UNREADABLE vendor=%s: %s", vendor_id, err.code)
        return True, CANNOT_CHECK
    if rows:
        return True, LOCKED_AFTER_DISBURSEMENT
    return False, None
