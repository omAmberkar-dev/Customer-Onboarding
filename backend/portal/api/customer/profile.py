"""Profile update requests by an active customer, reviewed by LAS's maker and checker.

The customer's record is read from SAP's T009 (sap_customers); the request is a T044 change request (update_requests). Nothing is stored
here. Moved out of app.py (2026-11-17 restructure); behaviour unchanged."""

from flask import Blueprint, g, jsonify, request

from portal.core import auth
from portal.integrations import las_mail, sap_client, shared_services, verification
from portal.services import agreement_hold, customer_readiness, demat, sap_customers, update_requests, vendors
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
    """The fields a customer may ask to change: the profile's, and the Demat details (T009 fields). The same request, review and audit as
    every other detail: Demat and Bank changes are rows of the one Change Requests list (2026-11-25)."""
    return [*PROFILE_FIELDS, *demat.FIELDS]


# Details a change request may not touch: update_requests.CHANGE_REQUEST_LOCKED_FIELDS (one list, edited there). The form greys them out
# and the server refuses a request that tries to change them anyway.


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
    details = data.get("details")
    if data.get("vendor_id") in (None, "") or not isinstance(details, dict):
        return jsonify({"error": "vendor_id and details are required"}), 400
    vendor_id = g.vendor["vendor_id"]

    try:
        vendor = sap_customers.get(vendor_id)
        if vendor is None:
            return jsonify({"error": "Customer not found"}), 404
        if vendor["stage"] != auth.STAGE_ACTIVE:
            return jsonify({"error": "Only active customers can request profile updates"}), 409

        if update_requests.get_open_request(vendor_id):
            return jsonify({"error": "You already have an update request awaiting review."}), 409

        # No lock after disbursement any more (user decision, 2026-12-07): a customer with a disbursed loan may raise a request too. The locked
        # FIELDS (update_requests.CHANGE_REQUEST_LOCKED_FIELDS) are still refused below. update_requests.disbursement_lock stays for the documents path.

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
        # Required / optional fields are onboarding's own rules (vendors._validate_vendor_values: a GSTIN is required of an Organization only, an
        # Aadhaar number of an Individual, ...); this route has no list of its own, so the two cannot drift apart.
        if validation_error:
            return jsonify({"error": validation_error}), 400

        changed = [f for f in requested if _norm(requested[f]) != _norm(vendor.get(f))]
        locked_fields = [f for f in changed if f in update_requests.CHANGE_REQUEST_LOCKED_FIELDS]
        if locked_fields:
            return jsonify({"error": "These details can't be changed: " + ", ".join(locked_fields)}), 400
        if not changed:
            return jsonify({"error": "No changes to submit."}), 400

        # A Bank or Demat detail the record has no value for yet is added through its own request (the Update Details drawer: Kind BANK or
        # DEMAT), never here: LAS lists each kind separately and does not de-duplicate, so one change must reach it as one request.
        for kind, fields in customer_readiness.FIELDS.items():
            keys = {key for key, _ in fields}
            if keys & set(changed) and customer_readiness._missing(vendor, kind):
                return jsonify({"error": f"Your {customer_readiness.TITLES[kind].lower()} are added from the {kind.title()} details prompt on the "
                                         f"{'Loans & Drawdown' if kind == 'bank' else 'loan application'} screen, not from Edit Details."}), 409

        # What was changed and can be verified (an Aadhaar, Udyam or bank account number, ...) must verify now, as it must on the form; what
        # was left alone is not checked again. Fails closed when the verification service is down.
        refused = verification.enforce_on_submit({**vendor, **requested}, only=verification.services_changed(changed))
        if refused:
            message, status = refused
            return jsonify({"error": message}), status

        old_values = {f: vendor.get(f) for f in changed}
        new_values = {f: requested[f] for f in changed}
        # The check and the create are one step per customer, so a double click or retry cannot land two requests.
        with update_requests.customer_lock(vendor_id):
            if update_requests.get_open_request(vendor_id):
                return jsonify({"error": "You already have an update request awaiting review."}), 409
            if update_requests.open_overlapping(vendor_id, changed):
                return jsonify({"error": "A request for one of these details is already with LAS. You can send another once it is decided."}), 409
            row = update_requests.create_request(vendor_id, old_values, new_values, changed, vendor.get("email"))
    except sap_client.SapError as err:
        return auth.error_response(err)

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
    if not request.args.get("vendor_id"):
        return jsonify({"error": "vendor_id is required"}), 400
    # The LAS users who reviewed it are internal: the customer sees the steps and their dates, not who took them.
    try:
        rows = [{k: v for k, v in row.items() if k not in ("maker_actor", "checker_actor")}
                for row in update_requests.list_requests(g.vendor["vendor_id"])]
    except sap_client.SapError as err:
        return auth.error_response(err)
    return jsonify(rows), 200


@bp.post("/vendors/approval")
def approve_vendor():
    # Approval belongs to the maker/checker app, which also creates the SAP vendor. Vendors now get their
    # credentials at signup, so this open endpoint (which used to issue a new password) is retired.
    return jsonify({"error": "Customer approval is done in the maker/checker app."}), 410
