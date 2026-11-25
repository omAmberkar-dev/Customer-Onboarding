"""Supporting documents uploaded with the onboarding request, kept in the portal database (document_store.py).

Not in blob storage any more (2026-11-20): each file is a row of `onboarding_document` (onboarding_document.sql), validated as before
(PDF, JPG or PNG, at most 5 MB, real content for its extension), and held with the application until LAS's checker approves it.
Before the customer submits, the files are a draft hold here. At Submit the portal pushes them to LAS (push_documents_to_las, when
PORTAL_PUSH_DOCUMENTS_TO_LAS is on) and drops their bytes (release_pushed), keeping only each file's record so the form still lists it;
LAS holds them through the maker's and checker's review and stores them in SAP at the checker's approval. While a file's bytes are
still here (not pushed, or pushing is off), GET /las/applications/<id> serves them too (documents_for_las: content_base64). After the
approval release_documents removes what is left."""
import base64
import logging
import hashlib
import os
import uuid
from pathlib import Path
from urllib.parse import quote, unquote

from flask import Blueprint, Response, g, jsonify, request
from mysql.connector import Error as MySQLError

from portal.core import auth
from portal.core.db import error_response, get_connection
from portal.services import agreement_hold, document_checklist, key_individuals, rejections
from portal.services.document_store import ContentSettings, DbContainer, StorageError
from portal.api.customer import agreements
from portal.integrations.shared_services import _now_ist_text

log = logging.getLogger(__name__)
bp = Blueprint("documents", __name__)


# Supporting documents uploaded with an onboarding request, kept in the onboarding_document table (document_store.py), each under a unique
# name, vendor_<id>/<type>_<random>.<ext>, with the original file name, type, upload time and SHA-256 kept beside it.
# Each type maps to how many files it accepts. Keep this in step with the portal's "Upload supporting documents".
# The ids (and labels) come from document_requirements.json, shared exactly with LAS (the six first ones unchanged: pan, aadhaar, gstin, bank, cin,
# other); each takes one file, "other" three.
DOCUMENT_TYPES = {doc_id: (spec["label"], int(spec.get("max_files", 1))) for doc_id, spec in document_checklist.CONFIG["types"].items()}
DOCUMENT_MAX_BYTES = 5 * 1024 * 1024
# One identity kit per key individual (up to 20) and the signatory's, besides the entity's own and the banking documents.
DOCUMENT_MAX_PER_VENDOR = 150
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


class DocumentPushError(Exception):
    """The documents could not be sent to LAS; the message is for the log, the route answers the customer in plain words."""


def push_enabled():
    """Whether Submit sends the documents to LAS (LAS must have PUT /api/customer-portal/portal-applications/<id>/documents)."""
    return os.getenv("PORTAL_PUSH_DOCUMENTS_TO_LAS", "").strip().lower() in ("1", "true", "yes", "on")


def _docs_container():
    """Where the documents are kept: the portal database (never blob storage). Always available; a database problem is a StorageError."""
    return DbContainer()


@bp.post("/vendors/<int:vendor_id>/documents")
@auth.vendor_required(auth.STAGE_DRAFT, auth.STAGE_RETURNED)
@agreement_hold.write_guard
def upload_vendor_documents(vendor_id):
    conn = cursor = None
    try:
        conn = get_connection()
        cursor = conn.cursor(dictionary=True)
        cursor.execute("SELECT * FROM vendor WHERE vendor_id = %s", (vendor_id,))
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
    # A returned application takes only the documents LAS's return names (Required Changes, "doc_<type>").
    if g.vendor["stage"] == auth.STAGE_RETURNED:
        asked = rejections.open_field_keys(g.vendor["vendor_id"])
        not_asked = [key for key in request.files if request.files.getlist(key) and f"doc_{key}" not in asked]
        if not_asked:
            return jsonify({"error": "Only the documents our team asked you to correct can be changed: " + ", ".join(not_asked) + " was not."}), 403
    # Who the file is about: "" (the customer itself; also when omitted, so older clients behave as before), "signatory" or "ki:<PAN>". It must be a
    # holder of the customer's checklist whose group takes the type: a director's file cannot be filed under the company.
    holder = str(request.form.get("holder") or request.args.get("holder") or "").strip()
    if len(holder) > 20 or (holder and not document_checklist.HOLDER_RE.match(holder)):
        return jsonify({"error": "Invalid document holder"}), 400
    if holder:
        try:
            result = checklist_for(vendor, vendor_id, [])
        except (StorageError, key_individuals.KeyIndividualsUnavailable):
            log.exception("Reading the checklist of vendor %s failed", vendor_id)
            return jsonify({"error": "Unable to save the documents. Please try again."}), 502
        for doc_type in {key for key in request.files if request.files.getlist(key)}:
            if document_checklist.holder_error(result, doc_type, holder):
                return jsonify({"error": "Invalid document holder"}), 400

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
                present = sum(1 for blob in existing_blobs if (blob.metadata or {}).get("doc_type") == doc_type and _slot(blob.metadata or {}) == _slot({"holder": holder}))
                if incoming and present + incoming > max_files:
                    return jsonify({"error": f"{label}: attach at most {max_files} file(s)."}), 400
        # A replacement is the same type AND the same holder ("" and "signatory" are one slot): a director's PAN card never replaces another's.
        replaced_types = set() if append else {doc_type for doc_type, *_ in staged}
        replaced_blobs = [
            blob.name for blob in existing_blobs
            if (getattr(blob, "metadata", None) or {}).get("doc_type") in replaced_types
            and _slot(blob.metadata or {}) == _slot({"holder": holder})
        ]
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
                    "holder": holder,
                },
            )
            uploaded_blobs.append(blob_name)
            saved.append({
                "type": doc_type,
                "original_name": original_name[:255],
                "blob_name": blob_name,
                "size": len(content),
                "uploaded_at": uploaded_at,
                "holder": holder,
            })
    except StorageError:
        log.exception("Uploading supporting documents for vendor %s failed", vendor_id)
        # Do not leave half a set behind: remove whatever this request already stored.
        for blob_name in uploaded_blobs:
            try:
                container.delete_blob(blob_name)
            except StorageError:
                log.exception("Could not remove %s after a failed upload", blob_name)
        return jsonify({"error": "Unable to save the documents. Please try again."}), 502

    for blob_name in replaced_blobs:
        try:
            container.delete_blob(blob_name)
        except StorageError:
            log.exception("Could not remove the replaced document %s", blob_name)

    # A replaced document answers a "doc_<type>" flag on the open return.
    rejections.mark_fixed(vendor_id, [f"doc_{item['type']}" for item in saved])
    return jsonify({"documents": saved}), 201


def _slot(metadata):
    """The slot a file's holder is: "" and "signatory" are one (a legacy un-held file fills the signatory's kit, a corrected upload replaces it)."""
    holder = str((metadata or {}).get("holder") or "")
    return "" if holder == "signatory" else holder


def _vendor_row(vendor_id):
    """The customer's own row (its type, legal entity type, GSTIN and registration number decide what is asked), {} when it cannot be read."""
    conn = get_connection()
    try:
        cursor = conn.cursor(dictionary=True)
        cursor.execute("SELECT * FROM vendor WHERE vendor_id = %s", (vendor_id,))
        return cursor.fetchone() or {}
    finally:
        conn.close()


def checklist_for(vendor, vendor_id, documents=None, entity=None):
    """The customer's document checklist (document_checklist.checklist): its groups by holder, what is missing and what each group's picker offers."""
    # The legal entity type is not a vendor column: it is kept with the key individuals (audit_log, key_individuals.py).
    chosen = key_individuals.entity_type_of(entity) if entity else ""
    vendor = {**(vendor or {}), "legal_entity_type": chosen or key_individuals.load_entity(vendor_id)}
    people = key_individuals.load(vendor_id)
    on_file = documents if documents is not None else (_documents_for(vendor_id) or [])
    return document_checklist.checklist(vendor, people, on_file)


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
            "holder": str(metadata.get("holder") or ""),
            "held": getattr(blob, "held", True),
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
    except StorageError:
        log.exception("Listing documents for vendor %s failed", vendor_id)
        return jsonify({"error": "Unable to load your documents right now."}), 502
    body = {"documents": documents, "storage_configured": True}
    # The checklist: the groups (the entity's own, each key individual's, the signatory's, banking) and what is missing in each. Best effort: the
    # list of files itself never waits on it.
    try:
        # ?legal_entity_type= lets the form ask about a type it has chosen but not saved yet (autosave lags a moment behind the dropdown).
        body["checklist"] = checklist_for(_vendor_row(vendor_id), vendor_id, documents, entity=request.args.get("legal_entity_type"))
    except Exception:  # noqa: BLE001
        log.exception("Building the document checklist for vendor %s failed", vendor_id)
    return jsonify(body), 200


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
        if not match["held"]:
            return jsonify({"error": "This document was sent to the bank with your application and can't be previewed here."}), 404
        content = container.get_blob_client(blob_name).download_blob().readall()
    except StorageError:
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
    if g.vendor["stage"] == auth.STAGE_RETURNED and f"doc_{doc_type}" not in rejections.open_field_keys(vendor_id):
        return jsonify({"error": "Only the documents our team asked you to correct can be changed."}), 403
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
    except StorageError:
        log.exception("Removing a document for vendor %s failed", vendor_id)
        return jsonify({"error": "Unable to remove the document. Please try again."}), 502
    return jsonify({"documents": documents, "storage_configured": True}), 200


def documents_for_las(vendor_id):
    """The application's documents as LAS reads them (GET /las/applications/<id>) and as Submit pushes them: one entry per uploaded
    file, each with its bytes while the portal still holds them.
        {id, type, doc_type, original_name, size, content_base64}
    A file already pushed to LAS (its bytes released) is listed without content_base64: LAS holds it, and a push is the full list, so
    LAS keeps what it holds, stores what is new and drops what is no longer listed.
    id is stable (the file's own unique name without its folder or extension); type is the document type's name as SAP's customer
    document types are named (PAN card, Aadhaar card, ...); doc_type its SAP code (D01 PAN card, D02 Aadhaar card, D03 GST registration
    certificate, D04 bank account proof, D05 CIN, D06 other); size is the decoded length of content_base64, which is standard
    base64 with padding. Raises StorageError when a file cannot be read: LAS must not approve on a list that is missing one."""
    from portal.api.las.document_sync import LAS_TYPES  # the portal types as SAP's document type codes

    container = _docs_container()
    documents = []
    for item in _documents_on_file(container, vendor_id):
        if item["type"] not in DOCUMENT_TYPES:
            continue
        entry = {
            "id": Path(item["blob_name"]).stem,
            "type": DOCUMENT_TYPES[item["type"]][0],
            # SAP's code where SAP has one (D01-D06, as before); else the shared type id (passport, partnership_deed, ...) which LAS files under D06.
            "doc_type": LAS_TYPES.get(item["type"]) or item["type"],
            "original_name": item["original_name"],
            "size": item["size"],
        }
        if item.get("holder"):
            entry["holder"] = item["holder"]  # "signatory" or "ki:<PAN>"; absent for the customer's own documents
        if item["held"]:
            content = container.get_blob_client(item["blob_name"]).download_blob().readall()
            entry["size"] = len(content)
            entry["content_base64"] = base64.b64encode(content).decode("ascii")
        documents.append(entry)
    return documents


def push_documents_to_las(vendor_id, round_no):
    """Sends the application's documents to LAS: PUT {LAS}/api/customer-portal/portal-applications/<id>/documents
    {"round": n, "documents": [documents_for_las entries]}. LAS answers 2xx once it holds them (see docs/LAS-DOCUMENT-PUSH.md).
    Raises DocumentPushError when it did not; nothing is released then. Idempotent: pushing the same list again changes nothing."""
    from portal.integrations import las_client

    try:
        payload = {"round": round_no, "documents": documents_for_las(vendor_id)}
        response = las_client.put(f"/portal-applications/{vendor_id}/documents", json=payload)
    except (StorageError, las_client.LasUnavailable) as err:
        raise DocumentPushError(str(err)) from err
    if not response.ok:
        raise DocumentPushError(f"LAS answered HTTP {response.status_code}: {(response.text or '')[:200]}")
    return len(payload["documents"])


def release_pushed(vendor_id):
    """Drops the bytes of every file LAS now holds, keeping each file's record. Returns how many."""
    container = _docs_container()
    names = [item["blob_name"] for item in _documents_on_file(container, vendor_id) if item["type"] in DOCUMENT_TYPES and item["held"]]
    for name in names:
        container.release_blob(name)
    return len(names)


def release_documents(vendor_id):
    """Deletes the application's uploaded files once LAS's checker has approved it and LAS has copied them into SAP. Returns how many."""
    container = _docs_container()
    names = [item["blob_name"] for item in _documents_on_file(container, vendor_id) if item["type"] in DOCUMENT_TYPES]
    for name in names:
        container.delete_blob(name)
    return len(names)
