"""Self-service signup and the onboarding form: signup, the customer's record and progress, the draft, the submit,
identity verification, email / PAN availability and email verification codes.

The customer's record is SAP's T009 (services/sap_customers.py). Every read and write here goes there: a write sends the ETag the
request read (If-Match), so a record changed meanwhile answers 409. The submit and the resubmit are SAP's own actions: they write the
round's snapshot (T041), move the customer's documents to submitted (T017) and write the event (T030) in the same step as the status
change. SAP has no transaction that spans the portal's several writes, so a submit is made of ordered steps: the values are saved first,
then the key individuals and the legal entity type, then the action. A failure part-way leaves the saved values in place and the
status unchanged, and the customer can simply submit again.

Moved out of app.py (2026-11-17 restructure); behaviour unchanged where SAP does not change it.
"""
import logging
import re
import time
from datetime import datetime, timezone
from urllib.parse import quote

from flask import Blueprint, g, jsonify, request

from portal.core import auth
from portal.integrations import email_otp, las_mail, sap_client, verification
from portal.integrations import shared_services
from portal.integrations.shared_services import _email_verification_request, _relay_email_verification, _send_registration_emails
from portal.api.customer import agreements, change_requests
from portal.api.customer.customer_readiness import vendor_pan
from portal.api.customer import documents as document_routes
from portal.api.onboarding import phone_verification
from portal.services import agreement_hold, application_history, demat, document_checklist, key_individuals, pan_registry, rejections
from portal.services import sap_customers, vendors, verification_cache
from portal.services.sap_documents import DOCUMENT_TYPES
from portal.services.vendors import (
    FRONTEND_BASE_URL, REQUIRED_FIELDS, SIGNUP_CREDENTIALS_TEMPLATE, SUPPORT_EMAIL, VENDOR_RESPONSE_FIELDS, clear_hidden_msme_fields,
    generate_password, iso_date, mandatory_document_types, pan_duplicate_check_enabled,
)

log = logging.getLogger(__name__)
bp = Blueprint("onboarding", __name__)


@bp.get("/vendors")
def get_vendors():
    # Vendor records are personal data and signup is now open to anyone, so vendors are no longer listed or
    # looked up publicly. The portal reads its own record from GET /vendors/me.
    return jsonify({"error": "Not available. Use GET /vendors/me."}), 404


# --- Self-service signup, onboarding form and progress ------------------------------------------------------
#
# Lifecycle (T009 PortalStatus, sap_customers.stage_for):  00 draft -> 01 maker review -> 05 checker review -> 02 approved (portal open)
#                                  ^                |
#                                  +---- 04 returned <-+   (maker or checker sends it back with the fields to correct)
# A customer signs up with a verified email and phone and is emailed credentials straight away. They log in, fill in the rest of the
# form (saved as a draft), and submit; maker and checker then review. A return puts the customer back in the form with the flagged
# fields marked; resubmitting starts the review again.

# Form fields a customer fills in during onboarding. The email is the login name and is fixed at signup.
ONBOARDING_FIELDS = [
    "vendor_legal_name", "contact_no", "vendor_type", "year_established", "currency",
    "msme_status", "udyam_number", "assigned_rm", "gstin", "pan", "aadhaar_no", "cin",
    "street", "city", "district", "region", "postal_code",
    "account_holder_name", "bank_name", "branch_name", "bank_account_no", "ifsc_code",
]
# An Individual's date of birth (T009 DateOfBirth).
BIRTH_DATE_FIELDS = ("date_of_birth",)
# Everything the form sends. The demat fields and the date of birth are T009 fields now (sap_customers.FIELD_MAP).
FORM_FIELDS = (*ONBOARDING_FIELDS, *demat.FIELDS, *BIRTH_DATE_FIELDS)
# What the browser may read of the customer's record (no SAP admin fields, no secrets).
RESPONSE_FIELDS = (*VENDOR_RESPONSE_FIELDS, *demat.FIELDS, *BIRTH_DATE_FIELDS, "stage", "legal_entity_type", "email_verified_at", "phone_verified_at")


def _demat_fields():
    """The demat fields the customer's record holds (T009). Kept as a function for the callers that asked for it."""
    return demat.FIELDS


def _birth_date_fields():
    """The date of birth field the customer's record holds (T009 DateOfBirth)."""
    return BIRTH_DATE_FIELDS


def demat_fallback(vendor_id):
    """Kept for callers: the demat values live on T009 now, so there is no fallback store and nothing is returned here."""
    return {}


def _utc_now_text():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _demat_payload(data):
    """The demat values present in `data`, normalised as T009 holds them ("" -> None)."""
    values = {}
    for field in demat.FIELDS:
        if field in data:
            value = data[field]
            value = demat.normalise(value) if isinstance(value, str) else value
            values[field] = value or None
    return values


def _legal_entity_in(data, vendor_id, vendor_type, draft, vendor=None):
    """The legal entity type the customer will have: (entity, provided, error). An Organization's is one of key_individuals.LEGAL_ENTITY_TYPES (any
    accepted spelling), kept as listed; an Individual has none. When the request does not carry it the one kept stays. It is required on submit
    only while vendors.REQUIRE_LEGAL_ENTITY_TYPE is on. It is not a vendor column: it is kept with the key individuals (key_individuals.save_entity).
    `vendor` is the customer's record when the caller has just read it."""
    try:
        kept = key_individuals.load_entity(vendor_id, vendor)
    except key_individuals.KeyIndividualsUnavailable:
        log.warning("The legal entity type of vendor %s could not be read; treated as not set", vendor_id)
        kept = ""
    provided = "legal_entity_type" in data
    given = str(data.get("legal_entity_type") or "").strip() if provided else kept
    entity = key_individuals.entity_type_of(given)
    if given and not entity:
        return kept, provided, "legal_entity_type is not a recognised value"
    if vendors.is_individual(vendor_type):
        entity = ""
    if not draft and vendors.is_organization(vendor_type) and not entity and vendors.REQUIRE_LEGAL_ENTITY_TYPE:
        return entity, provided, "Choose the legal entity type"
    return entity, provided, ""


EMAIL_PATTERN = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
PHONE_PATTERN = re.compile(r"^\+?[0-9][0-9 \-]{6,18}$")


def _key_individuals_view(vendor_id, vendor):
    """What the form needs of the key individuals: the people as saved (masked Aadhaar, panVerified), their role wording ({singular, plural}, or
    None when this customer has none), and what is still missing as sentences (the same list the submit guard reads)."""
    try:
        entity = "" if vendors.is_individual(vendor.get("vendor_type")) else key_individuals.load_entity(vendor_id, vendor)
        role = key_individuals.role_of(entity)
        rows = key_individuals.load(vendor_id) if role else []
    except key_individuals.KeyIndividualsUnavailable:
        log.exception("Could not read the key individuals of vendor %s", vendor_id)
        return {"legal_entity_type": "", "keyIndividuals": [], "keyIndividualRole": None, "keyIndividualRequirements": []}
    return {
        "legal_entity_type": entity,
        "keyIndividuals": key_individuals.to_api(rows),
        "keyIndividualRole": {"singular": role[0], "plural": role[1]} if role else None,
        "keyIndividualRequirements": key_individuals.requirements(entity, rows, vendor.get("source")),
    }


def _vendor_with_progress(vendor_id):
    """The customer's own record plus what the portal needs to show: lifecycle stage and any open return. None when SAP has no such customer.
    Raises sap_client.SapError when SAP cannot say (the route answers with it)."""
    row = sap_customers.get(vendor_id)
    if row is None:
        return None

    vendor = {name: row.get(name) for name in RESPONSE_FIELDS}
    vendor["created_at"] = row.get("registered_at")
    vendor["phone_verified"] = bool(row.get("phone_verified_at"))
    vendor.update(_key_individuals_view(vendor_id, row))
    vendor["stage"] = row["stage"]
    vendor["rejection"] = (
        rejections.get_open_rejection(vendor_id) if vendor["stage"] in (auth.STAGE_RETURNED, auth.STAGE_REJECTED) else None
    )
    # The returns already corrected and resubmitted (the open one is `rejection`); reviewer roles only, never names.
    try:
        vendor["correction_history"] = rejections.correction_history(vendor_id)
    except sap_client.SapError:
        log.exception("Could not read the correction history for vendor %s", vendor_id)
        vendor["correction_history"] = []
    vendor["change_request"] = change_requests._change_request_of(vendor) if vendor["stage"] == auth.STAGE_CHANGE_REQUESTED else None
    # The agreement LAS Central issued that awaits the customer's signature, if any (None when Central cannot be reached).
    vendor["agreement"] = agreements.open_agreement_summary(vendor_id, vendor["stage"])
    # On hold (no agreement in force) and the agreement's expiry, from the agreements Central reports as signed.
    vendor["agreement_hold"], vendor["agreement_expiry"] = agreement_hold.state_for(vendor_id, vendor.get("status"))
    return vendor


def _discard_signup(customer):
    """Undo a signup whose credentials e-mail could not be sent (the old rollback). The new T009 row is deleted with the ETag SAP returned for
    it. PROVISIONAL: assumes the T009 entity accepts DELETE for a customer who has not submitted anything yet."""
    vendor_id = customer.get("vendor_id")
    if not customer.get("etag"):
        log.error("SIGNUP_NOT_ROLLED_BACK vendor=%s: SAP returned no ETag", vendor_id)
        return
    try:
        sap_client.delete(sap_customers.SERVICE, sap_client.entity_path(sap_customers.ENTITY_SET, RequestID=str(vendor_id)), customer["etag"],
                          binding=sap_customers.BINDING)
    except sap_client.SapError as err:
        log.error("SIGNUP_NOT_ROLLED_BACK vendor=%s: %s %s", vendor_id, err.code, err.detail)


def _use_up_verifications(data, email, contact_no):
    """Use the e-mail and phone codes up now that the customer exists, so one verified code backs one sign-up. A refusal is logged only:
    the account is already made."""
    try:
        if email_otp.enabled() and str(data.get("verification_id") or "").strip():
            if not email_otp.consume(data.get("verification_id"), email):
                log.warning("SIGNUP_EMAIL_CODE_NOT_CONSUMED")
        if not phone_verification.consume_verification(data.get("phone_verification_id"), contact_no):
            log.warning("SIGNUP_PHONE_CODE_NOT_CONSUMED")
    except sap_client.SapError as err:
        log.warning("SIGNUP_CODES_NOT_CONSUMED: %s %s", err.code, err.detail)


@bp.post("/vendors/signup")
def signup_vendor():
    """Create a customer account from a verified email and a verified phone number, and email the login credentials."""
    data = request.get_json(silent=True) or {}
    email = str(data.get("email") or "").strip()
    contact_no = str(data.get("contact_no") or "").strip()

    if not EMAIL_PATTERN.match(email) or len(email) > 100:
        return jsonify({"error": "Enter a valid email address."}), 400
    if not PHONE_PATTERN.match(contact_no) or len(contact_no) > 20:
        return jsonify({"error": "Enter a valid phone number."}), 400

    # The email must have been verified for this very address.
    verification_error = shared_services._verified_email_error(data.get("verification_id"), email)
    if verification_error:
        return jsonify({"error": verification_error[0]}), verification_error[1]

    # ...and the phone number through the WhatsApp code, for exactly the number being registered.
    phone_error = phone_verification.verified_phone_error(data.get("phone_verification_id"), contact_no)
    if phone_error:
        return jsonify({"error": phone_error[0]}), phone_error[1]

    email_exists = {"error": "An account with this email already exists. Please sign in instead.", "code": "email_exists"}
    password, password_hash = generate_password()
    now = _utc_now_text()
    try:
        # A customer whose earlier application was rejected may apply again: sap_customers.by_email skips rejected rows, and SAP clears the old
        # row's password when it is rejected, so the new account is the only one this email can sign in to.
        if sap_customers.by_email(email) is not None:
            return jsonify(email_exists), 409
        customer = sap_customers.create(
            {"email": email, "contact_no": contact_no}, secrets={"password_hash": password_hash},
            verified={"email_verified_at": now, "phone_verified_at": now},
        )
    except sap_client.SapError as err:
        if err.code == "EMAIL_TAKEN":
            return jsonify(email_exists), 409
        return auth.error_response(err)

    # Send the credentials before the codes are used up: if the email cannot go out the account is undone, and the customer can try again.
    # Customer creation's email in LAS's template (2026-11-17, las_mail.account_created); the shared service's
    # vendor_account_onboarding template without SMTP.
    sent = shared_services._send_customer_email(email, las_mail.account_created(email, password, FRONTEND_BASE_URL, SUPPORT_EMAIL))
    if sent is None:
        sent = shared_services._send_email(
            email,
            "Your Customer Self Service Portal account is ready",
            SIGNUP_CREDENTIALS_TEMPLATE,
            {
                "vendor_name": "Customer",  # required by the older template; the dedicated one ignores it
                "username": email,
                "password": password,
                "login_url": FRONTEND_BASE_URL,
                "support_email": SUPPORT_EMAIL,
            },
        )
    if not sent:
        _discard_signup(customer)
        return jsonify({"error": "We couldn't send your login details. Please try again in a moment."}), 502
    _use_up_verifications(data, email, contact_no)

    return jsonify({"message": "Account created. Your login details have been emailed to you.", "vendor_id": customer["vendor_id"]}), 201


@bp.get("/vendors/me")
@auth.vendor_required()
def get_my_vendor():
    try:
        vendor = _vendor_with_progress(g.vendor["vendor_id"])
    except sap_client.SapError as err:
        return auth.error_response(err)
    if vendor is None:
        return jsonify({"error": "Customer not found"}), 404
    return jsonify(vendor), 200


def _onboarding_values(data):
    """The editable onboarding fields present in `data`, cleaned."""
    values = {}
    for field in FORM_FIELDS:
        if field not in data:
            continue
        value = data[field]
        values[field] = value.strip() if isinstance(value, str) else value
        if values[field] == "":
            values[field] = None
    # A registered MSME gives its Udyam number, any other status its CIN (every customer type, 2026-11-16): the other is dropped.
    if "msme_status" in values:
        clear_hidden_msme_fields(values, values["msme_status"])
    # The date of birth is kept as YYYY-MM-DD; one that is not a date is left as typed, for the validation to refuse.
    if values.get("date_of_birth") is not None and iso_date(values["date_of_birth"]):
        values["date_of_birth"] = iso_date(values["date_of_birth"])
    if isinstance(values.get("cin"), str):
        values["cin"] = values["cin"].upper()
    return values


def _save_onboarding(vendor_id, vendor_row, values):
    """Write `values` to the customer's T009 row, with the ETag `vendor_row` was read with (If-Match): a record changed since then answers
    409 (STALE_VERSION). `name` mirrors the legal name (the enterprise app and SAP read it). Raises sap_client.SapError."""
    if not values:
        return
    body = dict(values)
    if "vendor_legal_name" in body:
        body["name"] = body["vendor_legal_name"]
    sap_customers.patch(vendor_id, body, vendor_row["etag"])


KEY_INDIVIDUALS_UNAVAILABLE = "Key individuals can't be saved right now. Please try again later."


def _key_individuals_in(data, entity):
    """The key individuals the request carries, checked: (present, rows, error). `present` is False when the key is absent: the stored rows
    are then kept (an older client or a background sync cannot erase them). An entity type with none forces the list to empty."""
    if "keyIndividuals" not in data:
        return False, None, None
    if not key_individuals.has_key_individuals(entity):
        return True, [], None
    rows, error = key_individuals.validate(entity, data["keyIndividuals"])
    return True, rows, error


def _store_key_individuals(vendor_id, entity, entity_provided, data, present):
    """Keep the legal entity type and the request's key individuals (whole list; verified only from an attestation or the same PAN already
    verified). Switching to a type with none (or to an Individual) in a draft does NOT erase the rows: they are kept, unused, so switching
    back does not lose the people or their PAN verification (a switch is often a slip). Only the submit clears them."""
    if not (entity_provided or present):
        return  # nothing about the people in this request: nothing is read or written (the form's autosave stays as light as before)
    key_individuals.save_entity(vendor_id, entity)
    if key_individuals.has_key_individuals(entity):
        if present:
            key_individuals.save(vendor_id, entity, data["keyIndividuals"])


@bp.put("/vendors/me/draft")
@auth.vendor_required(auth.STAGE_DRAFT, auth.STAGE_RETURNED)
@agreement_hold.write_guard
def save_my_draft():
    """Save the onboarding form as it stands (partial is fine). Only the values sent are written."""
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify({"error": "Request body must be JSON"}), 400

    vendor_id = g.vendor["vendor_id"]
    try:
        before_row = sap_customers.get(vendor_id)
        if before_row is None:
            return jsonify({"error": "Customer not found"}), 404
        # A returned application takes only the fields LAS's return names (Required Changes); the rest of what was sent is ignored.
        if g.vendor["stage"] == auth.STAGE_RETURNED:
            data = rejections.restrict_to_open_return(vendor_id, data)
        values = _onboarding_values(data)
        # Drafts may be incomplete, so only the values actually provided are validated.
        provided = {field: value for field, value in values.items() if value is not None}
        validation_error = vendors._validate_vendor_values(provided, draft=True)
        entity, entity_provided, entity_error = _legal_entity_in(
            data, vendor_id, values.get("vendor_type", before_row.get("vendor_type")), draft=True, vendor=before_row)
        validation_error = validation_error or entity_error
        ki_present, _, ki_error = _key_individuals_in(data, entity)
        validation_error = validation_error or ki_error
        if validation_error:
            return jsonify({"error": validation_error}), 400
        # No duplicate-PAN check here: saving progress (and logging out) must always work, so the draft keeps exactly what was entered.
        # The PAN is checked again when the customer continues past the first step and when the application is submitted.

        _save_onboarding(vendor_id, before_row, values)
        _store_key_individuals(vendor_id, entity, entity_provided, data, ki_present)
        return jsonify(_vendor_with_progress(vendor_id)), 200
    except key_individuals.KeyIndividualsUnavailable:
        log.exception("Saving the key individuals of vendor %s failed", vendor_id)
        return jsonify({"error": KEY_INDIVIDUALS_UNAVAILABLE}), 503
    except sap_client.SapError as err:
        return auth.error_response(err)


def _entity_documents_error(vendor, people, documents):
    """What an Organization's legal entity type still needs, or None (2026-11-25, human): every document of the entity's own group
    (Partnership deed, Certificate of incorporation, ...; a sole proprietorship's registrations are optional) and each key individual's KYC kit (PAN card plus ID proof, address proof and
    signature, one document may cover several). Banking and the identity kit of an individual stay as they were (optional)."""
    result = document_checklist.checklist(vendor, people or [], documents)
    lines = [m for m, s in zip(result["missing"], result["missingSlots"])
             if s["kind"] in (document_checklist.BASE, document_checklist.KEY_INDIVIDUALS) and not s.get("optional")]
    if not lines:
        return None
    return "Attach the mandatory documents before submitting: " + "; ".join(lines) + "."


def _mandatory_documents_error(vendor_id, vendor_type, vendor=None, people=None):
    """Why the application cannot be submitted for its documents, or None: the mandatory types (mandatory_document_types) each
    need an uploaded file, and for an Organization with a legal entity type its entity and key individual documents
    (_entity_documents_error). When document storage cannot be read, nothing can be checked and the form's own check stands."""
    try:
        documents = document_routes.documents_for(vendor_id)
    except Exception:  # noqa: BLE001 - storage being unreachable must not stop the submit (the snapshot below says the same)
        log.exception("Could not list the documents of vendor %s to check the mandatory ones", vendor_id)
        return None
    if documents is None:
        return None
    uploaded = {document.get("type") for document in documents}
    missing = [DOCUMENT_TYPES[key][0] for key in mandatory_document_types(vendor_type, (vendor or {}).get("legal_entity_type")) if key not in uploaded]
    if not missing:
        if vendor and vendor.get("legal_entity_type") in document_checklist.CONFIG["entity_documents"] and vendors.is_organization(vendor_type):
            return _entity_documents_error(vendor, people, documents)
        return None
    names = [f"the {label}" for label in missing]
    listed = names[0] if len(names) == 1 else f"{', '.join(names[:-1])} and {names[-1]}"
    return f"Attach {listed} before submitting: {'they are' if len(names) > 1 else 'it is'} mandatory."


def _lap(vendor_id, clock, step):
    """Log how long the step that just ended took (since the last lap) and start the next one: where a slow submit spends its time."""
    now = time.monotonic()
    log.info("SUBMIT_TIMING vendor=%s step=%s %.1fs", vendor_id, step, now - clock[0])
    clock[0] = now


@bp.post("/vendors/me/submit")
@auth.vendor_required(auth.STAGE_DRAFT, auth.STAGE_RETURNED)
@agreement_hold.write_guard
def submit_my_application():
    """Submit (or resubmit after a return) the application to the maker. Review then runs as for any new customer."""
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify({"error": "Request body must be JSON"}), 400

    vendor_id = g.vendor["vendor_id"]
    returned = g.vendor["stage"] == auth.STAGE_RETURNED
    clock = [time.monotonic()]
    try:
        before = sap_customers.get(vendor_id)
        if before is None:
            return jsonify({"error": "Customer not found"}), 404
        details = data.get("details") or {}
        # A resubmission carries only the corrections LAS asked for (its Required Changes); every other field keeps what was submitted.
        open_round = None
        if returned:
            open_round = rejections.get_open_rejection(vendor_id)
            details = rejections.restrict_to_open_return(vendor_id, details, open_round)
            # The key individuals are not part of a return that names fields; a whole-application return may change them.
            if not (open_round or {}).get("whole_application"):
                data = {key: value for key, value in data.items() if key != "keyIndividuals"}
        values = _onboarding_values(details)
        # The field the (final) MSME status does not call for is dropped even when the status itself was not resent.
        values.update(clear_hidden_msme_fields({}, values.get("msme_status", before.get("msme_status"))))
        final = {**{field: before.get(field) for field in FORM_FIELDS}, **values}
        final["email"] = before["email"]
        # The date of birth as saved, or as the form sends it: checked either way.
        if "date_of_birth" not in values:
            final["date_of_birth"] = iso_date(before.get("date_of_birth")) or None

        # The PAN is not required of an Organization whose legal entity type is Other (a given one is still checked).
        pan_free = vendors.pan_optional(final.get("vendor_type"), _legal_entity_in(details, vendor_id, final.get("vendor_type"), draft=True)[0])
        missing = [field for field in REQUIRED_FIELDS if not (field == "pan" and pan_free) and not str(final.get(field) or "").strip()]
        if missing:
            return jsonify({"error": f"Missing required field(s): {', '.join(missing)}", "fields": missing}), 400
        validation_error = vendors._validate_vendor_values({k: v for k, v in final.items() if v is not None and not (k == "pan" and pan_free and not str(v).strip())})
        # The legal entity type and the key individuals (partners, directors, co-parceners, trustees): what the submit sends, else what is kept.
        entity, entity_provided, entity_error = _legal_entity_in(details, vendor_id, final.get("vendor_type"), draft=False, vendor=before)
        validation_error = validation_error or entity_error
        ki_source = details if "keyIndividuals" in details else data
        ki_present, ki_rows, ki_error = _key_individuals_in(ki_source, entity)
        validation_error = validation_error or ki_error
        if validation_error:
            return jsonify({"error": validation_error}), 400
        people = None
        if key_individuals.has_key_individuals(entity):
            stored_people = key_individuals.load(vendor_id)
            people = key_individuals.merge_with_stored(ki_rows, stored_people) if ki_present else stored_people
            missing_people = key_individuals.requirements(entity, people, before.get("source"))
            if missing_people:
                return jsonify({"error": "Complete the " + key_individuals.role_of(entity)[1].lower() + ": " + "; ".join(missing_people) + ".",
                                "field": "keyIndividuals", "missing": missing_people}), 400
        _lap(vendor_id, clock, "read and validate")
        # The same PAN must not already be an existing customer's (pan_registry: T009 itself). Unchecked is refused. A blank PAN (Organization of type Other) is not checked.
        try:
            pan_taken = pan_duplicate_check_enabled() and bool(str(final.get("pan") or "").strip()) and pan_registry.taken(final.get("pan"), vendor_id)
        except pan_registry.PanCheckUnavailable:
            return jsonify({"error": pan_registry.UNAVAILABLE, "code": "PAN_CHECK_UNAVAILABLE"}), 503
        if pan_taken:
            return jsonify({"error": pan_registry.TAKEN, "code": "PAN_TAKEN"}), 409
        _lap(vendor_id, clock, "pan duplicate check")
        # The real guarantee behind the form's Verify buttons: PAN (and GSTIN / Aadhaar when given) must verify now.
        verification_error = verification.enforce_on_submit(final)
        _lap(vendor_id, clock, "verification service")
        if verification_error:
            return jsonify({"error": verification_error[0]}), verification_error[1]
        # The mandatory supporting documents (the PAN card, and an Individual's Aadhaar card) must be uploaded.
        documents_error = _mandatory_documents_error(vendor_id, final.get("vendor_type"), {**final, "legal_entity_type": entity}, people)
        if documents_error:
            return jsonify({"error": documents_error, "field": "documents"}), 400

        _lap(vendor_id, clock, "mandatory documents check")
        # Step 1: the values, with the ETag this request read (a second submit meanwhile answers 409 from SAP).
        _save_onboarding(vendor_id, before, values)
        _lap(vendor_id, clock, "save values (T009)")
        # Step 2: the key individuals and the legal entity type.
        if entity_provided:
            key_individuals.save_entity(vendor_id, entity)
        if people is not None and ki_present:
            key_individuals.replace(vendor_id, people)
        elif entity_provided and not key_individuals.has_key_individuals(entity):
            key_individuals.replace(vendor_id, [])
        _lap(vendor_id, clock, "key individuals (T023)")
        # A flagged field the customer checked and kept as it was (the return may have been about a document, or the value was right) is
        # confirmed here: SAP's resubmit refuses while a flagged item is neither fixed nor confirmed.
        confirmed = data.get("confirmed_fields")
        if isinstance(confirmed, list):
            rejections.confirm_unchanged(vendor_id, [str(key) for key in confirmed])
        # Fallback for a return LAS sends as one item per field: whatever the customer did not edit counts as kept (rejections.CONFIRM_UNTOUCHED_AT_RESUBMIT).
        if returned and rejections.CONFIRM_UNTOUCHED_AT_RESUBMIT:
            rejections.confirm_all_open(vendor_id)

        _lap(vendor_id, clock, "confirm flagged items")
        # Step 3: what was submitted in this round (T041 is written by SAP from these texts), then the status action.
        try:
            documents = document_routes.documents_for(vendor_id)
        except Exception:  # noqa: BLE001 - storage being unreachable must not stop the submit; the record says the list is unknown
            log.exception("Could not list the documents of vendor %s for the submission record", vendor_id)
            documents = None
        submitted = {field: final.get(field) for field in ("email", *FORM_FIELDS)}
        submitted["legal_entity_type"] = entity
        submitted["key_individuals"] = key_individuals.to_api(people or [])
        details_json, documents_json = application_history.snapshot(submitted, documents)
        _lap(vendor_id, clock, "list documents and build snapshot")
        current = sap_customers.get(vendor_id)  # the ETag after the writes above
        if current is None:
            return jsonify({"error": "Customer not found"}), 404
        action = sap_customers.resubmit if returned else sap_customers.submit
        action(vendor_id, current.get("etag"), details_json=details_json, documents_json=documents_json,
               gstin_at_submit=final.get("gstin") or "")
        _lap(vendor_id, clock, "SAP submit/resubmit action")
        vendor = _vendor_with_progress(vendor_id)
        _lap(vendor_id, clock, "read the customer back")
    except application_history.PayloadTooLarge as err:
        return jsonify({"error": str(err)}), 413
    except key_individuals.KeyIndividualsUnavailable:
        log.exception("Saving the key individuals of vendor %s failed", vendor_id)
        return jsonify({"error": KEY_INDIVIDUALS_UNAVAILABLE}), 503
    except sap_client.SapError as err:
        if err.code == "INVALID_TRANSITION":
            return jsonify({"error": "Your application was already submitted. Refresh to see where it stands."}), 409
        if err.code == "ROUND_CLOSED":
            return jsonify({"error": "This return is already closed. Refresh to see where your application stands."}), 409
        if err.code == "UNANSWERED_ITEMS":
            return jsonify({"error": "Answer every item the reviewer flagged before you resubmit.", "code": "UNANSWERED_ITEMS"}), 409
        return auth.error_response(err)

    _send_registration_emails(
        vendor_id,
        vendor.get("vendor_legal_name") or vendor.get("name"),
        vendor["email"],
        resubmission=(vendor.get("submission_round") or 0) > 1,
    )
    _lap(vendor_id, clock, "emails")
    return jsonify(vendor), 200


@bp.get("/vendors/verify")
@auth.vendor_required(auth.STAGE_DRAFT, auth.STAGE_RETURNED, auth.STAGE_ACTIVE)
def verification_services():
    """{"services": [...]}: what the onboarding form, and an active customer's Edit details, can verify right now. An optional service (Udyam) is listed only once its
    URL is in verification_endpoints.json, so the form neither shows its Verify button nor waits on it before then."""
    return jsonify({"services": [s.lower() for s in verification.available_services()]}), 200


@bp.post("/vendors/verify/<service>")
@auth.vendor_required(auth.STAGE_DRAFT, auth.STAGE_RETURNED, auth.STAGE_ACTIVE)
@agreement_hold.write_guard
def verify_identity(service):
    """Verify a PAN, GSTIN, Aadhaar number, Udyam number, bank account number or Demat ID for the onboarding form
    (pan, gstin, aadhaar, udyam, bank, demat).

    Body: {"value": "...", "pan": "...", "gstin": "...", "date_of_birth": "..."}; pan / gstin are the other tax ids in the form,
    used to check the PAN belongs to the GSTIN; an Aadhaar check is told whether date_of_birth matches its record
    (birth_date_match), never the recorded date; a bank account is told the form's ifsc, account_holder_name and pan, a Udyam
    number the form's pan, so a record that is someone else's does not verify. The raw verification response is never returned.
    """
    service = service.upper()
    if service != "DEMAT" and service not in verification.SERVICES:
        return jsonify({"error": "Unknown verification service"}), 404
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify({"error": "Request body must be JSON"}), 400
    vendor_id = g.vendor.get("vendor_id")
    if service == "DEMAT":
        # Kept in SAP like the other checks: a Demat ID this customer already verified is not looked up again.
        demat_id = demat.normalise(data.get("value"))
        kept = verification_cache.recall(vendor_id, "DEMAT", demat_id)
        if kept is not None:
            return jsonify(kept), 200
        if data.get("cached_only"):
            return jsonify({"verified": False, "message": "", "cached": False}), 200
        body, status = demat.verify_for_form(data.get("value"))
        verification_cache.remember(vendor_id, "DEMAT", demat_id, body)
    else:
        extra = {"date_of_birth": data.get("date_of_birth")} if service == "AADHAAR" and data.get("date_of_birth") else {}
        if service == "BANK":
            # Without the IFSC and holder name the account is only looked up: its own details come back in "fill", and only when the
            # record carries this customer's PAN. That PAN is read from their SAP record here, never taken from the browser.
            extra = {"ifsc": data.get("ifsc"), "holder_name": data.get("account_holder_name"), "lookup": True}
        # A key individual's PAN (the form names the input with `field_key`, one per person row): the answer carries a signed attestation
        # the form sends back with the person's row (the server then marks the PAN verified itself), and the registered name / mobile to
        # prefill. Nothing else of the provider's record leaves the server.
        person = service == "PAN" and str(data.get("field_key") or "").strip() != ""
        if person:
            extra = {"with_prefill": True}
        # Already verified by this customer: answered from SAP (T088), not the provider. A reloaded form asks with `cached_only` and gets
        # "not verified" when there is nothing kept, so the provider is only called when the customer presses Verify.
        context = {"gstin": data.get("gstin"), "pan": data.get("pan"), "date_of_birth": data.get("date_of_birth"),
                   "ifsc": data.get("ifsc"), "holder_name": data.get("account_holder_name")}
        if not person:
            normalised = verification.normalise(service, data.get("value"))
            context = {**context, "gstin": verification.normalise("GSTIN", data.get("gstin")), "pan": verification.normalise("PAN", data.get("pan"))}
            kept = verification_cache.recall(vendor_id, service, normalised, context)
            if kept is not None:
                return jsonify(kept), 200
            if data.get("cached_only"):
                return jsonify({"verified": False, "message": "", "cached": False}), 200
        pan = vendor_pan(vendor_id) if service == "BANK" else data.get("pan")
        body, status = verification.verify_for_form(service, data.get("value"), pan=pan, gstin=data.get("gstin"), **extra)
        if not person and body.get("verified"):
            verification_cache.remember(vendor_id, service, normalised, {key: item for key, item in body.items() if key != "_data"}, context)
        if person and body.get("verified"):
            body["attestation"] = key_individuals.issue_attestation(
                key_individuals.CHECK_PAN, verification.normalise("PAN", data.get("value")), "verified", str(data.get("field_key"))[:40])
        body.pop("_data", None)
    return jsonify(body), status


@bp.post("/vendors")
def create_vendor():
    # Replaced by POST /vendors/signup + the onboarding form (PUT /vendors/me/draft, POST /vendors/me/submit).
    return jsonify({"error": "Customer requests now start with signup. Use POST /vendors/signup."}), 410


@bp.post("/vendors/check-email")
def check_vendor_email():
    data = request.get_json(silent=True) or {}

    email = data.get("email")
    if not isinstance(email, str) or not email.strip():
        return jsonify({"error": "email is required"}), 400

    normalized_email = email.strip().lower()
    try:
        found = sap_customers.by_email(normalized_email)
    except sap_client.SapError as err:
        return auth.error_response(err)

    if found:
        return jsonify({"message": "Email exists", "code": 200, "exists": True, "data": []}), 200
    return jsonify({"message": "Email not found", "code": 200, "exists": False, "data": []}), 200


@bp.post("/vendors/email-verification/send")
def send_email_verification():
    data = request.get_json(silent=True) or {}
    email = data.get("email")
    if not isinstance(email, str) or not email.strip():
        return jsonify({"success": False, "message": "email is required"}), 400

    payload = {"email": email.strip()}
    if isinstance(data.get("recipient_name"), str) and data["recipient_name"].strip():
        payload["recipient_name"] = data["recipient_name"].strip()
    return _relay_email_verification(_email_verification_request("POST", "/send", json=payload))


@bp.post("/vendors/email-verification/verify-otp")
def verify_email_otp():
    data = request.get_json(silent=True) or {}
    verification_id = data.get("verification_id")
    otp = data.get("otp")
    if not isinstance(verification_id, str) or not verification_id.strip() or not isinstance(otp, str):
        return jsonify({"success": False, "message": "verification_id and otp are required"}), 400

    return _relay_email_verification(
        _email_verification_request("POST", "/verify-otp", json={"verification_id": verification_id.strip(), "otp": otp.strip()})
    )


@bp.get("/vendors/email-verification/<verification_id>/status")
def email_verification_status(verification_id):
    return _relay_email_verification(_email_verification_request("GET", f"/{quote(verification_id, safe='')}/status"))


@bp.post("/vendors/check-pan")
def check_vendor_pan():
    """Whether the PAN is already a customer's, among SAP's customers (pan_registry, on by default). The form lets the customer go on only on
    {"exists": false}; SAP not answering is a 503, so an unchecked PAN never passes as free for a signed-in customer. SAP is asked only for a
    signed-in customer (the onboarding form): an anonymous caller gets the answer without a lookup, and the submit checks the PAN again."""
    data = request.get_json(silent=True) or {}

    pan = data.get("pan")
    if not isinstance(pan, str) or not pan.strip():
        return jsonify({"error": "pan is required"}), 400

    normalized_pan = pan.strip().upper()
    own_id = auth.current_vendor_id()
    taken = {"message": "PAN exists", "code": 200, "exists": True, "data": []}
    free = {"message": "PAN not found", "code": 200, "exists": False, "data": []}

    if own_id is not None and pan_duplicate_check_enabled() and pan_registry.PAN_PATTERN.match(normalized_pan):
        try:
            if pan_registry.taken(normalized_pan, own_id):
                return jsonify(taken), 200
        except pan_registry.PanCheckUnavailable:
            return jsonify({"error": pan_registry.UNAVAILABLE, "code": "PAN_CHECK_UNAVAILABLE"}), 503

    return jsonify(free), 200
