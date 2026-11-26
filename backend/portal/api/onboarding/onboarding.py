"""Self-service signup and the onboarding form: signup, the customer's record and progress, the draft, the submit,
identity verification, email / PAN availability and email verification codes.

Moved out of app.py (2026-11-17 restructure); behaviour unchanged."""
import logging
import json
import re
from urllib.parse import quote

from flask import Blueprint, g, jsonify, request
from mysql.connector import Error as MySQLError

from portal.core import auth
from portal.core.db import error_response, get_connection
from portal.integrations import verification
from portal.services import agreement_hold, application_history, demat, document_checklist, key_individuals, rejections
from portal.api.customer import agreements
from portal.api.customer import change_requests
from portal.api.customer import documents as document_routes
from portal.api.onboarding import phone_verification
from portal.api.customer import profile
from portal.integrations import shared_services
from portal.services import pan_registry, vendors
from portal.integrations.shared_services import _email_verification_request, _relay_email_verification, _send_registration_emails
from portal.integrations import las_mail
from portal.services.vendors import EMAIL_HELD_SQL, FRONTEND_BASE_URL, PAN_CLAIMED_SQL, REQUIRED_FIELDS, SIGNUP_CREDENTIALS_TEMPLATE, SOURCE_SELF_SERVICE, STATUS_PENDING, STATUS_REGISTERED, SUPPORT_EMAIL, VENDOR_RESPONSE_FIELDS, _serialize_row, clear_hidden_msme_fields, generate_password, iso_date, mandatory_document_types, pan_duplicate_check_enabled

log = logging.getLogger(__name__)
bp = Blueprint("onboarding", __name__)


@bp.get("/vendors")
def get_vendors():
    # Vendor records are personal data and signup is now open to anyone, so vendors are no longer listed or
    # looked up publicly. The portal reads its own record from GET /vendors/me.
    return jsonify({"error": "Not available. Use GET /vendors/me."}), 404


# --- Self-service signup, onboarding form and progress ------------------------------------------------------
#
# Lifecycle (vendor.status):  registered -> Pending (maker) -> 01 (checker) -> 02 -> active
#                                  ^                |
#                                  +---- returned <-+   (maker or checker sends it back with reasons)
# A vendor signs up with a verified email + phone and is emailed credentials straight away. They log in, fill
# in the rest of the form (saved as a draft), and submit; maker and checker then review exactly as for any
# new vendor. A return puts the vendor back in the form with the flagged fields highlighted; resubmitting
# starts the maker -> checker review again.

# Form fields a vendor fills in during onboarding. The email is the login name and is fixed at signup.
ONBOARDING_FIELDS = [
    "vendor_legal_name", "contact_no", "vendor_type", "year_established", "currency",
    "msme_status", "udyam_number", "assigned_rm", "gstin", "pan", "aadhaar_no", "cin",
    "street", "city", "district", "region", "postal_code",
    "account_holder_name", "bank_name", "branch_name", "bank_account_no", "ifsc_code",
]
_demat_columns = None
# An Individual's date of birth (date_of_birth.sql). Worked out with the demat columns, from the same read of the vendor table.
BIRTH_DATE_FIELDS = ("date_of_birth",)
_birth_date_columns = ()


def _demat_fields():
    """The demat columns, or () while the vendor table does not have them (demat_account.sql not run on this database).

    Lets the portal run against a database without them: the demat values are then neither read nor saved. A found result
    is kept for the life of the process, so restart the backend after running the migration.
    """
    global _demat_columns, _birth_date_columns
    if _demat_columns is None:
        conn = get_connection()
        try:
            cursor = conn.cursor()
            cursor.execute("SELECT * FROM vendor LIMIT 0")
            cursor.fetchall()
            columns = {column[0] for column in cursor.description}
            _demat_columns = demat.FIELDS if columns.issuperset(demat.FIELDS) else ()
            _birth_date_columns = BIRTH_DATE_FIELDS if columns.issuperset(BIRTH_DATE_FIELDS) else ()
        finally:
            conn.close()
    return _demat_columns


def _birth_date_fields():
    """("date_of_birth",), or () while the vendor table does not have it (date_of_birth.sql not run on this database).

    Without it the date of birth is neither read nor saved, but the submit still checks the one the form sends (an Individual's
    is required, at least MIN_AGE years old and matching the Aadhaar record). Restart the backend after running the migration."""
    _demat_fields()
    return _birth_date_columns


def _legal_entity_in(data, vendor_id, vendor_type, draft):
    """The legal entity type the customer will have: (entity, provided, error). An Organization's is one of key_individuals.LEGAL_ENTITY_TYPES (any
    accepted spelling), kept as listed; an Individual has none. When the request does not carry it the one kept stays. It is required on submit
    only while vendors.REQUIRE_LEGAL_ENTITY_TYPE is on. It is not a vendor column: it is kept with the key individuals (key_individuals.save_entity)."""
    try:
        kept = key_individuals.load_entity(vendor_id)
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


# While the vendor table has no demat columns (demat_account.sql not run), the demat values the customer sends are kept as
# audit_log rows instead (user, 2026-11-16: "pass them through the API; SAP has the fields"), and read back from there for the
# customer's form and for LAS (las_integration). Once the columns exist they are used and these rows are no longer written.
DEMAT_FALLBACK_ACTION = "demat_details_saved"


def _demat_payload(data):
    """The demat values present in `data`, normalised as the columns would hold them ("" → None)."""
    values = {}
    for field in demat.FIELDS:
        if field in data:
            value = data[field]
            value = demat.normalise(value) if isinstance(value, str) else value
            values[field] = value or None
    return values


def _save_demat_fallback(vendor_id, values, cursor=None):
    """Keep `values` in audit_log when the vendor table cannot hold them. With `cursor`, inside the caller's transaction."""
    if not values or _demat_fields():
        return
    if cursor is not None:
        application_history.audit(cursor, vendor_id, DEMAT_FALLBACK_ACTION, "vendor", None, values)
        return
    conn = get_connection()
    try:
        own = conn.cursor()
        application_history.audit(own, vendor_id, DEMAT_FALLBACK_ACTION, "vendor", None, values)
        conn.commit()
        own.close()
    finally:
        conn.close()


def demat_fallback(vendor_id):
    """The demat values kept in audit_log for the vendor, later rows over earlier ones; {} when there are none, when the vendor
    table has the columns (they are the record then), or when audit_log cannot be read (logged)."""
    if _demat_fields():
        return {}
    conn = cursor = None
    values = {}
    try:
        conn = get_connection()
        cursor = conn.cursor()
        cursor.execute(
            "SELECT after_value FROM audit_log WHERE entity_type = 'vendor' AND entity_id = %s AND action = %s ORDER BY id",
            (str(vendor_id), DEMAT_FALLBACK_ACTION),
        )
        for (after,) in cursor.fetchall():
            row = json.loads(after) if isinstance(after, (str, bytes, bytearray)) else after
            if isinstance(row, dict):
                values.update({field: row[field] for field in demat.FIELDS if field in row})
    except (MySQLError, ValueError) as err:
        log.warning("DEMAT_FALLBACK_UNREADABLE vendor=%s: %s", vendor_id, err)
        return {}
    finally:
        if cursor is not None:
            cursor.close()
        if conn is not None:
            conn.close()
    return values


EMAIL_PATTERN = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
PHONE_PATTERN = re.compile(r"^\+?[0-9][0-9 \-]{6,18}$")


def _key_individuals_view(vendor_id, vendor):
    """What the form needs of the key individuals: the people as saved (masked Aadhaar, panVerified), their role wording ({singular, plural}, or
    None when this customer has none), and what is still missing as sentences (the same list the submit guard reads)."""
    try:
        entity = "" if vendors.is_individual(vendor.get("vendor_type")) else key_individuals.load_entity(vendor_id)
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
    """The vendor's own record plus what the portal needs to show: lifecycle stage and any open return."""
    conn = cursor = None
    try:
        conn = get_connection()
        cursor = conn.cursor(dictionary=True)
        cursor.execute(
            f"SELECT {', '.join([*VENDOR_RESPONSE_FIELDS, *_demat_fields(), *_birth_date_fields()])} FROM vendor WHERE vendor_id = %s LIMIT 1", (vendor_id,)
        )
        row = cursor.fetchone()
    finally:
        if cursor is not None:
            cursor.close()
        if conn is not None:
            conn.close()
    if row is None:
        return None

    vendor = _serialize_row(row)
    # Demat values kept in audit_log while the vendor table has no demat columns, so the form shows what was entered.
    for field, value in demat_fallback(vendor_id).items():
        vendor.setdefault(field, value)
    vendor.update(_key_individuals_view(vendor_id, vendor))
    # The phone number's real verification result (the WhatsApp code at signup), for the Request Customer screen's status.
    vendor["phone_verified"] = phone_verification.is_phone_verified(vendor.get("contact_no"))
    vendor["stage"] = auth.stage_for(vendor.get("status"), vendor.get("submission_round"))
    vendor["rejection"] = (
        rejections.get_open_rejection(vendor_id) if vendor["stage"] in (auth.STAGE_RETURNED, auth.STAGE_REJECTED) else None
    )
    # The returns already corrected and resubmitted (the open one is `rejection`); reviewer roles only, never names.
    try:
        vendor["correction_history"] = rejections.correction_history(vendor_id)
    except MySQLError:
        log.exception("Could not read the correction history for vendor %s", vendor_id)
        vendor["correction_history"] = []
    vendor["change_request"] = change_requests._change_request_of(vendor) if vendor["stage"] == auth.STAGE_CHANGE_REQUESTED else None
    vendor.pop("correction_fields", None)
    # The agreement LAS Central issued that awaits the customer's signature, if any (None when Central cannot be reached).
    vendor["agreement"] = agreements.open_agreement_summary(vendor_id, vendor["stage"])
    # On hold (no agreement in force) and the agreement's expiry, from the agreements Central reports as signed.
    vendor["agreement_hold"], vendor["agreement_expiry"] = agreement_hold.state_for(vendor_id, vendor.get("status"))
    # The rejecter's name is internal; the vendor only learns whether it was the maker's or checker's review.
    return vendor


@bp.post("/vendors/signup")
def signup_vendor():
    """Create a vendor account from a verified email and a verified phone number, and email the login credentials."""
    data = request.get_json(silent=True) or {}
    email = str(data.get("email") or "").strip()
    contact_no = str(data.get("contact_no") or "").strip()

    if not EMAIL_PATTERN.match(email) or len(email) > 100:
        return jsonify({"error": "Enter a valid email address."}), 400
    if not PHONE_PATTERN.match(contact_no) or len(contact_no) > 20:
        return jsonify({"error": "Enter a valid phone number."}), 400

    # The email must have been verified through the shared service for this very address.
    verification_error = shared_services._verified_email_error(data.get("verification_id"), email)
    if verification_error:
        return jsonify({"error": verification_error[0]}), verification_error[1]

    # ...and the phone number through the WhatsApp code, for exactly the number being registered.
    phone_error = phone_verification.verified_phone_error(data.get("phone_verification_id"), contact_no)
    if phone_error:
        return jsonify({"error": phone_error[0]}), phone_error[1]

    if vendors._find_duplicate_identity({"email": email}):
        return jsonify({
            "error": "An account with this email already exists. Please sign in instead.",
            "code": "email_exists",
        }), 409

    password, password_hash = generate_password()
    conn = cursor = None
    try:
        conn = get_connection()
        cursor = conn.cursor(dictionary=True)
        cursor.execute(
            "INSERT INTO vendor (email, contact_no, status, source, registered_at, password) "
            "VALUES (%s, %s, %s, %s, NOW(), %s)",
            (email, contact_no, STATUS_REGISTERED, SOURCE_SELF_SERVICE, password_hash),
        )
        vendor_id = cursor.lastrowid
        # A vendor whose earlier application was rejected is applying again: that application stays as history, but its
        # login is retired so the new account is the only one this email can sign in to.
        cursor.execute(
            "UPDATE vendor SET password = NULL WHERE LOWER(TRIM(email)) = %s AND LOWER(status) = 'rejected' AND vendor_id <> %s",
            (email.lower(), vendor_id),
        )

        # Send the credentials before committing: if the email cannot go out the vendor would have an account
        # they can never get into, so the signup is rolled back and they can simply try again.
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
            conn.rollback()
            return jsonify({"error": "We couldn't send your login details. Please try again in a moment."}), 502
        conn.commit()
    except MySQLError as err:
        if conn is not None:
            conn.rollback()
        return error_response(err)
    finally:
        if cursor is not None:
            cursor.close()
        if conn is not None:
            conn.close()

    return jsonify({"message": "Account created. Your login details have been emailed to you.", "vendor_id": vendor_id}), 201


@bp.get("/vendors/me")
@auth.vendor_required()
def get_my_vendor():
    vendor = _vendor_with_progress(g.vendor["vendor_id"])
    if vendor is None:
        return jsonify({"error": "Customer not found"}), 404
    return jsonify(vendor), 200


def _onboarding_values(data):
    """The editable onboarding fields present in `data`, cleaned."""
    values = {}
    for field in (*ONBOARDING_FIELDS, *_demat_fields(), *_birth_date_fields()):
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


def _save_onboarding(vendor_id, vendor_row, values, cursor=None):
    """Write `values` to the vendor row and tell the open return which flagged fields the vendor has now changed.

    With `cursor`, inside the caller's transaction (the submit), which commits it."""
    if values:
        assignments = ", ".join(f"{field} = %s" for field in values)
        # `name` mirrors the legal name (the enterprise app and SAP read it).
        if "vendor_legal_name" in values:
            assignments += ", name = %s"
        params = [*values.values()]
        if "vendor_legal_name" in values:
            params.append(values["vendor_legal_name"])
        if cursor is not None:
            cursor.execute(f"UPDATE vendor SET {assignments} WHERE vendor_id = %s", [*params, vendor_id])
        else:
            conn = get_connection()
            try:
                conn.cursor().execute(f"UPDATE vendor SET {assignments} WHERE vendor_id = %s", [*params, vendor_id])
                conn.commit()
            finally:
                conn.close()
    changed = [field for field, value in values.items() if profile._norm(value) != profile._norm(vendor_row.get(field))]
    rejections.mark_fixed(vendor_id, changed, cursor=cursor)


def _load_vendor_row(vendor_id):
    conn = get_connection()
    try:
        cursor = conn.cursor(dictionary=True)
        cursor.execute("SELECT * FROM vendor WHERE vendor_id = %s", (vendor_id,))
        return cursor.fetchone()
    finally:
        conn.close()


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


def _store_key_individuals(vendor_id, entity, entity_provided, data, present, cursor=None):
    """Keep the legal entity type and the request's key individuals (whole list; verified only from an attestation or the same PAN already
    verified). Switching to a type with none (or to an Individual) in a draft does NOT erase the rows: they are kept, unused, so switching
    back does not lose the people or their PAN verification (a switch is often a slip). Only the submit clears them."""
    if not (entity_provided or present):
        return  # nothing about the people in this request: nothing is read or written (the form's autosave stays as light as before)
    key_individuals.save_entity(vendor_id, entity, cursor=cursor)
    if key_individuals.has_key_individuals(entity):
        if present:
            key_individuals.save(vendor_id, entity, data["keyIndividuals"], cursor=cursor)


@bp.put("/vendors/me/draft")
@auth.vendor_required(auth.STAGE_DRAFT, auth.STAGE_RETURNED)
@agreement_hold.write_guard
def save_my_draft():
    """Save the onboarding form as it stands (partial is fine). Only the values sent are written."""
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify({"error": "Request body must be JSON"}), 400

    vendor_id = g.vendor["vendor_id"]
    # A returned application takes only the fields LAS's return names (Required Changes); the rest of what was sent is ignored.
    if g.vendor["stage"] == auth.STAGE_RETURNED:
        data = rejections.restrict_to_open_return(vendor_id, data)
    values = _onboarding_values(data)
    # Drafts may be incomplete, so only the values actually provided are validated.
    provided = {field: value for field, value in values.items() if value is not None}
    validation_error = vendors._validate_vendor_values(provided, draft=True)
    before_row = _load_vendor_row(vendor_id)
    entity, entity_provided, entity_error = _legal_entity_in(data, vendor_id, values.get("vendor_type", before_row.get("vendor_type")), draft=True)
    validation_error = validation_error or entity_error
    ki_present, _, ki_error = _key_individuals_in(data, entity)
    validation_error = validation_error or ki_error
    # Without the demat columns the demat values are not in `values`: they are checked here and kept in audit_log.
    demat_values = {} if _demat_fields() else _demat_payload(data)
    if not validation_error and demat_values:
        validation_error = demat.validation_error(demat_values, draft=True)
    if validation_error:
        return jsonify({"error": validation_error}), 400
    # No duplicate-PAN check here: saving progress (and logging out) must always work, so the draft keeps exactly what was entered.
    # The PAN is checked again when the vendor continues past the first step and when the application is submitted.

    try:
        _save_onboarding(vendor_id, before_row, values)
        _save_demat_fallback(vendor_id, demat_values)
        _store_key_individuals(vendor_id, entity, entity_provided, data, ki_present)
        return jsonify(_vendor_with_progress(vendor_id)), 200
    except key_individuals.KeyIndividualsUnavailable:
        log.exception("Saving the key individuals of vendor %s failed", vendor_id)
        return jsonify({"error": KEY_INDIVIDUALS_UNAVAILABLE}), 503
    except MySQLError as err:
        return error_response(err)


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
    (_entity_documents_error). When document storage is not configured, or cannot be read, nothing can be checked (as LAS, whose
    mandatory types come from SAP and are none when SAP is not set up), and the form's own check is what stands."""
    try:
        documents = document_routes._documents_for(vendor_id)
    except Exception:  # noqa: BLE001 - storage being unreachable must not stop the submit (the snapshot below says the same)
        log.exception("Could not list the documents of vendor %s to check the mandatory ones", vendor_id)
        return None
    if documents is None:
        return None
    uploaded = {document.get("type") for document in documents}
    missing = [document_routes.DOCUMENT_TYPES[key][0] for key in mandatory_document_types(vendor_type, (vendor or {}).get("legal_entity_type")) if key not in uploaded]
    if not missing:
        if vendor and vendor.get("legal_entity_type") in document_checklist.CONFIG["entity_documents"] and vendors.is_organization(vendor_type):
            return _entity_documents_error(vendor, people, documents)
        return None
    names = [f"the {label}" for label in missing]
    listed = names[0] if len(names) == 1 else f"{', '.join(names[:-1])} and {names[-1]}"
    return f"Attach {listed} before submitting: {'they are' if len(names) > 1 else 'it is'} mandatory."


@bp.post("/vendors/me/submit")
@auth.vendor_required(auth.STAGE_DRAFT, auth.STAGE_RETURNED)
@agreement_hold.write_guard
def submit_my_application():
    """Submit (or resubmit after a return) the application to the maker. Review then runs as for any new vendor."""
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify({"error": "Request body must be JSON"}), 400

    vendor_id = g.vendor["vendor_id"]
    try:
        before = _load_vendor_row(vendor_id)
        details = data.get("details") or {}
        # A resubmission carries only the corrections LAS asked for (its Required Changes); every other field keeps what was submitted.
        if g.vendor["stage"] == auth.STAGE_RETURNED:
            details = rejections.restrict_to_open_return(vendor_id, details)
            data = {key: value for key, value in data.items() if key != "keyIndividuals"}
        values = _onboarding_values(details)
        # The field the (final) MSME status does not call for is dropped even when the status itself was not resent.
        values.update(clear_hidden_msme_fields({}, values.get("msme_status", before.get("msme_status"))))
        final = {**{field: before.get(field) for field in ONBOARDING_FIELDS}, **values}
        final["email"] = before["email"]

        # The date of birth as saved (date_of_birth.sql) or, while the column is missing, as the form sends it: checked either way.
        if _birth_date_fields():
            final["date_of_birth"] = values["date_of_birth"] if "date_of_birth" in values else (iso_date(before.get("date_of_birth")) or None)
        else:
            sent_birth = str(details.get("date_of_birth") or "").strip()
            final["date_of_birth"] = (iso_date(sent_birth) or sent_birth) or None

        # The PAN is not required of an Organization whose legal entity type is Other (a given one is still checked).
        pan_free = vendors.pan_optional(final.get("vendor_type"), _legal_entity_in(details, vendor_id, final.get("vendor_type"), draft=True)[0])
        missing = [field for field in REQUIRED_FIELDS if not (field == "pan" and pan_free) and not str(final.get(field) or "").strip()]
        if missing:
            return jsonify({"error": f"Missing required field(s): {', '.join(missing)}", "fields": missing}), 400
        validation_error = vendors._validate_vendor_values({k: v for k, v in final.items() if v is not None and not (k == "pan" and pan_free and not str(v).strip())})
        # Without the demat columns: what is kept in audit_log, updated with what this submit sends, checked as on submit.
        demat_sent = {} if _demat_fields() else _demat_payload(details)
        demat_final = {} if _demat_fields() else {**demat_fallback(vendor_id), **demat_sent}
        if not validation_error and demat_final:
            validation_error = demat.validation_error(demat_final)
        # The legal entity type and the key individuals (partners, directors, co-parceners, trustees): what the submit sends, else what is kept.
        entity, entity_provided, entity_error = _legal_entity_in(details, vendor_id, final.get("vendor_type"), draft=False)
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
        duplicate_error = vendors._find_duplicate_identity({"pan": final.get("pan")}, exclude_vendor_id=vendor_id)
        if duplicate_error:
            return jsonify({"error": duplicate_error}), 409
        # The same PAN must not already be an existing customer's in SAP (pan_registry, through LAS). Unchecked is refused.
        if pan_registry.sap_check_enabled() and str(final.get("pan") or "").strip():
            try:
                if pan_registry.taken_in_sap(final.get("pan"), vendor_id):
                    return jsonify({"error": pan_registry.TAKEN, "code": "PAN_TAKEN"}), 409
            except pan_registry.PanCheckUnavailable:
                return jsonify({"error": pan_registry.UNAVAILABLE, "code": "PAN_CHECK_UNAVAILABLE"}), 503
        # The real guarantee behind the form's Verify buttons: PAN (and GSTIN / Aadhaar when given) must verify now.
        verification_error = verification.enforce_on_submit(final)
        if verification_error:
            return jsonify({"error": verification_error[0]}), verification_error[1]
        # The mandatory supporting documents (the PAN card, and an Individual's Aadhaar card) must be uploaded.
        documents_error = _mandatory_documents_error(vendor_id, final.get("vendor_type"), {**final, "legal_entity_type": entity}, people)
        if documents_error:
            return jsonify({"error": documents_error, "field": "documents"}), 400

        # The documents go to LAS now, while the customer is still looking at the form: LAS holds them through the maker's and checker's
        # review and stores them in SAP at the approval. If LAS cannot take them nothing is submitted; the files stay as a draft here.
        pushed = False
        if document_routes.push_enabled():
            try:
                document_routes.push_documents_to_las(vendor_id, (before.get("submission_round") or 0) + 1)
                pushed = True
            except document_routes.DocumentPushError as err:
                log.error("DOCUMENT_PUSH_FAILED vendor=%s: %s", vendor_id, err)
                return jsonify({"error": "We couldn't send your documents to the bank's system right now, so nothing was submitted. "
                                         "Your application is saved; please try again in a few minutes."}), 503

        # What was submitted in this round is kept (vendor_submission), so a later resubmission never overwrites it.
        current = {**before, **values}
        submitted = {field: current.get(field) for field in ("email", *ONBOARDING_FIELDS, *_demat_fields(), *_birth_date_fields())}
        submitted.update(demat_final)
        try:
            documents = document_routes._documents_for(vendor_id)
        except Exception:  # noqa: BLE001 - storage being unreachable must not stop the submit; the record says the list is unknown
            log.exception("Could not list the documents of vendor %s for the submission record", vendor_id)
            documents = None

        # One transaction: the status moves only from the one the guard read (a second submit at the same moment gets 409, not a
        # second round, and saves nothing), the values are saved, the open return is told what was fixed and closed, and the
        # round's record and audit row are written with it.
        conn = get_connection()
        try:
            cursor = conn.cursor(dictionary=True)
            cursor.execute(
                "UPDATE vendor SET status = %s, submission_round = submission_round + 1, "
                "submitted_at = NOW(), is_draft = 0 WHERE vendor_id = %s AND status = %s",
                (STATUS_PENDING, vendor_id, g.vendor["status"]),
            )
            if cursor.rowcount != 1:
                conn.rollback()
                return jsonify({"error": "Your application was already submitted. Refresh to see where it stands."}), 409
            _save_onboarding(vendor_id, before, values, cursor=cursor)
            _save_demat_fallback(vendor_id, demat_sent, cursor=cursor)
            if entity_provided:
                key_individuals.save_entity(vendor_id, entity, cursor=cursor)
            if people is not None and ki_present:
                key_individuals.replace(vendor_id, people, cursor=cursor)
            elif entity_provided and not key_individuals.has_key_individuals(entity):
                key_individuals.replace(vendor_id, [], cursor=cursor)
            # A flagged field the vendor checked and kept as it was (the rejection may have been about a document,
            # or the value was right) still counts as dealt with.
            confirmed = data.get("confirmed_fields")
            if isinstance(confirmed, list):
                rejections.mark_fixed(vendor_id, [str(key) for key in confirmed], cursor=cursor)
            cursor.execute("SELECT submission_round FROM vendor WHERE vendor_id = %s", (vendor_id,))
            round_no = cursor.fetchone()["submission_round"]
            rejections.mark_resubmitted(vendor_id, cursor=cursor)
            kept = application_history.record_submission(cursor, vendor_id, round_no, submitted, documents)
            application_history.audit(
                cursor, vendor_id, "resubmitted" if round_no > 1 else "submitted", "vendor",
                {"status": g.vendor["status"]}, {"status": STATUS_PENDING, "round": round_no, "snapshot": kept},
            )
            conn.commit()
        except MySQLError:
            conn.rollback()
            raise
        finally:
            conn.close()
        vendor = _vendor_with_progress(vendor_id)
    except key_individuals.KeyIndividualsUnavailable:
        log.exception("Saving the key individuals of vendor %s failed", vendor_id)
        return jsonify({"error": KEY_INDIVIDUALS_UNAVAILABLE}), 503
    except MySQLError as err:
        return error_response(err)

    if pushed:
        # LAS holds the files now; the portal keeps each file's record only. A failure leaves the bytes here, which LAS also still reads.
        try:
            document_routes.release_pushed(vendor_id)
        except Exception:  # noqa: BLE001
            log.exception("Could not release the pushed documents of vendor %s", vendor_id)
    _send_registration_emails(
        vendor_id,
        vendor.get("vendor_legal_name") or vendor.get("name"),
        vendor["email"],
        resubmission=(vendor.get("submission_round") or 0) > 1,
    )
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
    if service == "DEMAT":
        body, status = demat.verify_for_form(data.get("value"))
    else:
        extra = {"date_of_birth": data.get("date_of_birth")} if service == "AADHAAR" and data.get("date_of_birth") else {}
        if service == "BANK":
            extra = {"ifsc": data.get("ifsc"), "holder_name": data.get("account_holder_name")}
        # A key individual's PAN (the form names the input with `field_key`, one per person row): the answer carries a signed attestation
        # the form sends back with the person's row (the server then marks the PAN verified itself), and the registered name / mobile to
        # prefill. Nothing else of the provider's record leaves the server.
        person = service == "PAN" and str(data.get("field_key") or "").strip() != ""
        if person:
            extra = {"with_prefill": True}
        body, status = verification.verify_for_form(service, data.get("value"), pan=data.get("pan"), gstin=data.get("gstin"), **extra)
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

    conn = None
    cursor = None
    try:
        conn = get_connection()
        cursor = conn.cursor(dictionary=True)

        cursor.execute(
            f"SELECT vendor_id FROM vendor WHERE LOWER(TRIM(email)) = %s AND {EMAIL_HELD_SQL} LIMIT 1",
            (normalized_email,),
        )
        vendor = cursor.fetchone()

        if vendor:
            return jsonify({"message": "Email exists", "code": 200,"exists": True, "data": []}), 200
        else:
            return jsonify({"message": "Email not found", "code": 200, "exists": False, "data": []}), 200

    except MySQLError as err:
        return error_response(err)
    finally:
        if cursor is not None:
            cursor.close()
        if conn is not None:
            conn.close()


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
    """Whether the PAN is already a customer's: first among the portal's own applications (VENDOR_PAN_DUPLICATE_CHECK),
    then among SAP's existing customers through LAS (pan_registry; VENDOR_PAN_SAP_CHECK, on by default). The form lets
    the customer go on only on {"exists": false}; SAP not answering is a 503, so an unchecked PAN never passes as free.
    SAP is asked only for a signed-in customer (the onboarding form), never for an anonymous caller."""
    data = request.get_json(silent=True) or {}

    pan = data.get("pan")
    if not isinstance(pan, str) or not pan.strip():
        return jsonify({"error": "pan is required"}), 400

    normalized_pan = pan.strip().upper()
    own_id = auth.current_vendor_id()
    taken = {"message": "PAN exists", "code": 200, "exists": True, "data": []}
    free = {"message": "PAN not found", "code": 200, "exists": False, "data": []}

    if pan_duplicate_check_enabled():
        conn = None
        cursor = None
        try:
            conn = get_connection()
            cursor = conn.cursor(dictionary=True)
            # A vendor filling in their own form must not be told their own saved PAN is a duplicate.
            cursor.execute(
                f"SELECT vendor_id FROM vendor WHERE UPPER(TRIM(pan)) = %s AND vendor_id <> %s AND {PAN_CLAIMED_SQL} LIMIT 1",
                (normalized_pan, own_id if own_id is not None else -1),
            )
            if cursor.fetchone():
                return jsonify(taken), 200
        except MySQLError as err:
            return error_response(err)
        finally:
            if cursor is not None:
                cursor.close()
            if conn is not None:
                conn.close()

    if own_id is not None and pan_registry.sap_check_enabled() and pan_registry.PAN_PATTERN.match(normalized_pan):
        try:
            if pan_registry.taken_in_sap(normalized_pan, own_id):
                return jsonify(taken), 200
        except pan_registry.PanCheckUnavailable:
            return jsonify({"error": pan_registry.UNAVAILABLE, "code": "PAN_CHECK_UNAVAILABLE"}), 503

    return jsonify(free), 200
