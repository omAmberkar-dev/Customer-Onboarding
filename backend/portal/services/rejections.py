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

from portal.integrations import sap_client

log = logging.getLogger(__name__)

SERVICE = "zfs_sd_lasreturn"                  # verified (SAP, 2026-11-27)
BINDING = "zfs_sb_lasreturn_o4"                  # verified
RETURNS = "LasReturn"                         # verified entity set: T024
ITEMS = "LasReturnItem"                       # T025: the round's child composition now, no separate entity set to query (SAP, 2026-11-27)
NAV_ITEMS = "_Items"                          # the composition (verified, SAP 2026-11-27)
ACTION_NAMESPACE = ""                         # PROVISIONAL: prefix of a bound action, "" until the binding names it
CONFIRM_ACTION = "confirmunchanged"           # verified name (SAP, 2026-11-27); namespace prefix still to confirm
ENTITY_TYPE = "CUSTOMER"

# PROVISIONAL property names. portal key -> SAP property.
RETURN = {  # T024
    "entity_type": "entity_type", "entity_key": "entity_key", "round_no": "round_no", "returned_from_role": "returned_from_role",
    "returned_at": "returned_at", "entity_round": "entity_round", "overall_remark": "overall_remark", "status": "status",
    "resubmitted_at": "resubmitted_at",
}
ITEM = {  # T025
    "entity_type": "entity_type", "entity_key": "entity_key", "round_no": "round_no", "item_no": "item_no", "field_key": "field_key",
    "field_label": "field_label", "remark": "remark", "fixed": "fixed", "confirmed_unchanged": "confirmed_unchanged",
}

WITH_CUSTOMER, RESUBMITTED = "02", "03"  # ZDO_LAS_RETSTAT: with the customer / resubmitted (the round is closed)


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
    }


def _own(entity_key):
    return (f"{RETURN['entity_type']} eq {sap_client.odata_string(ENTITY_TYPE)} and "
            f"{RETURN['entity_key']} eq {sap_client.odata_string(entity_key)}")


def _round_with_items(row):
    items = sorted(row.get(NAV_ITEMS) or [], key=lambda item: str(item.get(ITEM["item_no"]) or ""))
    return _round(row, [_item(item) for item in items])


def get_open_rejection(vendor_id):
    """The return the customer has not resubmitted yet, with its flagged items (read with the round: T025 is its composition), or None.
    Raises sap_client.SapError when SAP cannot say."""
    rows, _ = sap_client.query(
        SERVICE, RETURNS, binding=BINDING, top=1, orderby=f"{RETURN['round_no']} desc", expand=NAV_ITEMS,
        filter=f"{_own(vendor_id)} and {RETURN['status']} eq {sap_client.odata_string(WITH_CUSTOMER)}")
    return _round_with_items(rows[0]) if rows else None


def open_field_keys(vendor_id):
    """The field keys the open return asks the customer to correct ("pan", "ifsc_code", "doc_bank", ...): LAS's Required Changes, the one
    list that says what a returned customer may edit. Empty when the return names no field (a general remark only)."""
    rejection = get_open_rejection(vendor_id)
    return {item["field_key"] for item in (rejection or {}).get("items", []) if item.get("field_key")}


def restrict_to_open_return(vendor_id, details):
    """`details` (what the customer sent, keyed by the vendor columns) cut down to the fields the open return asks to correct; everything else is
    dropped, so a field LAS did not ask about is neither cleared nor overwritten, whatever the client sent (SAP's guard refuses it as well:
    this is the portal's own check on top). Keys that are not fields of the application at all (the legal entity type, the key individuals) are
    dropped too: LAS does not ask for them."""
    allowed = open_field_keys(vendor_id)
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


def correction_history(vendor_id):
    """The returns the customer has already corrected and resubmitted, newest first, in the customer's words: the reviewer's role only (never
    who it was), each flagged field and whether the customer dealt with it. The open return is `rejection`."""
    rows, _ = sap_client.query(
        SERVICE, RETURNS, binding=BINDING, orderby=f"{RETURN['round_no']} desc", top=50, expand=NAV_ITEMS,
        filter=f"{_own(vendor_id)} and {RETURN['status']} eq {sap_client.odata_string(RESUBMITTED)}")
    return [_round_with_items(row) for row in rows]
