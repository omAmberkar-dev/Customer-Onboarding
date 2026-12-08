"""Reading the returns a maker/checker made of a self-service application, and answering them (T024 return round and T025 return item,
service ZFS_SD_LASRETURN; plan §5.2, §5.3, §5.3d).

SAP owns the whole return: LAS's reviewer creates the round (status 02 "with the customer", written in one step with the customer's
PortalStatus 04), ZCL_LAS_RETURN_GUARD refuses an edit of any field the round did not flag and sets the item's Fixed when a flagged
field is edited, and the `resubmit` action of the customer (sap_customers.resubmit) closes the round (status 03) and refuses while an
item is neither Fixed nor ConfirmedUnchanged. So the portal only READS the round, and confirms an item "unchanged" when the customer says
the flagged value is already right. The reasons are free text: an item is {field_key, field_label, remark, fixed}; there is no reason
catalogue and no reason code.

Flagged fields use the form's own keys (e.g. pan, ifsc_code) and doc_<type> for supporting documents.

PROVISIONAL: the service, entity, property and action names below are the plan's, in the generated services' snake_case; they are the
one place to edit when SAP publishes the final ones. Everything else in this module goes through these dicts.
"""
import logging
import os

from portal.integrations import sap_client

log = logging.getLogger(__name__)

SERVICE = "zfs_sd_lasreturn"                  # verified (SAP, 2026-11-27)
BINDING = "zfs_sb_lasreturn_o4"                  # verified
RETURNS = "LasReturn"                         # verified entity set: T024
ITEMS = "LasReturnItem"                       # T025: the round's child composition now, no separate entity set to query (SAP, 2026-11-27)
NAV_ITEMS = "_Items"                          # the composition (verified, SAP 2026-11-27)
ACTION_NAMESPACE = "com.sap.gateway.srvd_a2x.zfs_sd_lasreturn.v0001"   # verified in $metadata (2026-12-07): bound actions are namespace-qualified
CONFIRM_ACTION = "confirmunchanged"           # verified name (SAP, 2026-11-27); namespace prefix still to confirm
ENTITY_TYPE = "CUSTOMER"

# PROVISIONAL property names. portal key -> SAP property.
RETURN = {  # T024
    "entity_type": "entity_type", "entity_key": "entity_key", "round_no": "round_no", "returned_from_role": "returned_from_role",
    "returned_at": "returned_at", "entity_round": "entity_round", "overall_remark": "overall_remark", "status": "status",
    "resubmitted_at": "resubmitted_at", "returned_to_role": "returned_to_role",
}
ITEM = {  # T025
    "entity_type": "entity_type", "entity_key": "entity_key", "round_no": "round_no", "item_no": "item_no", "field_key": "field_key",
    "field_label": "field_label", "remark": "remark", "fixed": "fixed", "confirmed_unchanged": "confirmed_unchanged",
}

WITH_CUSTOMER, RESUBMITTED = "02", "03"  # ZDO_LAS_RETSTAT: with the customer / resubmitted (the round is closed)

# A round with NO items returns the WHOLE application (agreed with LAS Central, 2026-12-07): the customer may then edit every field LAS lists as
# customer-editable in T040 (LasReturnField, edit_customer = X), and upload or remove any document. A round WITH items keeps its old meaning:
# only the flagged fields. ALL_DOCUMENTS is the marker in open_field_keys() for "every document"; documents.py reads it through allows_document().
ALL_DOCUMENTS = "doc_*"
FIELD_SERVICE, FIELD_BINDING, FIELD_SET = "zfs_sd_lasreturn", "zfs_sb_lasreturn_o4", "LasReturnField"   # T040 (verified, SAP 2026-11-27)
P_FIELD = {
    "entity_type": "entity_type", "field_key": "field_key", "field_label": "field_label", "field_group": "field_group",
    "edit_customer": "edit_customer", "locked_by_gstin": "locked_by_gstin", "active": "active", "sort_order": "sort_order",
}
FLAG_SET = "X"
# What a whole-application return also lets the customer touch besides the T009 fields: the legal entity type and the key individuals (T023).
WHOLE_RETURN_EXTRA_KEYS = ("legal_entity_type", "keyIndividuals")
# FALLBACK (LAS Central, 2026-12-07), for when SAP's return guard refuses a round with no items: LAS then sends one item per customer-editable field
# and the customer would have to answer every one. With RETURN_CONFIRM_UNTOUCHED=true the submit confirms every item still open as "unchanged"
# just before the resubmit, so only what the customer really edited counts as changed.
CONFIRM_UNTOUCHED_AT_RESUBMIT = os.getenv("RETURN_CONFIRM_UNTOUCHED", "").strip().lower() in ("1", "true", "yes", "on")


def _key3(value):
    """round_no and item_no are 3-character strings ('001') in SAP's keys, never integers."""
    return str(value or "").strip().zfill(3)


def _flag(value):
    return value is True or str(value or "").strip().upper() == "X"


def _item(row):
    dealt = _flag(row.get(ITEM["fixed"])) or _flag(row.get(ITEM["confirmed_unchanged"]))
    return {
        "item_id": row.get(ITEM["item_no"]), "field_key": row.get(ITEM["field_key"]), "field_label": row.get(ITEM["field_label"]),
        "remark": row.get(ITEM["remark"]) or "", "fixed": dealt,
    }


def _round(row, items):
    role = str(row.get(RETURN["returned_from_role"]) or "").lower()
    return {
        "round_no": int(row.get(RETURN["round_no"]) or 0), "entity_round": int(row.get(RETURN["entity_round"]) or 0),
        "rejected_by_role": role if role in ("maker", "checker") else None, "overall_remark": row.get(RETURN["overall_remark"]) or "",
        "rejected_at": row.get(RETURN["returned_at"]) or None, "resubmitted_at": row.get(RETURN["resubmitted_at"]) or None, "items": items,
        "whole_application": not items,
    }


def _for_customer(row):
    """False for a round that stays inside LAS (checker -> maker): the customer never sees one. A row that does not say is the customer's."""
    target = str(row.get(RETURN["returned_to_role"]) or "").strip().upper()
    return target in ("", "CUSTOMER")


def _own(entity_key, entity_type=None):
    return (f"{RETURN['entity_type']} eq {sap_client.odata_string(entity_type or ENTITY_TYPE)} and "
            f"{RETURN['entity_key']} eq {sap_client.odata_string(entity_key)}")


# ---- the other process areas (LAS Central contract, 2026-12-07) ---------------------------------------------------------------------
# LOAN_APP and DRAWDOWN rounds are keyed "<CompanyCode><sep><SrNo>"; the portal's own ids for them are "<CompanyCode>-<SrNo>" (sap_loans.key_of).
# CLOSURE_REQ and REFUND_REQ use the request's own id. One place to change the separator if LAS writes it differently.
RETURN_KEY_SEPARATOR = "-"   # LAS normalises every LOAN_APP / DRAWDOWN entity_key to "<CompanyCode>-<SrNo>"


def return_key(record_id):
    """The entity_key LAS writes for a loan application or drawdown whose portal id is "9990-10000254": "9990/10000254"."""
    company, _, serial = str(record_id or "").strip().partition("-")
    return f"{company}{RETURN_KEY_SEPARATOR}{serial}" if company and serial else str(record_id or "").strip()


def open_rounds(entity_type, entity_keys):
    """{entity_key: round} of the rounds with the customer (status 02, not an internal LAS round) among these records, newest round per record, each
    with its items and ETag. One read per 20 keys. Raises sap_client.SapError."""
    found = {}
    keys = [key for key in dict.fromkeys(entity_keys) if key]
    for start in range(0, len(keys), 20):
        clause = " or ".join(f"{RETURN['entity_key']} eq {sap_client.odata_string(key)}" for key in keys[start:start + 20])
        rows, _ = sap_client.query(
            SERVICE, RETURNS, binding=BINDING, top=100, orderby=f"{RETURN['round_no']} desc", expand=NAV_ITEMS,
            filter=(f"{RETURN['entity_type']} eq {sap_client.odata_string(entity_type)} and ({clause}) and "
                    f"{RETURN['status']} eq {sap_client.odata_string(WITH_CUSTOMER)}"))
        for row in rows:
            key = row.get(RETURN["entity_key"])
            if _for_customer(row) and key not in found:   # rows come newest round first
                found[key] = {**_round_with_items(row), "etag": row.get("@odata.etag"), "entity_key": key}
    return found


def pushback_view(round_):
    """A round with the customer (open_round) as the pushback the loan screens read: {status, round, entityRound, remarks, returnedAt, returnedBy,
    whole, etag, items}. `whole` is True when the round has no items: the whole record is returned and every field may be corrected (LAS Central,
    2026-12-07). The status text stays "Returned to Customer": the screens branch on it (utils/loanApplications.js PUSHBACK_RETURNED)."""
    return {"status": "Returned to Customer", "round": round_["round_no"], "entityRound": round_["entity_round"], "remarks": round_["overall_remark"],
            "returnedAt": round_["rejected_at"], "returnedBy": round_["rejected_by_role"], "whole": round_["whole_application"], "etag": round_["etag"],
            "items": [{"item_no": i["item_id"], "field_key": i["field_key"], "label": i["field_label"], "remark": i["remark"], "fixed": i["fixed"]}
                      for i in round_["items"]]}


def open_round(entity_type, entity_key):
    """The open round with the customer for one record of another process area, or None. See open_rounds."""
    return open_rounds(entity_type, [entity_key]).get(entity_key)


def confirm_item(entity_type, entity_key, round_no, item_no):
    """The item's bound `confirmunchanged` action (the customer checked the flagged value and keeps it). Reached through the round, with the child's
    full composite key and the namespaced action name (verified in SAP, 2026-11-27 / 2026-12-07)."""
    round_path = sap_client.entity_path(RETURNS, **{RETURN["entity_type"]: entity_type, RETURN["entity_key"]: str(entity_key), RETURN["round_no"]: _key3(round_no)})
    item_path = sap_client.key_predicate(**{ITEM["entity_type"]: entity_type, ITEM["entity_key"]: str(entity_key), ITEM["round_no"]: _key3(round_no),
                                            ITEM["item_no"]: _key3(item_no)})
    prefix = f"{ACTION_NAMESPACE}." if ACTION_NAMESPACE else ""
    sap_client.post(SERVICE, f"{round_path}/{NAV_ITEMS}{item_path}/{prefix}{CONFIRM_ACTION}", {}, binding=BINDING)


def resubmit_round(entity_type, entity_key, round_no, etag=None):
    """The round's bound `resubmit` action (closes it, status 03). SAP answers ROUND_CLOSED 409 when it is not open and UNANSWERED_ITEMS 409 while
    a flagged item is neither fixed nor confirmed. The action name carries the service's namespace (verified in $metadata, 2026-12-07)."""
    path = sap_client.entity_path(RETURNS, **{RETURN["entity_type"]: entity_type, RETURN["entity_key"]: str(entity_key), RETURN["round_no"]: _key3(round_no)})
    prefix = f"{ACTION_NAMESPACE}." if ACTION_NAMESPACE else ""
    sap_client.post(SERVICE, f"{path}/{prefix}resubmit", {}, etag=etag or "*", binding=BINDING)


def _round_with_items(row):
    items = sorted(row.get(NAV_ITEMS) or [], key=lambda item: str(item.get(ITEM["item_no"]) or ""))
    return _round(row, [_item(item) for item in items])


def editable_fields():
    """[{field_key, field_label, section}] LAS lets the customer edit (T040: active, edit_customer = X), in LAS's order. Raises sap_client.SapError."""
    rows, _ = sap_client.query(
        FIELD_SERVICE, FIELD_SET, binding=FIELD_BINDING, top=500, orderby=f"{P_FIELD['sort_order']} asc",
        filter=(f"{P_FIELD['entity_type']} eq {sap_client.odata_string(ENTITY_TYPE)} and "
                f"{P_FIELD['active']} eq true and {P_FIELD['edit_customer']} eq true"))   # Edm.Boolean in T040, not 'X' (live, 2026-12-07)
    fields = {}
    for row in rows:
        key = row.get(P_FIELD["field_key"])
        if key:
            fields.setdefault(key, {"field_key": key, "field_label": row.get(P_FIELD["field_label"]) or key, "section": row.get(P_FIELD["field_group"])})
    return list(fields.values())


def get_open_rejection(vendor_id):
    """The return the customer has not resubmitted yet, with its flagged items (read with the round: T025 is its composition), or None.
    A round without items returns the whole application: `whole_application` is True and `editable_fields` lists what the customer may edit.
    Raises sap_client.SapError when SAP cannot say."""
    rows, _ = sap_client.query(
        SERVICE, RETURNS, binding=BINDING, top=5, orderby=f"{RETURN['round_no']} desc", expand=NAV_ITEMS,
        filter=f"{_own(vendor_id)} and {RETURN['status']} eq {sap_client.odata_string(WITH_CUSTOMER)}")
    rows = [row for row in rows if _for_customer(row)]
    if not rows:
        return None
    rejection = _round_with_items(rows[0])
    if rejection["whole_application"]:
        rejection["editable_fields"] = editable_fields()
    return rejection


def open_field_keys(vendor_id, rejection=None):
    """The field keys the open return asks the customer to correct ("pan", "ifsc_code", "doc_bank", ...): LAS's Required Changes, the one
    list that says what a returned customer may edit. Empty when the return names no field (a general remark only). For a whole-application
    return it is every customer-editable field plus ALL_DOCUMENTS. Pass `rejection` when the caller has just read it."""
    rejection = rejection if rejection is not None else get_open_rejection(vendor_id)
    if rejection and rejection.get("whole_application"):
        return {field["field_key"] for field in rejection.get("editable_fields") or []} | {ALL_DOCUMENTS}
    return {item["field_key"] for item in (rejection or {}).get("items", []) if item.get("field_key")}


def allows_document(asked, doc_type):
    """Whether a returned customer may change this document type, given open_field_keys()."""
    return ALL_DOCUMENTS in asked or f"doc_{doc_type}" in asked


def restrict_to_open_return(vendor_id, details, rejection=None):
    """`details` (what the customer sent, keyed by the vendor columns) cut down to the fields the open return asks to correct; everything else is
    dropped, so a field LAS did not ask about is neither cleared nor overwritten, whatever the client sent (SAP's guard refuses it as well:
    this is the portal's own check on top). Keys that are not fields of the application at all (the legal entity type, the key individuals) are
    dropped too, unless the whole application was returned: then they may change as well."""
    rejection = rejection if rejection is not None else get_open_rejection(vendor_id)
    allowed = open_field_keys(vendor_id, rejection)
    if rejection and rejection.get("whole_application"):
        allowed = allowed | set(WHOLE_RETURN_EXTRA_KEYS)
    return {key: value for key, value in (details or {}).items() if key in allowed}


def mark_fixed(vendor_id, field_keys, cursor=None):
    """Kept so older callers still run: nothing to do. SAP's return guard sets an item's Fixed itself, in the same step as the edit of the
    flagged field (or document), so the portal never marks one. Use confirm_unchanged for a flagged value the customer says is right."""
    return None


def confirm_unchanged(vendor_id, field_keys):
    """The customer checked these flagged fields and kept them as they were (the return may have been about a document, or the value was
    right): SAP's confirmUnchanged action on each open item that names one. Returns the keys confirmed. SapError when SAP refuses."""
    wanted = {key for key in field_keys if key}
    rejection = get_open_rejection(vendor_id) if wanted else None
    done = []
    prefix = f"{ACTION_NAMESPACE}." if ACTION_NAMESPACE else ""
    for item in (rejection or {}).get("items", []):
        if item["field_key"] in wanted and not item["fixed"]:
            # The action is reached through the round (Return/_Items), not through a separate entity set (SAP, 2026-11-27).
            round_no = _key3(rejection["round_no"])
            round_path = sap_client.entity_path(RETURNS, **{RETURN["entity_type"]: ENTITY_TYPE, RETURN["entity_key"]: str(vendor_id),
                                                            RETURN["round_no"]: round_no})
            # the child under the composition takes the FULL composite key (verified, SAP 2026-11-27)
            item_path = sap_client.key_predicate(**{ITEM["entity_type"]: ENTITY_TYPE, ITEM["entity_key"]: str(vendor_id),
                                                    ITEM["round_no"]: round_no, ITEM["item_no"]: _key3(item["item_id"])})
            sap_client.post(SERVICE, f"{round_path}/{NAV_ITEMS}{item_path}/{prefix}{CONFIRM_ACTION}", {}, binding=BINDING)
            done.append(item["field_key"])
    return done


def confirm_all_open(vendor_id):
    """The fallback above: confirm every item of the open return the customer did not edit (SAP's guard marks the edited ones Fixed itself).
    Returns the keys confirmed."""
    rejection = get_open_rejection(vendor_id)
    keys = [item["field_key"] for item in (rejection or {}).get("items", []) if item.get("field_key") and not item["fixed"]]
    return confirm_unchanged(vendor_id, keys) if keys else []


def correction_history(vendor_id):
    """The returns the customer has already corrected and resubmitted, newest first, in the customer's words: the reviewer's role only (never
    who it was), each flagged field and whether the customer dealt with it. The open return is `rejection`."""
    rows, _ = sap_client.query(
        SERVICE, RETURNS, binding=BINDING, orderby=f"{RETURN['round_no']} desc", top=50, expand=NAV_ITEMS,
        filter=f"{_own(vendor_id)} and {RETURN['status']} eq {sap_client.odata_string(RESUBMITTED)}")
    return [_round_with_items(row) for row in rows if _for_customer(row)]
