"""Profile update requests by an active customer, reviewed by LAS's maker and checker.

Moved out of app.py (2026-11-17 restructure); behaviour unchanged."""

from flask import Blueprint, jsonify, request
from mysql.connector import Error as MySQLError

from portal.core import auth
from portal.core.db import error_response, get_connection
from portal.services import agreement_hold, update_requests
from portal.api.las import change_requests_review
from portal.integrations import las_mail, shared_services, verification
from portal.services import demat, vendors
from portal.api.onboarding import onboarding
from portal.integrations.shared_services import _now_ist_text
from portal.services.vendors import FRONTEND_BASE_URL, MAKER_EMAIL, REVIEW_DAYS, SUPPORT_EMAIL, clear_hidden_msme_fields

bp = Blueprint("profile", __name__)


# Profile fields a vendor may ask to change. Email is the login name, so it is not editable here.
PROFILE_FIELDS = [
    "vendor_legal_name", "contact_no", "vendor_type", "year_established", "currency",
    "msme_status", "udyam_number", "gstin", "pan", "aadhaar_no", "cin",
    "street", "city", "district", "region", "postal_code",
    "account_holder_name", "bank_name", "branch_name", "bank_account_no", "ifsc_code",
]


def _requestable():
    """The fields a customer may ask to change: the profile's, and the Demat details when this database holds them (demat_account.sql). The same
    request, review and audit as every other detail: Demat and Bank changes are rows of the one Change Requests list (2026-11-25)."""
    return [*PROFILE_FIELDS, *onboarding._demat_fields()]


# Details that come from the GSTIN / PAN registration and are therefore fixed once set: the portal greys
# them out, and the server refuses a request that tries to change them anyway.
LOCKED_PROFILE_FIELDS = ["gstin", "pan", "vendor_legal_name", "street", "region", "postal_code"]


def _norm(value):
    return "" if value is None else str(value).strip()


@bp.patch("/vendors")
def update_vendor():
    # Profile changes must go through the review flow (POST /vendors/update-requests).
    return jsonify({"error": "Customer details can no longer be changed directly. Submit an update request instead."}), 403


@bp.post("/vendors/update-requests")
@auth.vendor_required(auth.STAGE_ACTIVE)
@agreement_hold.write_guard
def create_update_request():
    data = request.get_json(silent=True) or {}
    vendor_id = data.get("vendor_id")
    details = data.get("details")
    if vendor_id is None or not isinstance(details, dict):
        return jsonify({"error": "vendor_id and details are required"}), 400

    conn = cursor = None
    try:
        conn = get_connection()
        cursor = conn.cursor(dictionary=True)
        cursor.execute("SELECT * FROM vendor WHERE vendor_id = %s", (vendor_id,))
        vendor = cursor.fetchone()
    except MySQLError as err:
        return error_response(err)
    finally:
        if cursor is not None:
            cursor.close()
        if conn is not None:
            conn.close()

    if vendor is None:
        return jsonify({"error": "Customer not found"}), 404
    if auth.stage_for(vendor.get("status")) != auth.STAGE_ACTIVE:
        return jsonify({"error": "Only active customers can request profile updates"}), 409

    if update_requests.get_open_request(vendor_id):
        return jsonify({"error": "You already have an update request awaiting review."}), 409

    # Details may change only before disbursement; when LAS cannot confirm that, not now (change_requests_review.py).
    locked, reason = change_requests_review.disbursement_lock(vendor_id)
    if locked:
        return jsonify({"error": reason, "code": "details_locked"}), 409

    requested = {field: details[field] for field in _requestable() if field in details}
    # Demat values are kept without spaces and in capitals (as saved at onboarding), so an unchanged one is not read as changed.
    for field in demat.FIELDS:
        if field in requested and isinstance(requested[field], str):
            requested[field] = demat.normalise(requested[field]) or None
    # A changed MSME status drops the field it no longer calls for: a registered MSME its CIN, any other status its Udyam number
    # (every customer type, 2026-11-16). An unchanged status leaves the stored values alone, so an edit elsewhere never quietly
    # removes an older record's CIN or Udyam number.
    if "msme_status" in requested and _norm(requested["msme_status"]) != _norm(vendor.get("msme_status")):
        clear_hidden_msme_fields(requested, requested["msme_status"])
    validation_error = vendors._validate_vendor_values(requested, vendor) or demat.validation_error(
        {**{f: vendor.get(f) for f in demat.FIELDS}, **{f: requested[f] for f in demat.FIELDS if f in requested}})
    if validation_error:
        return jsonify({"error": validation_error}), 400

    if not _norm(requested.get("gstin", vendor.get("gstin"))):
        return jsonify({"error": "GSTIN is required"}), 400

    changed = [f for f in requested if _norm(requested[f]) != _norm(vendor.get(f))]
    locked = [f for f in changed if f in LOCKED_PROFILE_FIELDS and _norm(vendor.get(f))]
    if locked:
        return jsonify({"error": "These details can't be changed: " + ", ".join(locked)}), 400
    if not changed:
        return jsonify({"error": "No changes to submit."}), 400

    # What was changed and can be verified (an Aadhaar, Udyam or bank account number, ...) must verify now, as it must on the form; what
    # was left alone is not checked again. Fails closed when the verification service is down.
    refused = verification.enforce_on_submit({**vendor, **requested}, only=verification.services_changed(changed))
    if refused:
        message, status = refused
        return jsonify({"error": message}), status

    old_values = {f: vendor.get(f) for f in changed}
    new_values = {f: requested[f] for f in changed}
    row = update_requests.create_request(vendor_id, old_values, new_values, changed, vendor.get("email"))

    # Same acknowledgement + "awaiting review" emails a new registration triggers, reused until
    # dedicated update-request templates exist. shared_services._send_email never raises.
    if vendor.get("email"):
        vendor_name = vendor.get("vendor_legal_name") or vendor.get("name")
        request_ref = f"UR-{row['request_id']}"
        # The customer's acknowledgement in LAS's template (2026-11-17); the shared service's without SMTP.
        if shared_services._send_customer_email(
                vendor["email"], las_mail.request_received(vendor_name, request_ref, REVIEW_DAYS, SUPPORT_EMAIL, "update")) is None:
            shared_services._send_email(
                vendor["email"],
                "We've received your update request",
                "vendor_registration_received",
                {"vendor_name": vendor_name, "review_days": REVIEW_DAYS, "request_id": request_ref, "support_email": SUPPORT_EMAIL},
            )
        shared_services._send_email(
            MAKER_EMAIL,
            f"Customer update request awaiting review - {vendor_name}",
            "vendor_registration_submitted",
            {
                "vendor_name": vendor_name,
                "submitted_by": f"{vendor_name} ({vendor['email']})",
                "submitted_at": _now_ist_text(),
                "request_id": request_ref,
                "review_url": FRONTEND_BASE_URL,
            },
        )
    return jsonify(row), 201


@bp.get("/vendors/update-requests")
@auth.vendor_required(auth.STAGE_ACTIVE)
def list_update_requests():
    vendor_id = request.args.get("vendor_id")
    if not vendor_id:
        return jsonify({"error": "vendor_id is required"}), 400
    # The LAS users who reviewed it are internal: the customer sees the steps and their dates, not who took them.
    rows = [{k: v for k, v in row.items() if k not in ("maker_actor", "checker_actor")} for row in update_requests.list_requests(int(vendor_id))]
    return jsonify(rows), 200


@bp.post("/vendors/approval")
def approve_vendor():
    # Approval belongs to the maker/checker app, which also creates the SAP vendor. Vendors now get their
    # credentials at signup, so this open endpoint (which used to issue a new password) is retired.
    return jsonify({"error": "Customer approval is done in the maker/checker app."}), 410
