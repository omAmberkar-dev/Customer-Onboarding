"""The customer record in SAP: T009 (service zfs_sd_lasweb, binding zfs_sb_lasweb_o4_api, entity LasWebTP), read side (SAP-SCHEMA-PLAN §3.1, §17.4).

Replaces the portal's MySQL `vendor` table once SAP_STORAGE=on. The rest of the portal keeps speaking in the vendor row's
column names ("vendor_legal_name", "pan", ...), so this module is the one place that knows the SAP names and the code lists:

    to_portal(row)   a LasWebTP row  -> a dict with the vendor column names. `vendor_id` is the RequestID (a string, CR########).
    to_sap(values)   vendor column names -> the LasWebTP fields to PATCH / POST (for the write side, not used by the reads).

Nothing is stored here. Entity and field names follow the plan and LAS's own list (appendix-las/existing-tables.md); they are
checked against the service's $metadata before the flag is turned on (see the note above FIELD_MAP).
"""
import uuid
from datetime import datetime, timezone

from portal.core import auth
from portal.integrations import sap_client

SERVICE = "zfs_sd_lasweb"
BINDING = "zfs_sb_lasweb_o4_api"
ENTITY_SET = "LasWebTP"

# portal (vendor column) -> SAP field. Names are the OData properties of the CDS projection ZFS_C_LASWEBTP (read 2026-11-26; the
# live $metadata, the code values and the filters are still to be checked with a live call). SAP's own lower-case `status` (the
# maker / LAS status) is deliberately NOT mapped: the portal's status is PortalStatus.
FIELD_MAP = {
    "vendor_id": "RequestID",
    "email": "Email",
    "contact_no": "MobileNo",
    "vendor_legal_name": "ClientName",
    "vendor_type": "CustomerType",            # code, see CUSTOMER_TYPES
    "year_established": "YearEst",
    "currency": "Currency",
    "registration_number": "RegistrationNumber",  # RegistrationNumber, not CompRegno (that is the CIN)
    "msme_status": "MsmeStatus",              # code, see MSME_STATUSES
    "udyam_number": "UdyamRegNo",
    "assigned_rm": "Rm",                      # interim: the RM's first name (§17.3 #4)
    "gstin": "Gstin",
    "pan": "Pan",
    "aadhaar_no": "Aadhar",
    "cin": "CompRegno",                       # decided: CompRegno is the CIN
    "street": "ClientAddress",
    "city": "City",
    "district": "District",                
    "region": "StateName",
    "postal_code": "PostalCode",
    "account_holder_name": "AcName",
    "bank_name": "BankName",
    "branch_name": "Branch",
    "bank_account_no": "AcNo",
    "ifsc_code": "Ifsc",
    "title": "Title",                      
    "name": "ContactName",                 
    "date_of_birth": "DateOfBirth",        
    "demat_id": "demat_id",
    "dp_id": "dp_id",
    "bo_id": "bo_id",
    "depository": "depository",
    "status": "PortalStatus",                 # code 00-11; use stage_for, not the raw value
    "source": "Source",                    
    "submission_round": "SubmissionRound", 
    "registered_at": "RegisteredAt",       
    "submitted_at": "SubmittedAt",         
    "returned_at": "ReturnedAt",           
    "legal_entity_type": "LegalEntityType",
    "business_partner": "BusinessPartner",
    "legacy_vendor_id": "LegacyVendorId",
    "email_verified_at": "EmailVerifiedAt",
    "phone_verified_at": "PhoneVerifiedAt",
    "is_draft": "IsDraft",                    # ABAP boolean: "X" / ""
}
SAP_TO_PORTAL = {sap: portal for portal, sap in FIELD_MAP.items()}

# Fields that only the login lookup may read (never part of a customer response).
SECRET_FIELDS = {"PortalPwdHash": "password_hash", "PwdChangedAt": "password_changed_at", "EmailSlot": "email_slot"}

# Text <-> code lists (appendix-las/existing-tables.md, LAS config/sap-customer-fields.json).
CUSTOMER_TYPES = {"Individual": "01", "Organization": "02"}
MSME_STATUSES = {"Registered": "01", "Not registered": "02", "Not applicable": "03"}
DEFAULT_CUSTOMER_TYPE = "02"  # a legacy type such as "Private limited company" is an Organization (agreed, logged by the loader)

_TEXT_OF = {
    "CustomerType": {code: text for text, code in CUSTOMER_TYPES.items()},
    "MsmeStatus": {code: text for text, code in MSME_STATUSES.items()},
}
_CODE_OF = {"CustomerType": CUSTOMER_TYPES, "MsmeStatus": MSME_STATUSES}
# SAP date fields: a blank one is sent as null, never "" (SAP answers "invalid value ''" for a date).
_DATE_FIELDS = {"DateOfBirth"}

# PortalStatus (ZDO_LAS_PSTAT, plan §10.1) -> the portal's lifecycle stage (core/auth.py): the portal opens at Approved (02).
STAGE_OF_PORTAL_STATUS = {
    "00": auth.STAGE_DRAFT,
    "01": auth.STAGE_MAKER_REVIEW,
    "02": auth.STAGE_ACTIVE,
    "03": auth.STAGE_REJECTED,
    "04": auth.STAGE_RETURNED,
    "05": auth.STAGE_CHECKER_REVIEW,
    "06": auth.STAGE_MAKER_REVIEW,   # Resubmitted: a pass-through state (Q3)
    "07": auth.STAGE_ACTIVE,         # Agreement sent: no longer gates the portal
    "08": auth.STAGE_ACTIVE,
    "09": auth.STAGE_ACTIVE,
    "10": auth.STAGE_CHANGE_REQUESTED,
    "11": auth.STAGE_CHANGE_REQUESTED,
}


def stage_for(portal_status):
    """The lifecycle stage of a PortalStatus code. An unknown or blank code is treated as rejected (nothing opens by accident)."""
    return STAGE_OF_PORTAL_STATUS.get(str(portal_status or "").strip(), auth.STAGE_REJECTED)


def _blank_to_none(value):
    return None if value is None or (isinstance(value, str) and not value.strip()) else value


def to_portal(row, include_secrets=False):
    """A LasWebTP row as a vendor-shaped dict. Blank SAP strings become None (as the MySQL NULLs were); code fields become the
    text the portal always used. `vendor_id` is the RequestID string; `stage` is added. SAP's own admin fields are dropped."""
    if row is None:
        return None
    out = {}
    for sap_name, value in row.items():
        if sap_name in SECRET_FIELDS:
            if include_secrets:
                out[SECRET_FIELDS[sap_name]] = _blank_to_none(value)
            continue
        portal_name = SAP_TO_PORTAL.get(sap_name)
        if portal_name is None:
            continue
        value = _blank_to_none(value)
        if sap_name in _TEXT_OF and value is not None:
            value = _TEXT_OF[sap_name].get(str(value), value)
        if sap_name == "IsDraft":
            value = value == "X" or value is True
        out[portal_name] = value
    out["etag"] = row.get("@odata.etag")
    out["stage"] = stage_for(row.get("PortalStatus"))
    return out


def to_sap(values):
    """Vendor column names -> LasWebTP fields. E-mail is lower-cased and PAN upper-cased here, once, for every writer. A type or MSME
    text that is not in the lists is passed through unchanged so SAP's own check refuses it, except a legacy customer type, which
    takes the agreed default. Unknown keys are dropped (never sent to SAP)."""
    out = {}
    for portal_name, value in (values or {}).items():
        sap_name = FIELD_MAP.get(portal_name)
        if sap_name is None or portal_name in ("vendor_id", "stage"):
            continue
        if isinstance(value, str):
            value = value.strip()
        if portal_name == "email" and isinstance(value, str):
            value = value.lower()
        elif portal_name == "pan" and isinstance(value, str):
            value = value.upper()
        elif sap_name in _CODE_OF and value not in (None, ""):
            codes = _CODE_OF[sap_name]
            if value in codes:
                value = codes[value]
            elif value not in codes.values() and sap_name == "CustomerType":
                value = DEFAULT_CUSTOMER_TYPE
        if sap_name == "IsDraft":
            value = "X" if value else ""
        if sap_name in _DATE_FIELDS and value in (None, ""):
            out[sap_name] = None  # a blank date is null: SAP refuses "" for a date (an Organization has no date of birth)
            continue
        out[sap_name] = "" if value is None else value
    return out


def _first(rows):
    return rows[0] if rows else None


def get(request_id, include_secrets=False):
    """One customer by RequestID, or None when SAP has none. Raises sap_client.SapError for anything else."""
    try:
        body, etag = sap_client.get(SERVICE, sap_client.entity_path(ENTITY_SET, RequestID=str(request_id)), binding=BINDING)
    except sap_client.SapError as err:
        if err.code == "NOT_FOUND":
            return None
        raise
    row = {**body, "@odata.etag": body.get("@odata.etag") or etag}
    return to_portal(row, include_secrets=include_secrets)


def by_email(email, include_secrets=False, include_rejected=False):
    """The customer who signs in with this e-mail (lower-cased), or None. Only live rows hold the e-mail slot: a rejected customer's
    old row is skipped, so signing up again works (§3.1), unless `include_rejected` (the login, which tells a rejected customer so;
    a live row is still preferred). Until the GetByEmail function exists this is a plain $filter."""
    wanted = str(email or "").strip().lower()
    if not wanted:
        return None
    clause = f"Email eq {sap_client.odata_string(wanted)}"
    if not include_rejected:
        clause += " and PortalStatus ne '03'"
    rows, _ = sap_client.query(SERVICE, ENTITY_SET, filter=clause, top=5 if include_rejected else 2, binding=BINDING)
    # The live row first: only it holds the e-mail slot (EmailSlot ACTIVE) and the password. The same address can also sit on a LAS-maker row
    # (Source MAKER: no password, blank status; live data 2026-11-30 had 29), and picking that one made the sign-in "Invalid email or password".
    rows = sorted(rows, key=lambda row: (row.get("EmailSlot") != "ACTIVE", row.get("PortalStatus") == "03", not row.get("PortalPwdHash")))
    return to_portal(_first(rows), include_secrets=include_secrets)


def partner_by_email(email):
    """The business partner LAS holds for this e-mail on another T009 row, or None. A customer migrated from the old portal has no
    BusinessPartner on the row they sign in with, while LAS onboarded them on its own (maker) row with the same address and the partner;
    the loans are under that partner. Exactly one partner or none: two different partners for one address is left unlinked."""
    wanted = str(email or "").strip().lower()
    if not wanted:
        return None
    rows, _ = sap_client.query(SERVICE, ENTITY_SET, filter=f"Email eq {sap_client.odata_string(wanted)} and BusinessPartner ne ''", top=5,
                               select="RequestID,BusinessPartner", binding=BINDING)
    partners = {str(row.get("BusinessPartner") or "").strip() for row in rows} - {""}
    return partners.pop() if len(partners) == 1 else None


def pan_taken(pan, exclude_request_id=None):
    """True when another customer holds this PAN: one whose application was submitted (a customer who has only signed up, status 00, or a
    rejected one, 03, does not claim it). The duplicate check; replaces the old /pan-check through LAS. SAP errors raise."""
    wanted = str(pan or "").strip().upper()
    if not wanted:
        return False
    clause = f"Pan eq {sap_client.odata_string(wanted)} and PortalStatus ne '00' and PortalStatus ne '03'"
    if exclude_request_id:
        clause += f" and RequestID ne {sap_client.odata_string(exclude_request_id)}"
    rows, _ = sap_client.query(SERVICE, ENTITY_SET, filter=clause, top=1, select="RequestID", binding=BINDING)
    return bool(rows)


# ---- The write side (names provisional, to the contract proposed to LASCC-Re-Architecture 2026-11-26) -------------------------------------

# Bound actions are called as LasWebTP(RequestID='..')/<namespace>.<action>. The bare name ("/submit") is a 404 on this service: its $metadata
# declares the actions only under this namespace (read live 2026-11-30: `submit` and `resubmit`, bound to LasWebTPType). One constant.
ACTION_NAMESPACE = "com.sap.gateway.srvd_a2x.zfs_sd_lasweb.v0001"
SOURCE_SELF_SERVICE = "SELF_SERVICE"
# Secret / system fields a writer may set; never part of to_sap's general mapping.
SECRET_TO_SAP = {"password_hash": "PortalPwdHash", "password_changed_at": "PwdChangedAt"}
AUTH_SELECT = "RequestID,Email,PortalStatus,SubmissionRound,PwdChangedAt,Source"


def _body_for(values, secrets):
    body = to_sap(values)
    for name, sap_name in SECRET_TO_SAP.items():
        if name in (secrets or {}):
            body[sap_name] = secrets[name]
    return body


def action_path(request_id, action):
    prefix = f"{ACTION_NAMESPACE}." if ACTION_NAMESPACE else ""
    return sap_client.entity_path(ENTITY_SET, RequestID=str(request_id)) + f"/{prefix}{action}"


def get_auth_row(request_id):
    """The few fields a signed-in request needs (status, e-mail, password change time), or None. Light: one $select."""
    try:
        body, etag = sap_client.get(SERVICE, sap_client.entity_path(ENTITY_SET, RequestID=str(request_id)), params={"$select": AUTH_SELECT}, binding=BINDING)
    except sap_client.SapError as err:
        if err.code == "NOT_FOUND":
            return None
        raise
    return to_portal({**body, "@odata.etag": body.get("@odata.etag") or etag}, include_secrets=True)


def create(values, *, secrets=None, source=SOURCE_SELF_SERVICE, verified=None):
    """Sign a customer up (POST). `secrets` {"password_hash"}, `verified` {"email_verified_at", "phone_verified_at"} (ISO UTC). SAP assigns
    the RequestID (the returned `vendor_id`), PortalStatus 00 and RegisteredAt, and writes the T030 row. A taken e-mail raises
    SapError EMAIL_TAKEN (409)."""
    body = _body_for({k: v for k, v in (values or {}).items() if k != "email"}, secrets)
    body["Email"] = str(values.get("email") or "").strip().lower()
    body["Source"] = source
    # SAP does not fill these on create (live row CR00000106 had both blank, 2026-11-30; the BDEF declares no determination and leaves them writable),
    # and a blank PortalStatus reads as "rejected" in stage_for: the portal sets them itself. SAP's own values, if it sets some later, are the same.
    body.setdefault("PortalStatus", "00")
    body.setdefault("RegisteredAt", datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"))
    for name, sap_name in (("email_verified_at", "EmailVerifiedAt"), ("phone_verified_at", "PhoneVerifiedAt")):
        if (verified or {}).get(name):
            body[sap_name] = verified[name]
    row, etag = sap_client.post(SERVICE, ENTITY_SET, body, binding=BINDING)
    return to_portal({**row, "@odata.etag": row.get("@odata.etag") or etag})


def patch(request_id, values, etag, *, secrets=None):
    """Update fields with If-Match. Returns (the customer as sent back, or None when SAP answers 204, the new ETag or None). A stale ETag
    raises SapError STALE_VERSION (409). While a return is open SAP's guard refuses any field the return did not flag (FIELD_NOT_FLAGGED)."""
    body = _body_for(values, secrets)
    row, new_etag = sap_client.patch(SERVICE, sap_client.entity_path(ENTITY_SET, RequestID=str(request_id)), body, etag, binding=BINDING)
    new_etag = (row or {}).get("@odata.etag") or new_etag
    return (to_portal({**row, "@odata.etag": new_etag}) if row else None), new_etag


def _run_action(request_id, action, etag, parameters, idempotency_key=None):
    # IdempotencyKey is an action parameter (CHAR 80) and the live $metadata declares it Nullable="false": leaving it out is a 422
    # (/IWCOR/CX_OD_EP_PARAM_ERROR). A caller without a key gets a fresh one.
    params = {**parameters, "IdempotencyKey": (idempotency_key or uuid.uuid4().hex)[:80]}
    row, new_etag = sap_client.post(SERVICE, action_path(request_id, action), params, etag=etag, binding=BINDING)
    new_etag = (row or {}).get("@odata.etag") or new_etag
    return (to_portal({**row, "@odata.etag": new_etag}) if row else None), new_etag


def submit(request_id, etag, *, details_json, documents_json, gstin_at_submit="", idempotency_key=None):
    """Action submit (live in SAP): 00 -> 01. In one step SAP raises SubmissionRound, sets SubmittedAt, clears IsDraft, writes the T041
    snapshot from the two JSON texts (the portal builds them, key individuals and legal entity type included), moves the customer's T017
    rows D -> S and writes the T030 event customer.submitted. Errors (the V4 message text starts with the code): INVALID_TRANSITION 409
    when the customer is not in 00, NOT_FOUND."""
    return _run_action(request_id, "submit", etag, {"DetailsJson": details_json, "DocumentsJson": documents_json, "GstinAtSubmit": (gstin_at_submit or "")[:20]},
                       idempotency_key)


def resubmit(request_id, etag, *, details_json, documents_json, gstin_at_submit="", idempotency_key=None):
    """Action resubmit (live in SAP), same parameters as submit: 04 -> 01 (returned by the maker) or 05 (by the checker), and it closes the
    open T024 round. ROUND_CLOSED 409 when there is no open round; UNANSWERED_ITEMS 409 when a flagged item is neither Fixed nor
    ConfirmedUnchanged."""
    return _run_action(request_id, "resubmit", etag, {"DetailsJson": details_json, "DocumentsJson": documents_json, "GstinAtSubmit": (gstin_at_submit or "")[:20]},
                       idempotency_key)
