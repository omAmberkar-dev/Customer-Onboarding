"""The signed-in customer's approved KYC / onboarding documents as SAP holds them (T017 State A, bytes in DMS), read only.

Once the customer is onboarded (active) the documents the checker approved are T017 rows in state A, each linked to the customer's request. The
portal reads them from SAP itself (services/sap_documents.py): a customer only ever sees their own files, because every read names the signed-in
customer's own RequestID.

    GET /vendors/me/las-documents                               {"onboarded", "documents": [...], "stage"}
    GET /vendors/me/las-documents/<doc_id>/content?disposition=inline|attachment   one file

The documents of an application still under review stay at GET /vendors/me/documents (T017 drafts and submitted files); nothing here uploads to,
replaces in or removes from SAP. Any failure is logged with its reason and answered in plain words.
"""
import logging
import re
from pathlib import Path

from flask import Blueprint, Response, g, jsonify, request

from portal.core import auth
from portal.integrations import sap_client
from portal.services import document_checklist, sap_documents

log = logging.getLogger(__name__)

bp = Blueprint("customer_documents", __name__)

UNAVAILABLE = "Your documents can't be loaded right now. Please try again in a little while."
NOT_FOUND = "We couldn't find that document."
_DOC_ID = re.compile(r"^\d{1,25}$")
# What a browser shows without running anything; any other type is only ever a download.
INLINE_TYPES = ("application/pdf", "image/png", "image/jpeg")
FIELDS = ("id", "docType", "typeLabel", "fileName", "mimeType", "size", "version", "uploadedOn", "changedOn")


def _unavailable(err):
    log.warning("SAP_DOCUMENTS_UNAVAILABLE customer=%s: %s", g.vendor["vendor_id"], err)
    return jsonify({"error": UNAVAILABLE}), 503


def _document(item):
    """Only the fields the screen uses, from a T017 row as sap_documents.list_for_customer shapes it."""
    return {
        "id": item["blob_name"], "docType": item["doc_type_code"], "typeLabel": document_checklist.label_of(item["type"]) if item["type"] else "",
        "fileName": item["original_name"],
        "mimeType": sap_documents.DOCUMENT_CONTENT_TYPES.get(Path(item["original_name"] or "").suffix.lower()), "size": item["size"], "version": item["version"],
        "uploadedOn": item["uploaded_at"], "changedOn": None, "heldBy": "SAP",
    }


@bp.get("/vendors/me/las-documents")
@auth.vendor_required()
def my_las_documents():
    stage = g.vendor["stage"]
    # Before the customer is active nothing has been approved: the application's own files are at /vendors/me/documents.
    if stage != auth.STAGE_ACTIVE:
        return jsonify({"onboarded": False, "documents": [], "stage": stage}), 200
    try:
        items = sap_documents.list_for_customer(g.vendor["vendor_id"], states=("A",))
    except sap_documents.StorageError as err:
        return _unavailable(err)
    documents = [_document(item) for item in items if _DOC_ID.match(item["blob_name"])]
    return jsonify({"onboarded": True, "documents": documents, "stage": stage}), 200


@bp.get("/vendors/me/las-documents/<doc_id>/content")
@auth.vendor_required(auth.STAGE_ACTIVE)
def my_las_document_content(doc_id):
    if not _DOC_ID.match(doc_id):
        return jsonify({"error": NOT_FOUND}), 404
    disposition = "attachment" if request.args.get("disposition") == "attachment" else "inline"
    vendor_id = g.vendor["vendor_id"]
    try:
        item = sap_documents.find(vendor_id, doc_id, states=("A",))
        if item is None:
            return jsonify({"error": NOT_FOUND}), 404
        content, mime_type, name = sap_documents.content(vendor_id, doc_id)
    except LookupError:
        return jsonify({"error": NOT_FOUND}), 404
    except (sap_documents.StorageError, sap_client.SapError) as err:
        return _unavailable(err)
    mimetype = (mime_type or "").split(";")[0].strip().lower()
    inline = disposition == "inline" and mimetype in INLINE_TYPES
    if not inline:
        mimetype = "application/octet-stream"
    log.info("SAP_DOCUMENT_VIEWED customer=%s document=%s disposition=%s", vendor_id, doc_id, "inline" if inline else "attachment")
    headers = {
        "Content-Disposition": f"{'inline' if inline else 'attachment'}; filename=\"{(name or item['original_name'] or 'document-' + doc_id).replace(chr(34), '')}\"",
        "Cache-Control": "private, no-store",
        "X-Content-Type-Options": "nosniff",
        "Content-Length": str(len(content)),
    }
    return Response(content, status=200, mimetype=mimetype, headers=headers)
