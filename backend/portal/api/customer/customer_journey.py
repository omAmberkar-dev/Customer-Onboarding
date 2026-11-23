"""My loans: the signed-in customer's loan journey and documents, read from LAS (Loans Against Securities).

Once the customer is onboarded (vendor.status active) and LAS has created their SAP customer, LAS's maker and checker
carry the loan on in SAP: application, sanction, drawdowns, invoices. LAS answers for one customer at a time through its
customer journey API (Loans-Against-Securities server/controllers/customer-portal.controller.mjs), which this backend
calls server to server with the shared key in X-Portal-Key (PORTAL_JOURNEY_KEY, the same value in both .env files). The
browser never sees the key, and only ever asks about its own account: the vendor id is the signed-in one's.

    GET /vendors/me/loans                                  the journey (an empty one before onboarding is approved)
    GET /vendors/me/loans/invoices                         the customer's LAS invoices (Invoice screen): SAP's invoice number,
                                                           amount, due date and payment status (LAS customer-journey.mjs)
    GET /vendors/me/loans/documents/<kind>/<doc_id>       a Sanction Memo, Drawdown Memo or invoice PDF, streamed through;
                                                           inline to view, ?download=1 to save (Content-Disposition attachment)

LAS's documents are view and download only here: no portal route uploads, edits, replaces or deletes one.

Only the journey itself is passed on as LAS gave it (LAS already words it for the customer); any failure is logged here
with its reason and answered in plain words.
"""
import logging
import re

from flask import Blueprint, Response, g, jsonify, request, stream_with_context

from portal.core import auth
from portal.integrations import las_client

log = logging.getLogger(__name__)

bp = Blueprint("customer_journey", __name__)

DOCUMENT_KINDS = ("sanction", "drawdown", "invoice")
_DOC_ID = re.compile(r"^[\w-]{1,200}$")
UNAVAILABLE = "Your loan details can't be loaded right now. Please try again in a little while."
NOT_FOUND = "We couldn't find that document."


# The LAS client lives in portal/integrations/las_client.py (deployed LAS first, LAS_API_URL_FALLBACK next); these
# names are kept for the routes that call LAS through this module.
LasUnavailable = las_client.LasUnavailable


def _las(path, **kwargs):
    """GET {LAS}/api/customer-portal<path> with the shared key."""
    return las_client.get(path, **kwargs)


def _las_post(path, **kwargs):
    """POST {LAS}/api/customer-portal<path> with the shared key (e.g. json=...)."""
    return las_client.post(path, **kwargs)


def _las_put(path, **kwargs):
    """PUT {LAS}/api/customer-portal<path> with the shared key (e.g. json=...)."""
    return las_client.put(path, **kwargs)


def _unavailable(err):
    log.warning("MY_LOANS_UNAVAILABLE vendor=%s: %s", g.vendor["vendor_id"], err)
    return jsonify({"error": UNAVAILABLE}), 503


def _not_onboarded(stage):
    return {"onboarded": False, "stage": stage, "steps": [], "sanctions": [], "drawdowns": [], "invoices": [], "invoicesAvailable": True}


@bp.get("/vendors/me/loans")
@auth.vendor_required()
def my_loans():
    stage = g.vendor["stage"]
    # Before the customer is active LAS has no SAP customer for them, so there is nothing to ask.
    if stage != auth.STAGE_ACTIVE:
        return jsonify(_not_onboarded(stage)), 200
    try:
        response = _las("/journey", params={"portalId": g.vendor["vendor_id"]})
    except LasUnavailable as err:
        return _unavailable(err)
    try:
        journey = response.json() if response.status_code == 200 else None
    except ValueError:
        journey = None
    if not isinstance(journey, dict):
        return _unavailable(f"LAS answered HTTP {response.status_code} ({response.headers.get('Content-Type', '')})")
    return jsonify({**journey, "stage": stage}), 200


@bp.get("/vendors/me/loans/invoices")
@auth.vendor_required()
def my_las_invoices():
    """The invoices LAS's maker and checker issued to this customer, as LAS words them; empty before onboarding is approved.
    Read only: the portal never creates, edits or deletes one, and the customer's own uploaded invoices stay at /invoices."""
    stage = g.vendor["stage"]
    if stage != auth.STAGE_ACTIVE:
        return jsonify({"onboarded": False, "stage": stage, "invoices": [], "invoicesAvailable": True, "statusAvailable": True}), 200
    try:
        response = _las("/invoices", params={"portalId": g.vendor["vendor_id"]})
    except LasUnavailable as err:
        return _unavailable(err)
    try:
        body = response.json() if response.status_code == 200 else None
    except ValueError:
        body = None
    if not isinstance(body, dict) or not isinstance(body.get("invoices"), list):
        return _unavailable(f"LAS answered HTTP {response.status_code} ({response.headers.get('Content-Type', '')}) for the invoices")
    return jsonify({**body, "stage": stage}), 200


_FILE_NAME = re.compile(r'filename\*?=(?:UTF-8\'\')?"?([^";]+)"?', re.I)


def _file_name(disposition, kind, doc_id):
    """LAS's name for the file (letters, digits, . _ - only), else <kind>_<doc id>.pdf."""
    match = _FILE_NAME.search(disposition or "")
    name = re.sub(r"[^\w.-]+", "_", match.group(1).strip())[:150].strip("._") if match else ""
    if not name:
        name = f"{kind}_{doc_id}"
    return name if name.lower().endswith(".pdf") else f"{name}.pdf"


@bp.get("/vendors/me/loans/documents/<kind>/<doc_id>")
@auth.vendor_required(auth.STAGE_ACTIVE)
def my_loan_document(kind, doc_id):
    if kind not in DOCUMENT_KINDS or not _DOC_ID.match(doc_id):
        return jsonify({"error": NOT_FOUND}), 404
    try:
        response = _las(f"/documents/{kind}/{doc_id}", params={"portalId": g.vendor["vendor_id"]}, stream=True)
    except LasUnavailable as err:
        return _unavailable(err)
    if response.status_code == 404:
        response.close()
        return jsonify({"error": NOT_FOUND}), 404
    if response.status_code != 200 or not response.headers.get("Content-Type", "").startswith("application/pdf"):
        response.close()
        return _unavailable(f"LAS answered HTTP {response.status_code} ({response.headers.get('Content-Type', '')}) for {kind} {doc_id}")

    def chunks():
        try:
            yield from response.iter_content(chunk_size=64 * 1024)
        finally:
            response.close()

    disposition = "attachment" if request.args.get("download") in ("1", "true") else "inline"
    headers = {
        "Content-Disposition": f'{disposition}; filename="{_file_name(response.headers.get("Content-Disposition"), kind, doc_id)}"',
        "Cache-Control": "private, no-store",
        "X-Content-Type-Options": "nosniff",
    }
    if response.headers.get("Content-Length"):
        headers["Content-Length"] = response.headers["Content-Length"]
    return Response(stream_with_context(chunks()), status=200, mimetype="application/pdf", headers=headers)
