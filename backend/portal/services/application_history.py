"""The history of a self-service application, kept in SAP so a resubmission never overwrites what came before.

    audit(...)        one T030 event-history row (sap_core.audit), for an action the PORTAL takes that no SAP action records itself
    events(...)       the T030 rows of one object in the old audit_log shape ({id, action, actor, before, after, created_at}), oldest first
    snapshot(...)     the two JSON texts a submit hands SAP's submit / resubmit action, which writes the T041 round snapshot itself

SAP writes the round's snapshot (T041), the return rounds (T024/T025) and the submitted / resubmitted / returned / approved events inside the
actions that change the status (sap_customers.submit / resubmit, LAS's own actions), in the same step as the change, so the portal no longer
writes those. What is left for audit() is what the portal itself does: customer details saved, support request sent, a loan application,
drawdown, refund or closure request raised, and the like.

The actions written for an application (the readers are customer_home.py and notifications_feed.py):

    submitted / resubmitted     the customer submitted round N (actor role "customer")
    approval_recorded           the LAS maker submitted it for approval or the checker approved it
    returned_for_correction     returned to the customer
    returned_to_maker           the checker sent it back to the maker
    rejected                    rejected for good

`actor` is the role (customer, maker, checker), never a person, so the customer's bell can say "By the maker"; the LAS username and the
remark go in the row's after value, which no customer-facing reader returns.
"""
import json
import logging
from datetime import date, datetime
from decimal import Decimal

from portal.integrations import sap_client
from portal.services import sap_core

log = logging.getLogger(__name__)

ACTIONS = ("submitted", "resubmitted", "approval_recorded", "returned_for_correction", "returned_to_maker", "rejected")
MAX_JSON_CHARS = 1_000_000  # T041 and T009 JSON texts: at most 1 MB (plan §0)

# The old entity_type words -> T030 ObjType (ZDO_LAS_OBJTYPE, plan §4.1); anything else is upper-cased as given.
OBJ_TYPES = {
    "vendor": "CUSTOMER", "customer": "CUSTOMER", "loan_application": "LOAN_APP", "drawdown": "DRAWDOWN", "refund_request": "REFUND_REQ",
    "closure_request": "CLOSURE_REQ", "details_update_request": "DETAILS_REQ", "vendor_update_request": "CHANGE_REQ",
    "update_request": "CHANGE_REQ", "document_change_request": "DOC_CHANGE_REQ", "support": "SUPPORT", "agreement": "AGREEMENT",
}
ROLES = {"vendor": "customer", "customer": "customer", "maker": "maker", "checker": "checker", "las": "las", "system": "system", "central": "central"}


class PayloadTooLarge(ValueError):
    """A snapshot text is over 1 MB (T041 DetailsJson / DocumentsJson)."""


def _plain(value):
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, Decimal):
        return str(value)
    return value


def audit(*args, entity_type="vendor", **kwargs):
    """One T030 row: audit(vendor_id, action, actor, before=None, after=None, entity_type="vendor"). `vendor_id` is the entity's id: the
    customer's RequestID or (with entity_type) a request's. `actor` is the role. `after` may carry "by" (the user), "status", "round" and
    "remark", which fill the row's own columns as well.

    Written best effort: the change it records is already in SAP, so a failure here is logged and returns False instead of failing the
    customer's request. The old call shape audit(cursor, vendor_id, action, ...) is still accepted (the cursor is ignored)."""
    if args and (args[0] is None or hasattr(args[0], "execute")):
        args = args[1:]
    names = ("vendor_id", "action", "actor", "before", "after")
    values = {**dict(zip(names, args)), **kwargs}
    entity_type = values.pop("entity_type", entity_type)
    before, after = values.get("before"), values.get("after")
    after_dict = after if isinstance(after, dict) else {}
    before_dict = before if isinstance(before, dict) else {}
    obj_type = OBJ_TYPES.get(str(entity_type).lower(), str(entity_type).upper())
    try:
        sap_core.audit(
            obj_type, values["vendor_id"], values["action"], actor_role=ROLES.get(str(values.get("actor") or "").lower(), str(values.get("actor") or "system")),
            actor_user=after_dict.get("by"), round_no=after_dict.get("round"), status_before=before_dict.get("status"),
            status_after=after_dict.get("status"), remark=after_dict.get("remark"), before=_plainly(before), after=_plainly(after))
        return True
    except sap_client.SapError as err:
        log.warning("AUDIT_NOT_KEPT %s %s %s: %s %s", obj_type, values.get("vendor_id"), values.get("action"), err.code, err.detail)
        return False


def _plainly(value):
    return json.loads(json.dumps(value, default=_plain)) if value is not None else None


def events(vendor_id, actions=None, entity_type="vendor", top=200):
    """The T030 rows of one object, oldest first, shaped like the old audit_log rows: {id, action, actor, before, after, created_at}.
    `actions` keeps only those. Raises sap_client.SapError when SAP cannot say."""
    wanted = set(actions or ())
    names = sap_core.P_EVENT  # T030 property names (provisional, kept in sap_core)
    out = []
    for row in sap_core.history(OBJ_TYPES.get(str(entity_type).lower(), str(entity_type).upper()), vendor_id, top=top):
        if wanted and row.get(names["action"]) not in wanted:
            continue
        out.append({
            "id": row.get(names["seq"]), "action": row.get(names["action"]), "actor": row.get(names["actor_role"]),
            "before": _loads(row.get(names["before_json"])), "after": _loads(row.get(names["after_json"])), "created_at": row.get(names["at"]),
        })
    return out


def _loads(text):
    if not text:
        return None
    try:
        return json.loads(text)
    except ValueError:
        return None


def snapshot(details, documents):
    """(details_json, documents_json) for sap_customers.submit / resubmit: what the customer submitted in this round, and the documents on
    file (None when the list is unknown: the text then says so). Raises PayloadTooLarge over 1 MB each."""
    details_json = json.dumps(details, default=_plain, ensure_ascii=False)
    documents_json = json.dumps(documents, default=_plain, ensure_ascii=False) if documents is not None else ""
    if len(details_json) > MAX_JSON_CHARS or len(documents_json) > MAX_JSON_CHARS:
        raise PayloadTooLarge("The application is too large to submit.")
    return details_json, documents_json
