"""The signed-in customer's KYC / onboarding documents as LAS (Loans Against Securities) holds them in SAP DMS, read only.

LAS keeps a customer's documents in SAP DMS, each linked to the customer's request (ZFS_LAS_WEB_T009) in ZFS_LAS_WEB_T017.
Once the customer is onboarded (vendor.status active) and LAS's checker has created their SAP customer, LAS answers for that
one customer through its customer portal API (Loans-Against-Securities server/controllers/customer-portal-documents
.controller.mjs), which this backend calls server to server with the shared key in X-Portal-Key (customer_journey._las).
The vendor id sent is always the signed-in one's, so a customer only ever sees their own files.

    GET /vendors/me/las-documents                               {"onboarded", "documents": [...], "stage"}
    GET /vendors/me/las-documents/<doc_id>/content?disposition=inline|attachment   one file, streamed through

The documents uploaded with the onboarding application stay where they are (the portal database until LAS approves them, GET /vendors/me/documents); nothing
here uploads to, replaces in or removes from LAS. Any failure is logged with its reason and answered in plain words.
"""
import logging
import re

from flask import Blueprint, Response, g, jsonify, request, stream_with_context

from portal.core import auth
from portal.api.customer.customer_journey import LasUnavailable, _las

log = logging.getLogger(__name__)

bp = Blueprint("customer_documents", __name__)

UNAVAILABLE = "Your documents can't be loaded right now. Please try again in a little while."
NOT_FOUND = "We couldn't find that document."
_DOC_ID = re.compile(r"^\d{1,25}$")
# What a browser shows without running anything; any other type is only ever a download.
INLINE_TYPES = ("application/pdf", "image/png", "image/jpeg")
FIELDS = ("id", "docType", "typeLabel", "fileName", "mimeType", "size", "version", "uploadedOn", "changedOn")


def _unavailable(err):
    log.warning("LAS_DOCUMENTS_UNAVAILABLE vendor=%s: %s", g.vendor["vendor_id"], err)
    return jsonify({"error": UNAVAILABLE}), 503


def _document(item):
    """Only the fields the screen uses, whatever else LAS may add."""
    doc = {key: item.get(key) for key in FIELDS}
    doc["id"] = str(doc["id"] or "")
    doc["heldBy"] = "LAS"
    return doc


@bp.get("/vendors/me/las-documents")
@auth.vendor_required()
def my_las_documents():
    stage = g.vendor["stage"]
    # Before the customer is active LAS has no SAP customer (and so no request) for them: nothing to ask.
    if stage != auth.STAGE_ACTIVE:
        return jsonify({"onboarded": False, "documents": [], "stage": stage}), 200
    try:
        response = _las("/kyc-documents", params={"portalId": g.vendor["vendor_id"]})
    except LasUnavailable as err:
        return _unavailable(err)
    try:
        body = response.json() if response.status_code == 200 else None
    except ValueError:
        body = None
    if not isinstance(body, dict) or not isinstance(body.get("documents"), list):
        return _unavailable(f"LAS answered HTTP {response.status_code} ({response.headers.get('Content-Type', '')})")
    documents = [_document(item) for item in body["documents"] if isinstance(item, dict) and _DOC_ID.match(str(item.get("id") or ""))]
    return jsonify({"onboarded": bool(body.get("onboarded")), "documents": documents, "stage": stage}), 200


@bp.get("/vendors/me/las-documents/<doc_id>/content")
@auth.vendor_required(auth.STAGE_ACTIVE)
def my_las_document_content(doc_id):
    if not _DOC_ID.match(doc_id):
        return jsonify({"error": NOT_FOUND}), 404
    disposition = "attachment" if request.args.get("disposition") == "attachment" else "inline"
    vendor_id = g.vendor["vendor_id"]
    try:
        response = _las("/kyc-documents/content", params={"portalId": vendor_id, "docNumber": doc_id, "disposition": disposition}, stream=True)
    except LasUnavailable as err:
        return _unavailable(err)
    if response.status_code == 404:
        response.close()
        return jsonify({"error": NOT_FOUND}), 404
    if response.status_code != 200:
        response.close()
        return _unavailable(f"LAS answered HTTP {response.status_code} for document {doc_id}")
    mimetype = response.headers.get("Content-Type", "").split(";")[0].strip().lower()
    inline = disposition == "inline" and mimetype in INLINE_TYPES
    if not inline:
        mimetype = "application/octet-stream"
    # LAS names the file; only the disposition type is decided here.
    named = response.headers.get("Content-Disposition", "")
    filename = named.split(";", 1)[1].strip() if ";" in named else f'filename="document-{doc_id}"'
    log.info("LAS_DOCUMENT_VIEWED vendor=%s document=%s disposition=%s", vendor_id, doc_id, "inline" if inline else "attachment")

    def chunks():
        try:
            yield from response.iter_content(chunk_size=64 * 1024)
        finally:
            response.close()

    headers = {
        "Content-Disposition": f"{'inline' if inline else 'attachment'}; {filename}",
        "Cache-Control": "private, no-store",
        "X-Content-Type-Options": "nosniff",
    }
    if response.headers.get("Content-Length"):
        headers["Content-Length"] = response.headers["Content-Length"]
    return Response(stream_with_context(chunks()), status=200, mimetype=mimetype, headers=headers)
