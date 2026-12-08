"""Customer-initiated change requests while the application is with the maker or checker, and the eligibility check for changes after approval.

While the application is with the maker or checker the customer can ask to change some fields. SAP does the state change: the request is a T044
row of Kind CORRECTION (field keys only, services/update_requests.py), SAP moves PortalStatus to 10 (the maker's queue) or 11 (the checker's) and
remembers the queue it came from, and that role is e-mailed. The reviewer then returns the application with the normal return (PortalStatus 04)
or declines the request (SAP restores the queue). The customer can also cancel while it is waiting. Resubmitting after a return follows the usual
path. What may be asked for comes from T040 (the per-entity list of fields that may be flagged), not from a table of the portal's own.
"""
import logging
import os

from flask import Blueprint, g, jsonify, request

from portal.core import auth
from portal.integrations import sap_client, shared_services
from portal.integrations.shared_services import _now_ist_text
from portal.services import agreement_hold, email_groups, sap_customers, update_requests
from portal.services.vendors import FRONTEND_BASE_URL, MAKER_EMAIL
from portal.api.onboarding import onboarding

log = logging.getLogger(__name__)
bp = Blueprint("change_requests", __name__)

MAX_REQUESTED_FIELDS = 30
# The e-mail group of the queue the request is in.
_ROLE_GROUP = {auth.STAGE_MAKER_REVIEW: "MAKER", auth.STAGE_CHECKER_REVIEW: "CHECKER"}
# A dedicated template in the shared email service; until it is deployed the closest existing one is used.
CHANGE_REQUESTED_TEMPLATE = os.getenv("VENDOR_CHANGE_REQUESTED_TEMPLATE", "vendor_registration_submitted")

# ---- SAP names -------------------------------------------------------------------------------------------------------------------
# T040 (LasReturnField, the per-entity list of fields that may be flagged), service zfs_sd_lasreturn (verified by SAP, 2026-11-27).
# PROVISIONAL (contract proposed to LASCC-Re-Architecture, 2026-11-26): snake_case guesses, not yet checked against $metadata.
# Change the names HERE only.
FIELD_SERVICE = "zfs_sd_lasreturn"            # verified
FIELD_BINDING = "zfs_sb_lasreturn_o4"            # verified
FIELD_SET = "LasReturnField"                  # verified
# portal key -> SAP property, T040
P_FIELD = {
    "entity_type": "entity_type", "field_key": "field_key", "field_label": "field_label", "field_group": "field_group",
    "edit_customer": "edit_customer", "locked_by_gstin": "locked_by_gstin", "active": "active", "sort_order": "sort_order",
}  # PROVISIONAL
ENTITY_TYPE = "CUSTOMER"                      # domain value (ZDO_LAS_OBJTYPE), not a name
FLAG_SET = "X"                                # ABAP boolean value (a domain value, not a name)


def _sap_error(err):
    body, status = err.as_response()
    return jsonify(body), status


def _flag_is_set(key):
    """`<SAP property> eq true` for one T040 flag (Edm.Boolean in the service; `eq 'X'` is refused, live 2026-12-07)."""
    return f"{P_FIELD[key]} eq true"


def _field_master(has_gstin):
    """{field_key: {field_key, field_label, section}} of what a customer may ask to change: the active T040 fields the customer can edit.

    Fields the GSTIN lookup fills in are left out for a customer who has a GSTIN, since they cannot edit those (LockedByGstin).
    Raises sap_client.SapError."""
    rows, _ = sap_client.query(
        FIELD_SERVICE, FIELD_SET, binding=FIELD_BINDING, top=500, orderby=f"{P_FIELD['sort_order']} asc",
        filter=(f"{P_FIELD['entity_type']} eq {sap_client.odata_string(ENTITY_TYPE)} and "
                f"{_flag_is_set('active')} and {_flag_is_set('edit_customer')}"))
    fields = {}
    for row in rows:
        if has_gstin and row.get(P_FIELD["locked_by_gstin"]) in (True, FLAG_SET):
            continue
        key = row[P_FIELD["field_key"]]
        fields.setdefault(key, {"field_key": key, "field_label": row.get(P_FIELD["field_label"]) or key,
                                "section": row.get(P_FIELD["field_group"])})
    return fields


def _change_request_of(vendor):
    """What the customer asked for, for display: the fields (with labels) and whose queue it is waiting in."""
    request = update_requests.open_correction(vendor["vendor_id"])
    keys = (request or {}).get("changed_fields") or []
    try:
        master = _field_master(False)
    except sap_client.SapError:
        master = {}
    return {
        "fields": [{"field_key": key, "field_label": master.get(key, {}).get("field_label") or key} for key in keys],
        "with_role": "checker" if (request or {}).get("sap_status") == "FORWARDED" else "maker",
    }


def _group_emails(group_code, fallback):
    """The active members of an email group (T036-T037, maintained in SM30), else `fallback`."""
    return email_groups.group_emails(group_code, fallback)


def _send_change_request_email(vendor, group_code, labels):
    vendor_name = vendor.get("vendor_legal_name") or vendor.get("name") or vendor.get("email")
    request_id = f"VR-{vendor['vendor_id']}"
    subject = f"Customer asked to change details - {vendor_name}"
    if CHANGE_REQUESTED_TEMPLATE == "vendor_change_requested":
        params = {
            "vendor_name": vendor_name,
            "vendor_email": vendor.get("email"),
            "fields": labels,
            "requested_at": _now_ist_text(),
            "request_id": request_id,
            "review_url": FRONTEND_BASE_URL,
        }
    else:
        # The "registration submitted" template has no field list, so the request goes in its "submitted by" line.
        params = {
            "vendor_name": vendor_name,
            "submitted_by": f"{vendor_name} ({vendor.get('email')}) asked to change: {', '.join(labels)}",
            "submitted_at": _now_ist_text(),
            "request_id": request_id,
            "review_url": FRONTEND_BASE_URL,
        }
    for recipient in _group_emails(group_code, MAKER_EMAIL):
        shared_services._send_email(recipient, subject, CHANGE_REQUESTED_TEMPLATE, params)


@bp.get("/vendors/me/change-request/fields")
@auth.vendor_required(auth.STAGE_MAKER_REVIEW, auth.STAGE_CHECKER_REVIEW, auth.STAGE_AGREEMENT)
def change_request_fields():
    """The form fields a customer can ask to change."""
    try:
        customer = sap_customers.get(g.vendor["vendor_id"]) or {}
        fields = _field_master(bool(str(customer.get("gstin") or "").strip()))
    except sap_client.SapError as err:
        return _sap_error(err)
    return jsonify({"fields": list(fields.values())}), 200


@bp.post("/vendors/me/change-request")
@auth.vendor_required(auth.STAGE_MAKER_REVIEW, auth.STAGE_CHECKER_REVIEW)
@agreement_hold.write_guard
def request_changes():
    """The customer asks to change the ticked fields while their application is under review."""
    data = request.get_json(silent=True)
    requested = data.get("fields") if isinstance(data, dict) else None
    if not isinstance(requested, list) or not requested:
        return jsonify({"error": "Choose at least one field you want to change."}), 400
    keys = list(dict.fromkeys(str(key).strip() for key in requested if str(key).strip()))
    if not keys or len(keys) > MAX_REQUESTED_FIELDS:
        return jsonify({"error": f"Choose between 1 and {MAX_REQUESTED_FIELDS} fields."}), 400

    vendor_id = g.vendor["vendor_id"]
    try:
        customer = sap_customers.get(vendor_id) or {}
        master = _field_master(bool(str(customer.get("gstin") or "").strip()))
        unknown = [key for key in keys if key not in master]
        if unknown:
            return jsonify({"error": "One of the chosen fields cannot be changed this way.", "fields": unknown}), 400
        # SAP applies the request only from the state the customer is in: a reviewer acting at the same moment wins (409).
        update_requests.create_correction(vendor_id, keys, customer.get("email") or g.vendor.get("email"))
    except sap_client.SapError as err:
        if err.status == 409:
            return jsonify({"error": "Your application has just moved on, so the request was not sent. Please refresh."}), 409
        return _sap_error(err)

    _send_change_request_email({**customer, "vendor_id": vendor_id}, _ROLE_GROUP.get(g.vendor["stage"], "MAKER"), [master[key]["field_label"] for key in keys])
    return jsonify(onboarding._vendor_with_progress(vendor_id)), 200


@bp.post("/vendors/me/change-request/cancel")
@auth.vendor_required(auth.STAGE_CHANGE_REQUESTED)
@agreement_hold.write_guard
def cancel_change_request():
    """The customer withdraws the request: the application goes back to the queue it was in."""
    vendor_id = g.vendor["vendor_id"]
    try:
        changed = update_requests.cancel_correction(vendor_id)
    except sap_client.SapError as err:
        if err.status == 409:
            return jsonify({"error": "Your request has just been handled by our team. Please refresh."}), 409
        return _sap_error(err)
    if not changed:
        return jsonify({"error": "Your request has just been handled by our team. Please refresh."}), 409
    return jsonify(onboarding._vendor_with_progress(vendor_id)), 200


@bp.get("/vendors/me/update-requests/eligibility")
@auth.vendor_required(auth.STAGE_ACTIVE)
def eligibility():
    """Whether an active customer may change their details now: always, since the disbursement lock was removed (user decision, 2026-12-07); the
    answer keeps its shape. `locked_fields` are the details a request may never change."""
    return jsonify({"allowed": True, "reason": None, "locked_fields": list(update_requests.CHANGE_REQUEST_LOCKED_FIELDS)}), 200
