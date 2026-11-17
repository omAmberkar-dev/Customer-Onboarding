"""Supporting documents uploaded with the onboarding request (Azure Blob Storage, no database table).

Moved out of app.py (2026-11-17 restructure); behaviour unchanged."""
import logging
import hashlib
import os
import uuid
from pathlib import Path
from urllib.parse import quote, unquote

from azure.core.exceptions import AzureError
from azure.storage.blob import BlobServiceClient, ContentSettings
from flask import Blueprint, Response, g, jsonify, request
from mysql.connector import Error as MySQLError

from portal.core import auth
from portal.core.db import error_response, get_connection
from portal.services import agreement_hold, rejections
from portal.api import agreements
from portal.integrations.shared_services import _now_ist_text

log = logging.getLogger(__name__)
bp = Blueprint("documents", __name__)


# Supporting documents uploaded with an onboarding request, kept in the Azure Blob container named by
# AZURE_DOCS_BLOB_CONTAINER (no database table needed):
#   vendor_<id>/<type>_<random>.<ext>, with the original file name, type and upload time as blob metadata.
# Each type maps to how many files it accepts. Keep this in step with the portal's "Upload supporting documents".
DOCUMENT_TYPES = {
    "pan": ("PAN card", 1),
    "aadhaar": ("Aadhaar card", 1),
    "gstin": ("GST registration certificate", 1),
    "bank": ("Bank account proof", 1),
    "cin": ("CIN / certificate of incorporation", 1),
    "other": ("Other supporting document", 3),
}
DOCUMENT_MAX_BYTES = 5 * 1024 * 1024
DOCUMENT_MAX_PER_VENDOR = 16
# A file must actually start the way its extension says, so a renamed .exe is not accepted as a PDF.
DOCUMENT_SIGNATURES = {
    ".pdf": b"%PDF",
    ".png": b"\x89PNG\r\n\x1a\n",
    ".jpg": b"\xff\xd8\xff",
    ".jpeg": b"\xff\xd8\xff",
}
DOCUMENT_CONTENT_TYPES = {
    ".pdf": "application/pdf",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
}


def _docs_container():
    """The supporting-documents blob container, or None when Azure storage is not configured."""
    connection_string = os.getenv("AZURE_STORAGE_CONNECTION_STRING")
    container_name = os.getenv("AZURE_DOCS_BLOB_CONTAINER")
    if not connection_string or not container_name:
        return None
    return BlobServiceClient.from_connection_string(connection_string).get_container_client(container_name)


@bp.post("/vendors/<int:vendor_id>/documents")
@auth.vendor_required(auth.STAGE_DRAFT, auth.STAGE_RETURNED)
@agreement_hold.write_guard
def upload_vendor_documents(vendor_id):
    conn = cursor = None
    try:
        conn = get_connection()
        cursor = conn.cursor(dictionary=True)
        cursor.execute("SELECT vendor_id, status FROM vendor WHERE vendor_id = %s", (vendor_id,))
        vendor = cursor.fetchone()
    except MySQLError as err:
        return error_response(err)
    finally:
        if cursor is not None:
            cursor.close()
        if conn is not None:
            conn.close()

    if vendor is None:
        return jsonify({"error": "Customer not found"}), 404

    unknown = [key for key in request.files if key not in DOCUMENT_TYPES]
    if unknown:
        return jsonify({"error": "Unknown document type: " + ", ".join(unknown)}), 400

    # Check every file before saving any, so a bad one never leaves a half-uploaded set behind.
    staged = []
    digests = {}  # SHA-256 of each file -> its name: the same file attached twice (under any type) is refused
    for doc_type, (label, max_files) in DOCUMENT_TYPES.items():
        files = [item for item in request.files.getlist(doc_type) if item and item.filename]
        if len(files) > max_files:
            return jsonify({"error": f"{label}: attach at most {max_files} file(s)."}), 400
        for item in files:
            extension = Path(item.filename).suffix.lower()
            if extension not in DOCUMENT_SIGNATURES:
                return jsonify({"error": f"{label}: only PDF, JPG or PNG files are accepted."}), 400
            content = item.stream.read(DOCUMENT_MAX_BYTES + 1)
            if len(content) > DOCUMENT_MAX_BYTES:
                return jsonify({"error": f"{label}: each file must be 5 MB or smaller."}), 400
            if not content.startswith(DOCUMENT_SIGNATURES[extension]):
                return jsonify({"error": f"{label}: {item.filename} is not a valid {extension[1:].upper()} file."}), 400
            digest = hashlib.sha256(content).hexdigest()
            if digest in digests:
                return jsonify({"error": f"{label}: {item.filename} is the same file as {digests[digest]}. Attach each document once."}), 400
            digests[digest] = item.filename
            staged.append((doc_type, item.filename, extension, content))

    if not staged:
        return jsonify({"error": "No documents were attached."}), 400

    container = _docs_container()
    if container is None:
        return jsonify({"error": "Document storage is not configured."}), 503

    prefix = f"vendor_{vendor_id}/"
    uploaded_blobs = []
    saved = []
    try:
        existing_blobs = list(container.list_blobs(name_starts_with=prefix, include=["metadata"]))
        # Uploading a document type replaces what was uploaded for it (a vendor fixing a returned application), unless the request
        # says ?append=1: a type that takes several files (Other) then adds to what is there, up to its limit.
        append = request.args.get("append") in ("1", "true")
        if append:
            for doc_type, (label, max_files) in DOCUMENT_TYPES.items():
                incoming = sum(1 for item in staged if item[0] == doc_type)
                present = sum(1 for blob in existing_blobs if blob.name.startswith(f"{prefix}{doc_type}_"))
                if incoming and present + incoming > max_files:
                    return jsonify({"error": f"{label}: attach at most {max_files} file(s)."}), 400
        replaced_prefixes = set() if append else {f"{prefix}{doc_type}_" for doc_type, *_ in staged}
        replaced_blobs = [blob.name for blob in existing_blobs if replaced_prefixes and blob.name.startswith(tuple(replaced_prefixes))]
        # Signed agreements share the folder but are not uploads (see agreements.AGREEMENT_DOC_TYPE): they do not count against the cap.
        agreement_prefix = f"{prefix}{agreements.AGREEMENT_DOC_TYPE}_"
        kept_blobs = [blob for blob in existing_blobs if not blob.name.startswith(agreement_prefix)]
        if len(kept_blobs) - len(replaced_blobs) + len(staged) > DOCUMENT_MAX_PER_VENDOR:
            return jsonify({"error": "This request already has the maximum number of documents."}), 400
        # A file already on record (other than one this upload replaces) is refused, compared by the SHA-256 each upload keeps
        # in its metadata; files stored before the hash was kept have none and are not compared.
        for blob in kept_blobs:
            on_file = (getattr(blob, "metadata", None) or {}).get("sha256")
            if on_file in digests and blob.name not in replaced_blobs:
                held_as = unquote((blob.metadata or {}).get("original_name") or blob.name.rsplit("/", 1)[-1])
                return jsonify({"error": f"{digests[on_file]} is already uploaded (as {held_as}). Attach each document once."}), 409

        for doc_type, original_name, extension, content in staged:
            blob_name = f"{prefix}{doc_type}_{uuid.uuid4().hex[:12]}{extension}"
            uploaded_at = _now_ist_text()
            container.upload_blob(
                name=blob_name,
                data=content,
                overwrite=False,
                content_settings=ContentSettings(content_type=DOCUMENT_CONTENT_TYPES[extension]),
                # Blob metadata must be ASCII, so the original file name is percent-encoded.
                metadata={
                    "vendor_id": str(vendor_id),
                    "doc_type": doc_type,
                    "original_name": quote(original_name[:255], safe=""),
                    "uploaded_at": uploaded_at,
                    "sha256": hashlib.sha256(content).hexdigest(),
                },
            )
            uploaded_blobs.append(blob_name)
            saved.append({
                "type": doc_type,
                "original_name": original_name[:255],
                "blob_name": blob_name,
                "size": len(content),
                "uploaded_at": uploaded_at,
            })
    except AzureError:
        log.exception("Uploading supporting documents for vendor %s failed", vendor_id)
        # Do not leave half a set behind: remove whatever this request already stored.
        for blob_name in uploaded_blobs:
            try:
                container.delete_blob(blob_name)
            except AzureError:
                log.exception("Could not remove %s after a failed upload", blob_name)
        return jsonify({"error": "Unable to save the documents. Please try again."}), 502

    for blob_name in replaced_blobs:
        try:
            container.delete_blob(blob_name)
        except AzureError:
            log.exception("Could not remove the replaced document %s", blob_name)

    # A replaced document answers a "doc_<type>" flag on the open return.
    rejections.mark_fixed(vendor_id, [f"doc_{item['type']}" for item in saved])
    return jsonify({"documents": saved}), 201


def _documents_on_file(container, vendor_id):
    """The vendor's supporting documents in the container (agreements are not listed here). `blob_name` identifies one file."""
    documents = []
    for blob in container.list_blobs(name_starts_with=f"vendor_{vendor_id}/", include=["metadata"]):
        metadata = blob.metadata or {}
        if metadata.get("doc_type") == agreements.AGREEMENT_DOC_TYPE:
            continue  # agreements are listed on the Agreement screen, not with the supporting documents
        documents.append({
            "type": metadata.get("doc_type"),
            "original_name": unquote(metadata.get("original_name") or blob.name.rsplit("/", 1)[-1]),
            "size": blob.size,
            "uploaded_at": metadata.get("uploaded_at"),
            "blob_name": blob.name,
        })
    return documents


@bp.get("/vendors/me/documents")
@auth.vendor_required()
def list_my_documents():
    """The supporting documents already uploaded, so the form can show them and offer to replace or remove them."""
    vendor_id = g.vendor["vendor_id"]
    container = _docs_container()
    if container is None:
        return jsonify({"documents": [], "storage_configured": False}), 200
    try:
        documents = _documents_on_file(container, vendor_id)
    except AzureError:
        log.exception("Listing documents for vendor %s failed", vendor_id)
        return jsonify({"error": "Unable to load your documents right now."}), 502
    return jsonify({"documents": documents, "storage_configured": True}), 200


@bp.get("/vendors/me/documents/content")
@auth.vendor_required()
def my_document_content():
    """The bytes of one of the caller's own uploaded documents (?blob_name=..., the identifier from the listing), for the preview."""
    return _document_response(g.vendor["vendor_id"], (request.args.get("blob_name") or "").strip())


def _documents_for(vendor_id):
    """The vendor's supporting documents, or None when document storage is not configured."""
    container = _docs_container()
    return None if container is None else _documents_on_file(container, vendor_id)


def _document_response(vendor_id, blob_name):
    """One supporting document of this vendor as a response, or a JSON error (also used by the LAS integration)."""
    # Only a file directly inside the vendor's own folder can be named; anything else (another vendor, a path trick) is not found.
    folder = f"vendor_{vendor_id}/"
    if not blob_name.startswith(folder) or "/" in blob_name[len(folder):] or ".." in blob_name:
        return jsonify({"error": "Document not found."}), 404
    container = _docs_container()
    if container is None:
        return jsonify({"error": "Document storage is not configured."}), 503
    try:
        match = next((item for item in _documents_on_file(container, vendor_id) if item["blob_name"] == blob_name), None)
        if match is None:  # also excludes the agreement files, which are not listed with the supporting documents
            return jsonify({"error": "Document not found."}), 404
        content = container.get_blob_client(blob_name).download_blob().readall()
    except AzureError:
        log.exception("Reading a document for vendor %s failed", vendor_id)
        return jsonify({"error": "Unable to load the document right now."}), 502
    extension = Path(blob_name).suffix.lower()
    response = Response(content, mimetype=DOCUMENT_CONTENT_TYPES.get(extension, "application/octet-stream"))
    response.headers["Cache-Control"] = "private, no-store"
    response.headers["X-Content-Type-Options"] = "nosniff"
    return response


@bp.delete("/vendors/me/documents")
@auth.vendor_required(auth.STAGE_DRAFT, auth.STAGE_RETURNED)
@agreement_hold.write_guard
def delete_my_document():
    """Remove one uploaded supporting document ({doc_type, blob_name}, in the body or the query string)."""
    data = request.get_json(silent=True)
    data = data if isinstance(data, dict) else {}
    doc_type = str(data.get("doc_type") or request.args.get("doc_type") or "").strip()
    blob_name = str(data.get("blob_name") or request.args.get("blob_name") or "").strip()
    if doc_type not in DOCUMENT_TYPES:
        return jsonify({"error": "Unknown document type."}), 400
    vendor_id = g.vendor["vendor_id"]
    # Only this vendor's own file of that type can be named: nothing else in the container is reachable from here.
    if not blob_name.startswith(f"vendor_{vendor_id}/{doc_type}_") or "/" in blob_name[len(f"vendor_{vendor_id}/"):]:
        return jsonify({"error": "Document not found."}), 404
    container = _docs_container()
    if container is None:
        return jsonify({"error": "Document storage is not configured."}), 503
    try:
        documents = _documents_on_file(container, vendor_id)
        if not any(item["blob_name"] == blob_name and item["type"] == doc_type for item in documents):
            return jsonify({"error": "Document not found."}), 404
        container.delete_blob(blob_name)
        documents = [item for item in documents if item["blob_name"] != blob_name]
    except AzureError:
        log.exception("Removing a document for vendor %s failed", vendor_id)
        return jsonify({"error": "Unable to remove the document. Please try again."}), 502
    return jsonify({"documents": documents, "storage_configured": True}), 200
