"""Loan Closure requests a customer raises in the portal (2026-11-23).

The portal keeps no closure request of its own: SAP is the record. A request is shape-checked here and created in T049 (entity
LasClosureRequest, status REQUESTED) for LAS's maker, who initiates the closure (T021, linked by CustReqId) and whose checker decides it; SAP
numbers the request (CL-), writes the history and the closure.requested event. The customer sees Pending with Maker, Pending with Checker,
Approved or Rejected (with the reason), read back from T049 and T021. Once approved and done, the Loan Closure Letter and the No Dues
Certificate LAS sent are the PDFs of the customer's communications (T033 type closure, application_ref = the request's id, files T034); this
module lists them on the request, and they open through the Notification Center's own file route, so no PDF is kept twice.

Customer routes (signed in, active):
    GET  /vendors/me/loan-closure/options    {facilities, unavailable}   the customer's active loans, each `eligible` or with its `reason`
    GET  /vendors/me/loan-closure/requests   {requests, unavailable}     newest first, each with `documents` once approved
    POST /vendors/me/loan-closure/requests   {facilityId, note} -> 201 {request}; SAP's 4xx words pass through with their status; unreachable -> 503

The customer id is always the signed-in customer's, so a customer can only ever see or ask for their own loans.
PROVISIONAL: the T049/T021 property names and the eligibility rules (an approved sanction, no dues outstanding, no open request: LAS's own checks
also on principal and excess are not available to the portal; SAP's validations must refuse what the portal cannot see).
"""
import logging
import re
from datetime import datetime, timezone

from flask import Blueprint, g, jsonify, request

from portal.core import auth
from portal.integrations import sap_client
from portal.services import agreement_hold, rejections, sap_core, sap_loans

log = logging.getLogger(__name__)

bp = Blueprint("customer_loan_closure", __name__)

OBJ_TYPE = "CLOSURE_REQ"
RETURNED_TEXT = "Returned for correction"
MAX_NOTE = 200  # LAS's closure remark limit
SEND_FAILED = "Your loan closure request could not be sent right now. Please try again in a little while."
OPEN = ("REQUESTED", "INITIATED")
_FACILITY = re.compile(r"^[\w-]{1,40}$")
_CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")
CLOSURE_TEXT = {"01": "Pending with Checker", "02": "Approved", "03": "Rejected", "04": "Returned", "05": "Approved"}


class Invalid(ValueError):
    """A customer value that cannot be accepted; the message is shown to the customer."""


def validate(data):
    """The values for SAP (without the customer), or Invalid."""
    if not isinstance(data, dict):
        raise Invalid("Request body must be JSON.")
    facility = data.get("facilityId")
    if not isinstance(facility, str) or not _FACILITY.match(facility.strip()):
        raise Invalid("Choose the loan you want to close.")
    values = {"facilityId": facility.strip()}
    note = note_of(data)
    if note:
        values["note"] = note
    return values


def note_of(data):
    """The request's note, cleaned ("" when none), or Invalid."""
    note = data.get("note")
    if note is not None and not isinstance(note, str):
        raise Invalid("The note must be text.")
    note = re.sub(r"\s+", " ", _CONTROL.sub("", note or "")).strip()
    if len(note) > MAX_NOTE:
        raise Invalid(f"The note can be at most {MAX_NOTE} characters.")
    return note


def _facilities(customer, requests):
    """The customer's approved sanctions as facilities, each eligible or with the reason it is not."""
    dues = {}
    for row in sap_loans.rows("due", sap_loans.customer_filter("due", customer), top=500):
        item = sap_loans.due_item(row)
        dues[item["sanctionNo"]] = dues.get(item["sanctionNo"], 0.0) + item["outstanding"]
    open_for = {r.get("SanctionNo") for r in requests if str(r.get("Status") or "").upper() in OPEN}
    out = []
    for row in sap_loans.rows("sanction", sap_loans.customer_filter("sanction", customer) + " and Status eq '02'"):
        item = sap_loans.sanction_item(row)
        reason = None
        if item["sanctionNo"] in open_for:
            reason = "A closure request is already open for this loan."
        elif dues.get(item["sanctionNo"], 0.0) > 0:
            reason = "This loan still has dues to pay."
        out.append({"id": item["id"], "sanctionNo": item["sanctionNo"], "companyCode": item["companyCode"], "srNo": item["srNo"],
                    "currency": item["currency"], "eligible": reason is None, "reason": reason})
    return out


def _request_row(row, closure):
    status = str(row.get("Status") or "").upper()
    if status == "DECLINED":
        text, remark = "Rejected", row.get("Remarks")
    elif status == "INITIATED":
        code = str((closure or {}).get("Zstatus") or "01").zfill(2)
        text, remark = CLOSURE_TEXT.get(code, "Pending with Checker"), (closure or {}).get("ZapprRemarks")
    else:
        text, remark = "Pending with Maker", None
    return {"id": row.get("ClosureReqId"), "sanctionNo": row.get("SanctionNo"), "facilityId": f"{row.get('CompanyCode')}-{row.get('SrNo')}",
            "status": text, "note": row.get("Note") or None, "requestedAt": row.get("RequestedAt"), "reason": remark or None, "etag": row.get("@odata.etag")}


def _documents_by_request(customer_id):
    """{application_ref: [{index, fileName, size, notificationId}]}: the closure PDFs in this customer's communications. {} when they cannot be read."""
    try:
        comms = sap_loans.rows("comm", f"CustomerId eq {sap_loans.q(customer_id)} and CommType eq 'closure'", top=200)
        found = {}
        for comm in comms:
            atts = sap_loans.rows("comm_att", f"CommId eq {sap_loans.q(comm['CommId'])}", orderby="Seq asc", top=20)
            for att in atts:
                found.setdefault(comm.get("ApplicationRef"), []).append(
                    {"index": int(att.get("Seq") or 0), "fileName": att.get("FileName"), "size": att.get("SizeBytes"), "notificationId": f"comm-{comm['CommId']}"})
        return found
    except sap_client.SapError as err:
        log.warning("LOAN_CLOSURE_DOCUMENTS_UNAVAILABLE customer=%s: %s", customer_id, err.code)
        return {}


def _requests(customer):
    return sap_loans.rows("closure_req", sap_loans.customer_filter("closure_req", customer), orderby="RequestedAt desc", top=200) if customer.get("business_partner") else []


@bp.get("/vendors/me/loan-closure/options")
@auth.vendor_required(auth.STAGE_ACTIVE)
def closure_options():
    vendor_id = g.vendor["vendor_id"]
    try:
        customer = sap_loans.customer(vendor_id) or {}
        facilities = _facilities(customer, _requests(customer)) if customer.get("business_partner") else []
    except sap_client.SapError as err:
        log.warning("LOAN_CLOSURE_OPTIONS_SAP_UNAVAILABLE vendor=%s: %s", vendor_id, err.code)
        return jsonify({"facilities": [], "unavailable": True}), 200
    return jsonify({"facilities": facilities, "unavailable": False}), 200


@bp.get("/vendors/me/loan-closure/requests")
@auth.vendor_required(auth.STAGE_ACTIVE)
def my_closure_requests():
    vendor_id = g.vendor["vendor_id"]
    try:
        customer = sap_loans.customer(vendor_id) or {}
        rows = _requests(customer)
        out = []
        for row in rows:
            closure = None
            if str(row.get("Status") or "").upper() == "INITIATED":
                found = sap_loans.rows("closure", f"CustReqId eq {sap_loans.q(row.get('ClosureReqId'))}", top=1)
                closure = found[0] if found else None
            out.append(_request_row(row, closure))
        # An open round with the customer (T024, status 02) makes the request "Returned for correction", whatever its own status says: LAS moves
        # that itself. Keyed by the request's own id (LAS Central contract, 2026-12-07).
        rounds = rejections.open_rounds(OBJ_TYPE, [r["id"] for r in out])
        for row in out:
            round_ = rounds.get(row["id"])
            if round_:
                row.update(status=RETURNED_TEXT, reason=round_["overall_remark"] or row["reason"], pushback=rejections.pushback_view(round_))
    except sap_client.SapError as err:
        log.warning("LOAN_CLOSURE_REQUESTS_SAP_UNAVAILABLE vendor=%s: %s", vendor_id, err.code)
        return jsonify({"requests": [], "unavailable": True}), 200
    documents = _documents_by_request(vendor_id) if any(r["status"] == "Approved" for r in out) else {}
    for row in out:
        row["documents"] = documents.get(row["id"], []) if row["status"] == "Approved" else []
    return jsonify({"requests": out, "unavailable": False}), 200


@bp.post("/vendors/me/loan-closure/requests")
@auth.vendor_required(auth.STAGE_ACTIVE)
@agreement_hold.write_guard
@agreement_hold.signed_guard
def submit_closure_request():
    vendor_id = g.vendor["vendor_id"]
    try:
        values = validate(request.get_json(silent=True))
    except Invalid as err:
        return jsonify({"error": str(err)}), 400
    try:
        customer = sap_loans.customer(vendor_id) or {}
        facility = next((f for f in _facilities(customer, _requests(customer)) if f["id"] == values["facilityId"]), None) if customer.get("business_partner") else None
        if facility is None:
            return jsonify({"error": "Choose one of your loans to close."}), 409
        if not facility["eligible"]:
            return jsonify({"error": facility["reason"]}), 409
        created = sap_loans.post("closure_req", {
            "CompanyCode": facility["companyCode"], "SrNo": facility["srNo"], "SanctionNo": facility["sanctionNo"], "BusinessPartner": customer["business_partner"],
            "CustomerId": str(vendor_id), "Note": values.get("note", ""), "Status": "REQUESTED", "RequestedAt": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")})
    except sap_client.SapError as err:
        log.warning("LOAN_CLOSURE_REQUEST_SAP_FAILED vendor=%s: %s", vendor_id, err.code)
        payload, status = sap_loans.refusal(err, SEND_FAILED)
        return jsonify(payload), status
    row = _request_row(created, None) if isinstance(created, dict) and created else None
    try:
        sap_core.audit(OBJ_TYPE, (row or {}).get("id") or "", "requested", actor_role="customer", after={"facility": values["facilityId"]})
    except sap_client.SapError as err:
        log.warning("LOAN_CLOSURE_AUDIT_FAILED vendor=%s: %s", vendor_id, err.code)
    log.info("LOAN_CLOSURE_REQUEST_SUBMITTED vendor=%s id=%s", vendor_id, (row or {}).get("id"))
    return jsonify({"request": {**row, "documents": []} if row else None}), 201


@bp.put("/vendors/me/loan-closure/requests/<request_id>")
@auth.vendor_required(auth.STAGE_ACTIVE)
@agreement_hold.write_guard
@agreement_hold.signed_guard
def resubmit_closure_request(request_id):
    """A closure request LAS returned to the customer, corrected and sent again (LAS Central contract, 2026-12-07): only the note can change (the
    facility is fixed). It is the SAME request: T049 gets the note and its status back to REQUESTED, then the open round (CLOSURE_REQ, key = the
    request id) is closed with its resubmit action. 409 when the request has no open round or is not this customer's."""
    vendor_id = g.vendor["vendor_id"]
    not_returned = {"error": "This request is no longer waiting for your correction, so it can't be changed."}
    if not _FACILITY.match(request_id):
        return jsonify(not_returned), 409
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify({"error": "Request body must be JSON."}), 400
    try:
        note = note_of(data)
    except Invalid as err:
        return jsonify({"error": str(err)}), 400
    try:
        found = sap_loans.rows("closure_req", f"ClosureReqId eq {sap_loans.q(request_id)} and CustomerId eq {sap_loans.q(vendor_id)}", top=1)
        found = [r for r in found if str(r.get("Status")).upper() == "RETURNED"]   # LAS stores T049 status uppercase and reads any case
        round_ = rejections.open_round(OBJ_TYPE, request_id) if found else None
        if not found or round_ is None:
            return jsonify(not_returned), 409   # another customer's request answers as one that is not returned
        row = found[0]
        # The request first, the round's resubmit last (it closes the round, 03): a failure in between leaves the round open, to be sent again.
        sap_loans.patch("closure_req", f"(ClosureReqId={sap_loans.q(request_id)})", {"Note": note, "Status": "REQUESTED"}, row.get("@odata.etag") or "*")
        rejections.resubmit_round(OBJ_TYPE, request_id, round_["round_no"], round_.get("etag"))
        updated = _request_row({**row, "Note": note, "Status": "REQUESTED"}, None)
    except sap_client.SapError as err:
        log.warning("LOAN_CLOSURE_RESUBMIT_FAILED vendor=%s id=%s: %s", vendor_id, request_id, err.code)
        payload, status = sap_loans.refusal(err, SEND_FAILED)
        return jsonify(payload), status
    try:
        sap_core.audit(OBJ_TYPE, request_id, "resubmitted", actor_role="customer", after={"round": round_["round_no"]})
    except sap_client.SapError as err:
        log.warning("LOAN_CLOSURE_AUDIT_FAILED vendor=%s: %s", vendor_id, err.code)
    log.info("LOAN_CLOSURE_REQUEST_RESUBMITTED vendor=%s id=%s round=%s", vendor_id, request_id, round_["round_no"])
    return jsonify({"request": {**updated, "documents": []}}), 200
