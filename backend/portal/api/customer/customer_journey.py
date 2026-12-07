"""My loans: the signed-in customer's loan journey and documents, read from SAP.

Customer Central reads SAP OData directly (SAP-SCHEMA-PLAN §17.3 #8); LAS Central is not in the path. Once the customer is active and SAP
has a business partner for them, their sanctions (T001), drawdowns (T004) and LAS invoices (T010) are read for the customer's own id
only (services/sap_loans.py; the id is the signed-in one's, never taken from the request).

    GET /vendors/me/loans                                  the journey (an empty one before onboarding is approved)
    GET /vendors/me/loans/invoices                         the customer's LAS invoices (Invoice screen): SAP's invoice number,
                                                           amount, due date and posting status
    GET /vendors/me/loans/documents/<kind>/<doc_id>       a Sanction Memo or Drawdown Memo PDF (T015, from SAP DMS); inline to view,
                                                           ?download=1 to save it (Content-Disposition attachment)

SAP's documents are view and download only here: no portal route uploads, edits, replaces or deletes one. A failure is logged with its
reason and answered in plain words. The customer's own uploaded invoices are a retired feature and are gone.
"""
import logging
import re

from flask import Blueprint, Response, g, jsonify, request

from portal.core import auth
from portal.integrations import sap_client
from portal.services import sap_loans

log = logging.getLogger(__name__)

bp = Blueprint("customer_journey", __name__)

DOCUMENT_KINDS = ("sanction", "drawdown")
_DOC_ID = re.compile(r"^[\w.-]{1,40}$")
UNAVAILABLE = "Your loan details can't be loaded right now. Please try again in a little while."
NOT_FOUND = "We couldn't find that document."

# Kept so the modules that still name it (document / readiness code) read the same failure: it is the SAP client's error.
LasUnavailable = sap_client.SapError


def _unavailable(err):
    log.warning("MY_LOANS_UNAVAILABLE vendor=%s: %s", g.vendor["vendor_id"], getattr(err, "code", err))
    return jsonify({"error": UNAVAILABLE}), 503


def journey(vendor_id, stage):
    """The My loans answer for one customer (raises sap_client.SapError). Also read by the notification bell."""
    if stage != auth.STAGE_ACTIVE:
        return {"onboarded": False, "stage": stage, "steps": [], "sanctions": [], "drawdowns": [], "invoices": [], "invoicesAvailable": True}
    return {**sap_loans.journey(vendor_id, stage), "stage": stage}


@bp.get("/vendors/me/loans")
@auth.vendor_required()
def my_loans():
    try:
        return jsonify(journey(g.vendor["vendor_id"], g.vendor["stage"])), 200
    except sap_client.SapError as err:
        return _unavailable(err)


@bp.get("/vendors/me/loans/invoices")
@auth.vendor_required()
def my_las_invoices():
    """The invoices LAS's maker and checker issued to this customer; empty before onboarding is approved. Read only."""
    stage = g.vendor["stage"]
    if stage != auth.STAGE_ACTIVE:
        return jsonify({"onboarded": False, "stage": stage, "invoices": [], "invoicesAvailable": True, "statusAvailable": True}), 200
    try:
        body = sap_loans.journey(g.vendor["vendor_id"], stage)
    except sap_client.SapError as err:
        return _unavailable(err)
    return jsonify({"invoices": body["invoices"], "invoicesAvailable": body["invoicesAvailable"], "statusAvailable": True, "onboarded": True, "stage": stage}), 200


def _file_name(name, kind, doc_id):
    clean = re.sub(r"[^\w.-]+", "_", str(name or "")).strip("._")[:150] or f"{kind}_{doc_id}"
    return clean if clean.lower().endswith(".pdf") else f"{clean}.pdf"


def _drawdown_memo(vendor_id, doc_id):
    """(bytes, mime_type, file_name) of a Drawdown Memo, or None when SAP holds none for this customer and drawdown.

    The memo is not a T015 sanction document: LAS sends it as a notice (T033, DocKind "drawdown", DocId the drawdown's id) with its PDF
    in T034 / SAP DMS. Only this customer's own notices are read (sap_loans.comm_rows / comm_attachments)."""
    p, pa = sap_loans.P_COMM, sap_loans.P_COMM_ATT
    # Newest first: the drawdown's own notices (its steps have no PDF; the memo does), and the first one with a PDF is the memo.
    for notice in sap_loans.comm_rows(vendor_id, top=200, orderby=f"{p['sent_at']} desc"):
        if str(notice.get(p["doc_kind"]) or "") != "drawdown" or str(notice.get(p["doc_id"]) or "") != str(doc_id):
            continue
        for att in sap_loans.comm_attachments(vendor_id, notice.get(p["id"])):
            return sap_loans.dms_content("comm_att", att.get(pa["doc_number"]), att.get(pa["doc_version"]) or "00")
    return None


@bp.get("/vendors/me/loans/documents/<kind>/<doc_id>")
@auth.vendor_required(auth.STAGE_ACTIVE)
def my_loan_document(kind, doc_id):
    if kind not in DOCUMENT_KINDS or not _DOC_ID.match(doc_id):
        return jsonify({"error": NOT_FOUND}), 404
    try:
        if kind == "drawdown":
            found = _drawdown_memo(g.vendor["vendor_id"], doc_id)
            if found is None:
                return jsonify({"error": NOT_FOUND}), 404
            content, mime, name = found
        else:
            # The document must be one of this customer's own T015 rows: it is looked up in their sanctions' documents, never by id alone.
            own = next((d for d in sap_loans.sanction_documents(g.vendor["vendor_id"]) if str(d.get("DocNumber")).lstrip("0") == doc_id.lstrip("0")), None)
            if own is None:
                return jsonify({"error": NOT_FOUND}), 404
            content, mime, name = sap_loans.dms_content("sanction_doc", own["DocNumber"], own.get("DocVersion") or "00")
    except sap_client.SapError as err:
        if err.code == "NOT_FOUND":
            return jsonify({"error": NOT_FOUND}), 404
        return _unavailable(err)
    if not content.startswith(b"%PDF-"):
        log.warning("MY_LOANS_DOCUMENT_NOT_PDF vendor=%s doc=%s", g.vendor["vendor_id"], doc_id)
        return jsonify({"error": NOT_FOUND}), 404
    disposition = "attachment" if request.args.get("download") in ("1", "true") else "inline"
    return Response(content, status=200, mimetype="application/pdf", headers={
        "Content-Disposition": f'{disposition}; filename="{_file_name(name, kind, doc_id)}"',
        "Cache-Control": "private, no-store",
        "X-Content-Type-Options": "nosniff",
    })
