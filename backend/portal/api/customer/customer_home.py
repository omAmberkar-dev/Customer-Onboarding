"""Home and Activity: what SAP holds about the signed-in customer, counted and worded for them.

    GET /vendors/me/home        agreement and change-request summary
    GET /vendors/me/activity    the customer's own recent events, newest first

Everything is read from SAP (the history T030, the change requests T044, the agreements of central_agreements.py); the portal stores
nothing. Loans come through GET /vendors/me/loans (customer_journey.py), which the page asks for separately so a slow SAP read never
holds up the rest of Home. Invoices are a retired feature and are no longer counted.

Home reads each section on its own: a section whose read fails is null and named in `unavailable`, so the page can tell "could not be
loaded" from a real zero. Activity shows only the events a customer should see, in their words: never who on the staff side acted,
internal routing (maker, checker, authoriser, thresholds), SAP synchronisation or before/after values.
"""
import logging
from datetime import date, datetime

from flask import Blueprint, g, jsonify, request

from portal.core import auth
from portal.integrations import sap_client
from portal.services import central_agreements, sap_core, sap_loans

log = logging.getLogger(__name__)

bp = Blueprint("customer_home", __name__)

deps = {}


def configure(**kwargs):
    """Kept for the application factory's wiring; nothing is injected any more (the invoice reader is gone)."""
    deps.update(kwargs)


# The customer-facing events of the history T030 (ObjType CUSTOMER), by action. Everything else (staff steps, SAP sync, holds) stays internal.
VENDOR_EVENTS = {
    "submitted": ("onboarding", "Application submitted"),
    "resubmitted": ("onboarding", "Corrected application resubmitted for review"),
    "approval_recorded": ("onboarding", "Application approved"),  # only the final approval (APPROVED_STATUSES); the steps are internal
    "documents_uploaded": ("onboarding", "Documents uploaded"),
    "document_uploaded": ("onboarding", "Documents uploaded"),
    "returned": ("onboarding", "Application returned to you for correction"),
    "returned_for_correction": ("onboarding", "Application returned to you for correction"),
    "corrected": ("onboarding", "Corrected application submitted"),
    "rejected": ("onboarding", "Application not approved"),
    "sap_business_partner_created": ("onboarding", "Customer account set up"),
    "support_request_sent": ("support", "Support message sent"),
}
APPROVED_STATUSES = ("active", "approved", "02", "07", "08", "09", "agreement_sent", "agreement_signed")
AGREEMENT_EVENTS = {
    "issued": "Agreement issued for your signature",
    "signed": "Agreement signed",
    "declined": "Agreement declined",
    "withdrawn": "Agreement withdrawn",
    "change_request_cancelled": "Change request on the agreement cancelled",
}
OPEN_CHANGE_STATUSES = ("REQUESTED", "FORWARDED")
DECIDED_CHANGES = {"APPLIED": "Change request approved", "REJECTED": "Change request not approved"}
ACTIVITY_LIMIT_DEFAULT = 50
ACTIVITY_LIMIT_MAX = 200


def _iso(value):
    if isinstance(value, datetime):
        return value.strftime("%Y-%m-%dT%H:%M:%S")
    if isinstance(value, date):
        return value.isoformat()
    return str(value) if value else None


def _read(section, reader):
    """Runs one section's read on its own: (value, ok). A failure is logged and the section is reported unavailable."""
    try:
        return reader(), True
    except sap_client.SapError as err:
        log.warning("CUSTOMER_HOME_SECTION_FAILED vendor=%s %s: %s", g.vendor["vendor_id"], section, err.code)
        return None, False


def _agreement_summary():
    """The latest agreement, or None when there is none (or SAP cannot be read)."""
    items = central_agreements.items_or_none(g.vendor["vendor_id"])
    if not items:
        return None
    item = items[0]
    status = item.get("status")
    return {
        "agreement_no": item.get("reference") or item.get("agreement_id"),
        "id": item.get("agreement_id"),
        "version": item.get("version"),
        "status": status,
        "awaiting_signature": status == "sent",
        "signing_link_expired": False,
        "valid_from": item.get("effective_date"),
        "valid_until": item.get("end_date"),
        "signing_link_expires_at": None,
        "signed_at": (item.get("signed") or {}).get("signed_at"),
    }


def _change_requests(vendor_id):
    return sap_loans.rows("change_req", f"CustomerId eq {sap_loans.q(vendor_id)}", top=200, orderby="RequestedAt desc")


def _change_request_summary():
    found = _change_requests(g.vendor["vendor_id"])
    return {"open": sum(1 for r in found if str(r.get("Status") or "").upper() in OPEN_CHANGE_STATUSES), "total": len(found)}


@bp.get("/vendors/me/home")
@auth.vendor_required()
def my_home():
    stage = g.vendor["stage"]
    body = {"stage": stage, "agreement": None, "change_requests": None, "unavailable": []}
    # Before onboarding is approved there are no change requests; the agreement may already be issued.
    readers = {"agreement": _agreement_summary}
    if stage == auth.STAGE_ACTIVE:
        readers["change_requests"] = _change_request_summary
    for key, reader in readers.items():
        value, ok = _read(key, reader)
        body[key] = value
        if not ok:
            body["unavailable"].append(key)
    return jsonify(body), 200


def _vendor_events(vendor_id):
    # Only a support message's request id and a resubmission's round are references the customer knows; nothing else of the row leaves.
    events = []
    for row in sap_core.history("CUSTOMER", vendor_id, top=500):
        action = row.get("Action")
        if action not in VENDOR_EVENTS:
            continue
        if action == "approval_recorded" and str(row.get("StatusAfter") or "").strip().lower() not in APPROVED_STATUSES:
            continue
        reference = None
        if action == "resubmitted" and row.get("Round"):
            reference = f"Round {row['Round']}"
        events.append({"at": row.get("At"), "category": VENDOR_EVENTS[action][0], "title": VENDOR_EVENTS[action][1], "reference": reference})
    return events


def _agreement_events(vendor_id):
    """Issued / signed moments of the agreements SAP holds."""
    return [{"at": central_agreements.local(r["created_at"]), "category": "agreement", "title": AGREEMENT_EVENTS[r["event_type"]],
             "reference": r["agreement_no"]}
            for r in central_agreements.events(vendor_id) if r["event_type"] in AGREEMENT_EVENTS]


def _change_request_events(vendor_id):
    events = []
    for r in _change_requests(vendor_id):
        reference = r.get("ChangeReqId")
        events.append({"at": r.get("RequestedAt"), "category": "change_request", "title": "Change request submitted", "reference": reference})
        status = str(r.get("Status") or "").upper()
        decided_at = r.get("AppliedAt") or r.get("CheckerAt") or r.get("MakerAt")
        if status in DECIDED_CHANGES and decided_at:
            events.append({"at": decided_at, "category": "change_request", "title": DECIDED_CHANGES[status], "reference": reference})
    return events


@bp.get("/vendors/me/activity")
@auth.vendor_required()
def my_activity():
    try:
        limit = int(request.args.get("limit", ACTIVITY_LIMIT_DEFAULT))
    except ValueError:
        return jsonify({"error": "limit must be a whole number."}), 400
    limit = max(1, min(limit, ACTIVITY_LIMIT_MAX))
    vendor_id = g.vendor["vendor_id"]
    readers = [("onboarding", _vendor_events), ("agreement", _agreement_events)]
    if g.vendor["stage"] == auth.STAGE_ACTIVE:
        readers.append(("change_request", _change_request_events))
    events, unavailable = [], []
    for category, reader in readers:
        found, ok = _read(category, lambda reader=reader: reader(vendor_id))
        if ok:
            events.extend(e for e in found if e["at"])
        else:
            unavailable.append(category)
    events.sort(key=lambda e: _iso(e["at"]), reverse=True)
    return jsonify({"events": [{**e, "at": _iso(e["at"])} for e in events[:limit]], "unavailable": unavailable}), 200
