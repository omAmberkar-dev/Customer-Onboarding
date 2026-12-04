"""The header bell: the stages of the workflows the signed-in customer has, worked out from what SAP holds now (nothing is copied
into a table; the one thing kept is which items the customer has read: the read marks T035, shared with the Notification Center).

    GET  /vendors/me/notifications          { items: [{ id, kind, tone, workflow, stage, title, detail, on, to, read }],
                                              unread, readState, unavailable }
    POST /vendors/me/notifications/read     { ids: [...] } marks those read; { all: true } marks every current item read

kind is "action" (needs the customer, shown while it lasts) or "update"; tone is the icon (pending, back, rejected, approved, overdue);
workflow groups the items (onboarding, agreement, drawdowns, payments, repayments, refunds, closures, change_requests).

Sources (each optional: one that cannot be read is named in `unavailable` and the rest still show):
    onboarding      the customer record (T009 status and dates) and its history (T030): submitted / resubmitted, returns, approvals
    agreement       issued, signed (central_agreements.py, from T015 / T047)
    change requests submitted, with the checker, approved / not approved (T044)
    loans           payments being verified, confirmed or not accepted; the repayment due soon and an overdue amount (sap_loans.finance)
    drawdowns       a drawdown disbursed (its transaction number, sap_loans.drawdown_item)
    refunds         refund requests not approved (T054)
    closures        a loan-closure request the customer submitted (T049)

PROVISIONAL: the step history LAS used to send (the Maker's send to the Checker, the sanction and drawdown steps) and the allocation
notices are not in SAP yet, so the bell does not show them. Invoices are not bell items any more: LAS's invoice notices are
communications (T033) in the Notification Center.
"""
import json
import logging
import re
from datetime import date, datetime, timedelta, timezone

from flask import Blueprint, g, jsonify, request

from portal.core import auth
from portal.api.customer import customer_finance, customer_home
from portal.integrations import sap_client
from portal.services import central_agreements, sap_core, sap_customers, sap_loans

log = logging.getLogger(__name__)

bp = Blueprint("notifications_feed", __name__)

RECENT_DAYS = 30
DUE_SOON_DAYS = 7
MAX_IDS = 200
MAX_ITEMS = 50
_ID = re.compile(r"^[\w.:-]{1,120}$")
ROLES = ("maker", "checker", "authorizer")


def _day(value):
    return str(customer_home._iso(value) or "")[:10]


def _at(value):
    return str(customer_home._iso(value) or "")


def _recent(on, today):
    return bool(on) and on >= (today - timedelta(days=RECENT_DAYS)).isoformat()


def _money(value):
    return f"₹{customer_finance._money_text(float(value))}"


def _role(value):
    value = str(value or "").strip().lower()
    return value if value in ROLES else None


def _by(role):
    return f"By the {role}" if role else None


def _item(item_id, workflow, stage, tone, title, on, to, detail=(), kind="update", at=None, pinned=False):
    """One notification. `pinned` keeps it however old (the stage something is in now); `at` orders a day's items."""
    return {"id": re.sub(r"[^\w.:-]", "_", item_id)[:120], "kind": kind, "tone": tone, "workflow": workflow, "stage": stage,
            "title": title, "detail": list(detail), "on": on or "", "to": to, "_at": at or on or "", "_pinned": pinned}


# --- onboarding -------------------------------------------------------------------------------------------------------

# What an open return tells the customer (human, 2026-11-25); the same line wherever the return is shown.
RETURN_ASK = "Action Required: Your LAS application has been returned for corrections. Please review the remarks and update the requested information."


def onboarding_link(stage):
    """Where the customer follows their application now (the routes allow each page only in its stages)."""
    if stage == auth.STAGE_ACTIVE:
        return "/home"
    if stage == auth.STAGE_AGREEMENT:
        return "/agreement"
    if stage in (auth.STAGE_DRAFT, auth.STAGE_RETURNED):
        return "/request-vendor"
    return "/application-status"


# vendor.status (lower case) -> the stage the application is in now: (stage, tone, title, kind).
CURRENT_STAGE = {
    "registered": ("draft", "pending", "Finish and submit your application", "action"),
    "pending": ("maker", "pending", "Your application is with the maker for review", "update"),
    "": ("maker", "pending", "Your application is with the maker for review", "update"),
    "01": ("maker", "pending", "Your application is with the maker for review", "update"),
    "sent for approval": ("checker", "pending", "Your application is with the checker for approval", "update"),
    "returned_to_maker": ("maker", "back", "Your application is back with the maker for correction", "update"),
    "returned": ("returned", "back", RETURN_ASK, "action"),
    # Not here: the older review app's "Returned to Vendor" and "Pending Correction", which the portal treats as closed
    # (auth.stage_for: rejected, nothing to edit), so the bell does not ask for corrections the customer cannot make;
    # their dated return still shows.
    "02": ("approved", "approved", "Your application is approved; your customer account is being set up", "update"),
    "approved": ("approved", "approved", "Your application is approved; your customer account is being set up", "update"),
    "agreement_sent": ("agreement", "pending", "Your agreement is ready for you to sign", "action"),
    "agreement_signed": ("approved", "approved", "Agreement signed and sent to LAS", "update"),
    "change_req_maker": ("maker", "pending", "Your request to change details is with the maker", "update"),
    "change_req_checker": ("checker", "pending", "Your request to change details is with the checker", "update"),
    "rejected": ("rejected", "rejected", "Your application was not approved", "update"),
}
# The review app's audit_log actions on a vendor that are a stage of the application (everything else stays internal).
VENDOR_ACTIONS = ("approval_recorded", "returned_to_maker", "rejected", "returned", "returned_for_correction", "corrected",
                  "documents_uploaded", "sap_business_partner_created", "submitted", "resubmitted")
REMARK_CHARS = 160  # the reviewer's note on an open return, as the bell shows it (the form shows it in full)
# approval_recorded, by the status it moved the application to.
APPROVALS = {
    "01": ("checker", "pending", "Your application was sent to the checker for approval"),
    "active": ("approved", "approved", "Your application was approved and your account is active"),
    "02": ("approved", "approved", "Your application was approved"),
    "approved": ("approved", "approved", "Your application was approved"),
    "agreement_sent": ("agreement", "pending", "Your application was approved; your agreement was issued"),
    "change_req_checker": ("checker", "pending", "Your request to change details was sent to the checker"),
}


# --- what SAP holds of the application (the customer record T009 and the history T030; the portal keeps nothing) -------------------

STAGE_STATUS = {auth.STAGE_DRAFT: "registered", auth.STAGE_MAKER_REVIEW: "pending", auth.STAGE_CHECKER_REVIEW: "sent for approval",
                auth.STAGE_RETURNED: "returned", auth.STAGE_ACTIVE: "active", auth.STAGE_REJECTED: "rejected",
                auth.STAGE_CHANGE_REQUESTED: "change_req_maker"}


def _stamp(text):
    """An SAP timestamp as the naive UTC text the bell's dates use, or None."""
    return customer_home._iso(central_agreements.local(central_agreements.when(text))) if text else None


def _json(value):
    if isinstance(value, dict):
        return value
    try:
        found = json.loads(value) if value else {}
    except (TypeError, ValueError):
        return {}
    return found if isinstance(found, dict) else {}


def _onboarding_records(vendor_id, stage):
    """The application for the bell: the customer's status and dates (T009) and the vendor's history (T030). A return is open until
    a later resubmission or correction. PROVISIONAL: the old return rows are not in SAP; a return is read from its T030 event."""
    me = sap_customers.get(vendor_id) or {}
    names = sap_core.P_EVENT
    audit, rejections = [], []
    for row in sap_core.history("CUSTOMER", vendor_id, top=500):
        action, at = row.get(names["action"]), _stamp(row.get(names["at"]))
        if action in VENDOR_ACTIONS:
            audit.append({"id": row.get(names["seq_no"]), "action": action, "actor": row.get(names["actor_role"]),
                          "after_value": row.get(names["after_json"]), "created_at": at})
        if action in ("returned", "returned_for_correction"):
            rejections.append({"rejection_id": row.get(names["seq_no"]), "round_no": row.get(names["round"]),
                               "rejected_by_role": row.get(names["actor_role"]), "overall_remark": row.get(names["remark"]),
                               "rejected_at": at, "resubmitted_at": None})
    for r in rejections:
        r["resubmitted_at"] = next((a["created_at"] for a in audit if a["action"] in ("resubmitted", "corrected")
                                    and (a["created_at"] or "") > (r["rejected_at"] or "")), None)
    vendor = {"status": STAGE_STATUS.get(stage, ""), "submission_round": me.get("submission_round") or 1,
              "submitted_at": _stamp(me.get("submitted_at")), "updated_at": None}
    return {"vendor": vendor, "audit": audit, "rejections": rejections}


def _submitted_title(round_no):
    return f"Resubmitted for review, round {round_no}" if round_no > 1 else "Your application was submitted"


def _remark(value):
    text = " ".join(str(value or "").split())
    return text if len(text) <= REMARK_CHARS else text[:REMARK_CHARS - 1].rstrip() + "…"


def onboarding_items(records, rejections, stage, today):
    """The application's stages: what happened (dated) and the stage it is in now (while it lasts)."""
    vendor, to = records.get("vendor") or {}, onboarding_link(stage)
    status = str(vendor.get("status") or "").strip().lower()
    round_no = vendor.get("submission_round") or 1
    events = []
    if vendor.get("submitted_at") and status != "registered":
        events.append(_item(f"onb-submitted-r{round_no}", "onboarding", "submitted", "pending", _submitted_title(round_no),
                            _day(vendor["submitted_at"]), to, at=_at(vendor["submitted_at"])))
    return_days = set()
    open_return = False
    for r in rejections or []:
        role = _role(r.get("rejected_by_role"))
        is_open = r.get("resubmitted_at") is None and status == "returned"
        open_return = open_return or is_open
        on = _day(r["rejected_at"])
        return_days.add(on)
        # While it is open it asks for the corrections, with the reviewer's note to the customer; afterwards it is history.
        title = RETURN_ASK if is_open else "Your application was returned to you for correction"
        note = _remark(r.get("overall_remark")) if is_open else None
        events.append(_item(f"onb-returned-{r['rejection_id']}", "onboarding", "returned", "back", title,
                            on, to, [d for d in (note, _by(role), f"Round {r['round_no']}" if r.get("round_no") else None) if d],
                            kind="action" if is_open else "update", at=_at(r["rejected_at"]), pinned=is_open))
    approved_seen = False
    sap_on = None
    for a in records.get("audit") or []:
        after = _json(a.get("after_value")) or {}
        after_status = str(after.get("status") or "").strip().lower() if isinstance(after, dict) else ""
        on, at, role = _day(a["created_at"]), _at(a["created_at"]), _role(a.get("actor"))
        item_id, action = f"onb-a{a['id']}", a["action"]
        if action in ("submitted", "resubmitted"):
            # An earlier round's submit (the vendor row only has the latest); the same id as that round's item, so never twice.
            n = after.get("round") if isinstance(after, dict) else None
            if isinstance(n, int) and n != round_no:
                events.append(_item(f"onb-submitted-r{n}", "onboarding", "submitted", "pending", _submitted_title(n), on, to, at=at))
        elif action == "approval_recorded" and after_status in APPROVALS:
            stage_key, tone, title = APPROVALS[after_status]
            approved_seen = approved_seen or after_status == "active"
            events.append(_item(item_id, "onboarding", stage_key, tone, title, on, to, [_by(role)], at=at))
        elif action == "returned_to_maker":
            events.append(_item(item_id, "onboarding", "maker", "back", "The checker sent your application back to the maker", on, to, at=at))
        elif action == "rejected" and after_status == "rejected":
            events.append(_item(item_id, "onboarding", "rejected", "rejected", "Your application was not approved", on, to, [_by(role)], at=at))
        elif action in ("returned", "returned_for_correction", "rejected") and on not in return_days:
            # A return the review app logged without a vendor_rejection row (older records).
            events.append(_item(item_id, "onboarding", "returned", "back", "Your application was returned to you for correction", on, to, [_by(role)], at=at))
        elif action == "corrected":
            events.append(_item(item_id, "onboarding", "maker", "pending", "The maker updated your application", on, to, at=at))
        elif action == "documents_uploaded":
            events.append({**_item(item_id, "onboarding", "maker", "pending", "Documents were added to your application", on, to, at=at), "_info": True})
        elif action == "sap_business_partner_created":
            sap_on = sap_on or on
            partner = after.get("business_partner") if isinstance(after, dict) else None
            events.append({**_item(item_id, "onboarding", "account", "approved", "Your customer account is set up in SAP", on, to,
                                   [partner and f"Customer No. {str(partner).lstrip('0') or partner}"], at=at), "_info": True})
    events = [e for e in events if e["_pinned"] or _recent(e["on"], today)]

    # The stage it is in now, unless the newest event already says so; something to do is asked for unless an open return
    # already asks (a dated update does not). A note such as documents added is not a stage of its own.
    newest = max((e for e in events if not e.get("_info")), key=lambda e: e["_at"], default=None)
    changed_on = _day(vendor.get("updated_at") or vendor.get("submitted_at"))
    if status == "active":
        if not approved_seen and _recent(sap_on or changed_on, today):
            events.append(_item("onb-active", "onboarding", "approved", "approved", "Your application was approved and your account is active",
                                sap_on or changed_on, to))
    elif status in CURRENT_STAGE:
        stage_key, tone, title, kind = CURRENT_STAGE[status]
        if kind == "action":
            covered = stage_key == "returned" and open_return
        else:
            covered = newest is not None and newest["stage"] == stage_key
        if not covered:
            item_id = f"onb-now-{stage_key}-r{round_no}" + ("" if kind == "action" else f"-{changed_on}")
            events.append(_item(item_id, "onboarding", stage_key, tone, title, changed_on, to, kind=kind,
                                at=(_at(vendor.get("updated_at")) or changed_on) + "~", pinned=True))
    return events


# --- agreement --------------------------------------------------------------------------------------------------------

AGREEMENT_EVENTS = {
    "issued": ("agreement", "pending", "Agreement {no} issued for your signature"),
    "signed": ("approved", "approved", "Agreement {no} signed"),
    "declined": ("rejected", "rejected", "Agreement {no} declined"),
    "withdrawn": ("rejected", "rejected", "Agreement {no} withdrawn"),
}


def _agreement_reader(vendor_id):
    """Issued / signed moments of the agreements SAP holds (the portal stores none)."""
    return [{**r, "created_at": central_agreements.local(r["created_at"])} for r in central_agreements.events(vendor_id)]


def agreement_items(rows, stage, today):
    to = "/agreement" if stage == auth.STAGE_AGREEMENT else "/agreements" if stage in (
        auth.STAGE_ACTIVE, auth.STAGE_AGREEMENT_SIGNED, auth.STAGE_MAKER_REVIEW, auth.STAGE_CHECKER_REVIEW,
        auth.STAGE_CHANGE_REQUESTED, auth.STAGE_RETURNED) else onboarding_link(stage)
    latest_issue = {}
    for r in rows or []:
        if r["event_type"] == "issued":
            latest_issue[r["agreement_no"]] = max(latest_issue.get(r["agreement_no"], ""), _at(r["created_at"]))
    items = []
    for r in rows or []:
        stage_key, tone, title = AGREEMENT_EVENTS[r["event_type"]]
        awaiting = (r["event_type"] == "issued" and r["status"] == "sent" and bool(r["live"])
                    and _at(r["created_at"]) == latest_issue.get(r["agreement_no"]))
        item = _item(f"agr-{r['event_id']}", "agreement", stage_key, tone, title.format(no=r["agreement_no"]), _day(r["created_at"]), to,
                     [r.get("version") and f"Version {r['version']}"], kind="action" if awaiting else "update", at=_at(r["created_at"]),
                     pinned=awaiting)
        if awaiting or _recent(item["on"], today):
            items.append(item)
    return items


# --- change requests --------------------------------------------------------------------------------------------------

def _change_request_reader(vendor_id):
    p = sap_loans.P_CHANGE_REQ
    rows = sap_loans.rows("change_req", f"{p['customer']} eq {sap_loans.q(vendor_id)}", top=200, orderby=f"{p['requested_at']} desc")
    return [{"request_id": r.get(p["id"]), "status": sap_loans.CHANGE_REQUEST_STATUS.get(str(r.get(p["status"]) or "").upper(), ""),
             "requested_at": _stamp(r.get(p["requested_at"])), "maker_actioned_at": _stamp(r.get(p["maker_at"])),
             "checker_actioned_at": _stamp(r.get(p["checker_at"]))} for r in rows]


def change_request_items(rows, today):
    items = []
    for r in rows or []:
        ref, status, key = f"CR-{r['request_id']}", str(r.get("status") or "").strip().lower(), f"cr-{r['request_id']}"
        items.append(_item(f"{key}-submitted", "change_requests", "submitted", "pending", f"Change request {ref} was submitted",
                           _day(r["requested_at"]), "/update-requests", at=_at(r["requested_at"])))
        if status == "update requested":
            items.append(_item(f"{key}-maker", "change_requests", "maker", "pending", f"Change request {ref} is with the maker for review",
                               _day(r["requested_at"]), "/update-requests", at=_at(r["requested_at"]) + "~", pinned=True))
        maker_at, checker_at = r.get("maker_actioned_at"), r.get("checker_actioned_at")
        if maker_at and (status == "sent for approval" or checker_at):
            items.append(_item(f"{key}-checker", "change_requests", "checker", "pending", f"Change request {ref} was sent to the checker for approval",
                               _day(maker_at), "/update-requests", at=_at(maker_at), pinned=status == "sent for approval"))
        decided_at = checker_at or maker_at
        if status in ("approved", "rejected") and decided_at:
            approved = status == "approved"
            items.append(_item(f"{key}-{status}", "change_requests", "approved" if approved else "rejected", "approved" if approved else "rejected",
                               f"Change request {ref} was {'approved' if approved else 'not approved'}", _day(decided_at), "/update-requests",
                               [_by("checker" if checker_at else "maker")], at=_at(decided_at)))
    return [i for i in items if i["_pinned"] or _recent(i["on"], today)]


# --- drawdowns and loans (SAP) ----------------------------------------------------------------------------------------------

def drawdown_items(drawdowns, today):
    """A drawdown SAP has disbursed (it carries a transaction number) and that started recently: "<amount> disbursed to you"."""
    items = []
    for d in drawdowns or []:
        on = str(d.get("startDate") or "")[:10]
        if not d.get("transactionNo") or not _recent(on, today):
            continue
        items.append(_item(f"disbursed-{d['transactionNo']}", "drawdowns", "disbursed", "approved", f"{_money(d['amount'])} disbursed to you",
                           on, "/drawdowns", [f"Disbursement No. {d['transactionNo']}"]))
    return items


def _drawdowns(vendor_id):
    me = sap_loans.customer(vendor_id) or {}
    if not me.get("business_partner"):
        return []
    return [sap_loans.drawdown_item(r) for r in sap_loans.rows("drawdown", sap_loans.customer_filter("drawdown", me), orderby="StartDate desc")]


def _finance(vendor_id, today):
    """sap_loans.finance with what the bell reads: each schedule line's overdue status, the overdue amount and the next due
    instalment (SAP's finance answer has no summary of its own)."""
    body = sap_loans.finance(vendor_id)
    schedule = []
    for line in body.get("schedule") or []:
        due = str(line.get("dueDate") or "")[:10]
        outstanding = float(line.get("outstanding") or 0)
        status = "overdue" if outstanding > 0 and due and due < today.isoformat() else line.get("status")
        schedule.append({**line, "dueDate": due, "status": status})
    unpaid = [line for line in schedule if float(line.get("outstanding") or 0) > 0]
    overdue = round(sum(float(line["outstanding"]) for line in unpaid if line["status"] == "overdue"), 2)
    upcoming = sorted((line for line in unpaid if line["status"] != "overdue" and line["dueDate"]), key=lambda line: line["dueDate"])
    next_due = None
    if upcoming:
        day = upcoming[0]["dueDate"]
        next_due = {"date": day, "total": round(sum(float(line["outstanding"]) for line in upcoming if line["dueDate"] == day), 2)}
    return {**body, "onboarded": True, "schedule": schedule, "summary": {"overdue": overdue or None, "nextDue": next_due}}


def _refund_requests(vendor_id):
    """The customer's refund requests in SAP (T054), in the shape refund_items reads. PROVISIONAL: a request's step history is not
    in SAP yet, so only its status and dates are read."""
    return [{"id": r.get("RefundReqId"), "status": r.get("Status"), "amount": float(r.get("Amount") or 0),
             "requestedAt": _stamp(r.get("RequestedAt")), "remark": r.get("Remarks"), "lines": [], "history": []}
            for r in sap_loans.rows("refund_req", f"CustomerId eq {sap_loans.q(vendor_id)}", top=200, orderby="RequestedAt desc")]


def _closure_requests(vendor_id):
    """The customer's loan-closure requests in SAP (T049), in the shape closure_items reads."""
    return [{"id": r.get("ClosureReqId"), "sanctionNo": r.get("SanctionNo"), "requestedAt": _stamp(r.get("RequestedAt")), "history": []}
            for r in sap_loans.rows("closure_req", f"CustomerId eq {sap_loans.q(vendor_id)}", top=200, orderby="RequestedAt desc")]


# --- refund and loan-closure requests (LAS) ---------------------------------------------------------------------------

def refund_items(requests, today):
    """The steps of the customer's refund requests LAS does not push (2026-11-24): the Maker sending one to the Checker, and the
    Checker not approving it. LAS pushes the request being initiated, an approval (the refund) and a decline itself."""
    items = []
    for r in requests or []:
        rid = r.get("id")
        if not rid:
            continue
        receipts = ", ".join(str(line.get("srNo") or line.get("receiptId")) for line in r.get("lines") or [] if line.get("srNo") or line.get("receiptId"))
        base = [r.get("amount") is not None and _money(r["amount"]), receipts and f"Receipt {receipts}", f"Refund reference {rid}"]
        when = {}
        for h in r.get("history") or []:
            if h.get("action") and h.get("at"):
                when[h["action"]] = h["at"]
        if when.get("Sent for approval"):
            on = _day(when["Sent for approval"])
            if _recent(on, today):
                item = _item(f"refund-{rid}-checker", "refunds", "checker", "pending", f"Your Refund Request {rid} has been sent to the checker for approval",
                             on, "/refunds", base, at=_at(when["Sent for approval"]))
                item["ref"], item["step"] = str(rid), "checker"  # left out once LAS pushes this very step (utils/notifications.js)
                items.append(item)
        if r.get("status") == "Rejected":
            at = when.get("Rejected") or r.get("requestedAt")
            on = _day(at)
            if _recent(on, today):
                reason = _remark(r.get("remark")) if r.get("remark") else None
                items.append(_item(f"refund-{rid}-rejected", "refunds", "rejected", "rejected", f"Your Refund Request {rid} was not approved",
                                   on, "/refunds", [*base, reason and f"Reason: {reason}"], at=_at(at)))
    return items


def closure_items(requests, today):
    """A loan-closure request the customer submitted: told at once, since LAS tells the customer only once its Maker initiates the
    closure (and again when the Checker decides)."""
    items = []
    for r in requests or []:
        rid = r.get("id")
        if not rid:
            continue
        at = next((h["at"] for h in r.get("history") or [] if h.get("action") == "Request submitted" and h.get("at")), r.get("requestedAt"))
        on = _day(at)
        if not _recent(on, today):
            continue
        sanction = r.get("sanctionNo")
        detail = [sanction and f"Sanction No. {sanction}", r.get("amount") is not None and f"Sanctioned {_money(r['amount'])}", f"Request reference {rid}"]
        items.append(_item(f"closure-{rid}-submitted", "closures", "maker", "pending",
                           f"Your Loan Closure Request{f' for Sanction {sanction}' if sanction else ''} has been submitted to LAS Maker for approval",
                           on, f"/loan-closure?request={rid}", detail, at=_at(at)))
    return items


def finance_items(finance, today):
    """Payments and dues from LAS's finance answer (customer-finance.mjs); with_stages False adds the sanction, drawdown and
    disbursement news the journey would otherwise tell (when the journey could not be read)."""
    items = []
    if not finance or not finance.get("onboarded"):
        return items
    for p in finance.get("payments") or []:
        status, on = p.get("status"), p.get("paymentDate") or ""
        ref = [p.get("reference") and f"Ref. {p['reference']}"]
        if status in ("confirmed", "allocated"):
            applied = max((a.get("appliedOn") or "" for a in p.get("allocations") or []), default="")
            on = max(on, applied)
            item = _item(f"payment-{p['receiptNo']}", "payments", "confirmed", "approved", f"Payment of {_money(p['amount'])} confirmed", on, "/payments", ref)
        elif status == "pending":
            item = _item(f"payment-{p['receiptNo']}-verifying", "payments", "verifying", "pending", f"Payment of {_money(p['amount'])} is being verified",
                         on, "/payments", ref)
        elif status in ("rejected", "cancelled"):
            word = "not accepted" if status == "rejected" else "cancelled"
            item = _item(f"payment-{p['receiptNo']}-{status}", "payments", "rejected", "rejected", f"Payment of {_money(p['amount'])} {word}", on, "/payments", ref)
        else:
            continue
        if _recent(item["on"], today):
            items.append(item)
        if status in ("confirmed", "allocated"):
            items += _allocation_items(p, today)
    summary = finance.get("summary") or {}
    overdue = summary.get("overdue")
    if overdue:
        first = min((line["dueDate"] for line in finance.get("schedule") or [] if line.get("status") == "overdue"), default=today.isoformat())
        items.append(_item(f"overdue-{first}", "repayments", "overdue", "overdue", f"{_money(overdue)} is overdue", first, "/repayments",
                           [f"Oldest due date {first}"], kind="action", pinned=True))
    nxt = summary.get("nextDue")
    if nxt and nxt.get("date") and nxt["date"] <= (today + timedelta(days=DUE_SOON_DAYS)).isoformat():
        items.append(_item(f"due-{nxt['date']}", "repayments", "due", "pending", f"{_money(nxt['total'])} due on {nxt['date']}", nxt["date"], "/repayments",
                           ["Principal, interest and charges as scheduled"], kind="action", pinned=True))
    return items


def _allocation_items(payment, today):
    """What the bank applied of one confirmed payment to the customer's dues, a notice per day it was applied (so a later
    re-allocation of the same payment is a new, unread item): "<amount> of payment <UTR> applied to your dues"."""
    by_day = {}
    for line in payment.get("allocations") or []:
        day = str(line.get("appliedOn") or "")[:10]
        if day:
            by_day[day] = by_day.get(day, 0) + (float(line.get("amount") or 0))
    ref = payment.get("reference")
    items = []
    for day, amount in by_day.items():
        if amount <= 0 or not _recent(day, today):
            continue
        items.append(_item(f"payment-{payment['receiptNo']}-alloc-{day}", "payments", "allocated", "approved",
                           f"{_money(round(amount, 2))} of your payment applied to your dues", day, "/payments",
                           [ref and f"Ref. {ref}", f"Receipt {payment['receiptNo']}"]))
    return items


# --- the feed ---------------------------------------------------------------------------------------------------------

def _read_ids(vendor_id):
    """The ids this customer has read (T035 read marks), or None when SAP cannot be read (logged)."""
    try:
        return sap_loans.read_marks(vendor_id)
    except sap_client.SapError as err:
        log.warning("NOTIFICATION_READ_STATE_UNAVAILABLE vendor=%s: %s", vendor_id, err.code)
        return None


def _iso_now():
    return customer_home._iso(datetime.now(timezone.utc))


def _feed(vendor_id, stage, today):
    """The items and the sources that could not be read."""
    items, unavailable = [], []

    def read(name, reader):
        found, ok = customer_home._read(name, reader)
        if not ok:
            unavailable.append(name)
        return found if ok else None

    records = read("onboarding", lambda: _onboarding_records(vendor_id, stage))
    if records is not None:
        items += onboarding_items(records, records["rejections"], stage, today)
    agreements = read("agreement", lambda: _agreement_reader(vendor_id))
    if agreements is not None:
        signing = agreement_items(agreements, stage, today)
        if any(i["kind"] == "action" for i in signing):
            # The agreement's own item asks for the signature; the application's stage need not ask again.
            items = [i for i in items if not i["id"].startswith("onb-now-agreement")]
        items += signing
    communications = read("communications", lambda: _communications(vendor_id))
    if communications is not None:
        items += communication_items(communications, today)
    if stage == auth.STAGE_ACTIVE:
        changes = read("change_request", lambda: _change_request_reader(vendor_id))
        if changes is not None:
            items += change_request_items(changes, today)
        finance = read("loans", lambda: _finance(vendor_id, today))
        if finance is not None:
            items += finance_items(finance, today)
        drawdowns = read("drawdowns", lambda: _drawdowns(vendor_id))
        if drawdowns is not None:
            items += drawdown_items(drawdowns, today)
        refunds = read("refund_requests", lambda: _refund_requests(vendor_id))
        if refunds is not None:
            items += refund_items(refunds, today)
        closures = read("closure_requests", lambda: _closure_requests(vendor_id))
        if closures is not None:
            items += closure_items(closures, today)
    # What needs the customer first, then the rest; newest first within each; at most MAX_ITEMS.
    unique = {}
    for item in items:
        unique.setdefault(item["id"], item)
    items = sorted(unique.values(), key=lambda i: (i["on"], i["_at"]), reverse=True)
    items.sort(key=lambda i: i["kind"] != "action")
    items = items[:MAX_ITEMS]
    for item in items:
        item["detail"] = [d for d in item["detail"] if d]
        item.pop("_at", None)
        item.pop("_pinned", None)
        item.pop("_info", None)
    return items, unavailable


def _communications(vendor_id):
    """The customer's communications in SAP (T033), newest first (imported here: notification_center imports this module)."""
    from portal.api.customer import notification_center
    return notification_center._communications(vendor_id, limit=MAX_ITEMS)


def communication_items(rows, today):
    """A communication LAS sent the customer recently (T033 SentAt): one bell item, id comm-<n>, the id its read mark is kept under
    in the Notification Center. PROVISIONAL: the bell does not yet compare against a 'last checked' time; it shows recent ones."""
    from portal.api.customer import notification_center
    items = []
    for row in rows or []:
        on = _day(row.get("sent_at"))
        if not _recent(on, today):
            continue
        items.append(_item(f"comm-{row['notification_id']}", "communications", "notice", "update", row.get("subject") or "New notice",
                           on, notification_center._record_link(row), [row.get("sent_to") and f"Sent to {row['sent_to']}"],
                           at=_at(row.get("sent_at"))))
    return items


def _items():
    return _feed(g.vendor["vendor_id"], g.vendor["stage"], date.today())


@bp.get("/vendors/me/notifications")
@auth.vendor_required()
def my_notifications():
    items, unavailable = _items()
    read = _read_ids(g.vendor["vendor_id"])
    for item in items:
        item["read"] = bool(read and item["id"] in read)
    return jsonify({"items": items, "unread": sum(not i["read"] for i in items), "readState": read is not None,
                    "unavailable": unavailable}), 200


def _mark_read(vendor_id, ids):
    """Record these notification ids as read (T035). Also called by the Notification Center's own mark-read, which called it without it
    being defined, so marking a notification read there failed. Raises sap_client.SapError."""
    sap_loans.mark_read(vendor_id, ids, _iso_now())


@bp.post("/vendors/me/notifications/read")
@auth.vendor_required()
def mark_read():
    data = request.get_json(silent=True) or {}
    vendor_id = g.vendor["vendor_id"]
    if data.get("all") is True:
        ids = [i["id"] for i in _items()[0]]
    else:
        ids = data.get("ids")
        if not isinstance(ids, list) or not ids or len(ids) > MAX_IDS or not all(isinstance(i, str) and _ID.match(i) for i in ids):
            return jsonify({"error": f"Send the ids to mark read (1 to {MAX_IDS})."}), 400
    already = _read_ids(vendor_id)
    if already is None:
        return jsonify({"error": "Read status can't be saved right now."}), 503
    new = [i for i in dict.fromkeys(ids) if i not in already]
    try:
        sap_loans.mark_read(vendor_id, new, _iso_now())
    except sap_client.SapError as err:
        log.warning("NOTIFICATION_MARK_READ_FAILED vendor=%s: %s", vendor_id, err.code)
        return jsonify({"error": "Read status can't be saved right now."}), 503
    return jsonify({"marked": len(new)}), 200
