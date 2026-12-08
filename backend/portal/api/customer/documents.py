"""Supporting documents uploaded with the onboarding request: the customer's documents in SAP (T017 + DMS, services/sap_documents.py).

Each file goes to SAP DMS the moment it is uploaded and is registered in T017 as a draft (State D); the portal keeps nothing. The browser
contract is unchanged: multipart upload, a binary preview, `blob_name` as the identifier of one file (now the DMS DocNumber). The checks are
the ones the portal always made (PDF, JPG or PNG, at most 5 MB, real content for its extension, the same file once, per-slot and
per-customer limits). Submit moves the drafts to submitted inside SAP's submit action; LAS reads T017 itself, so there is nothing to push,
hold or release here.

A returned application takes only the documents the open return names ("doc_<type>"); SAP's return guard marks them fixed.
"""
import hashlib
import logging
from pathlib import Path

from flask import Blueprint, Response, g, jsonify, request

from portal.core import auth
from portal.integrations import sap_client
from portal.integrations.shared_services import _now_ist_text
from portal.services import agreement_hold, document_checklist, key_individuals, rejections, sap_customers, sap_dms, sap_documents
from portal.services.sap_documents import (  # noqa: F401  (re-exported: other modules and tests name them here)
    DOCUMENT_CONTENT_TYPES, DOCUMENT_MAX_BYTES, DOCUMENT_MAX_PER_VENDOR, DOCUMENT_SIGNATURES, DOCUMENT_TYPES, StorageError,
)

log = logging.getLogger(__name__)
bp = Blueprint("documents", __name__)

UNABLE_TO_SAVE = "Unable to save the documents. Please try again."


def _slot(holder):
    """The slot a file's holder is: "" and "signatory" are one (a legacy un-held file fills the signatory's kit, a corrected upload replaces it)."""
    holder = str(holder or "")
    return "" if holder == "signatory" else holder


def _error(message, status):
    return jsonify({"error": message}), status


def _sap_failure(err):
    """(body, status) for a SAP / storage failure: SAP's own refusal (FILE_TOO_LARGE, SLOT_FULL ...) keeps its meaning, else a plain 502."""
    if isinstance(err, sap_client.SapError):
        return err.as_response()
    return {"error": UNABLE_TO_SAVE}, 502


def documents_for(vendor_id):
    """The customer's supporting documents on file (the list route's `documents`); raises StorageError."""
    return sap_documents.list_for_customer(vendor_id)


_documents_for = documents_for  # the name onboarding.py's submit check has always used


def checklist_for(vendor, vendor_id, documents=None, entity=None):
    """The customer's document checklist (document_checklist.checklist): its groups by holder, what is missing and what each group's picker offers."""
    vendor = dict(vendor or {})
    chosen = key_individuals.entity_type_of(entity) if entity else ""
    vendor["legal_entity_type"] = chosen or key_individuals.entity_type_of(vendor.get("legal_entity_type"))
    people = key_individuals.load(vendor_id)
    on_file = documents if documents is not None else sap_documents.list_for_customer(vendor_id)
    return document_checklist.checklist(vendor, people, on_file)


def _checked_files(files):
    """Every uploaded file validated before any is saved, so a bad one never leaves a half-uploaded set behind.
    Returns (staged, digests, error): staged = [(doc_type, file name, extension, bytes)], error = (message, status) or None."""
    staged = []
    digests = {}  # SHA-256 of each file -> its name: the same file attached twice (under any type) is refused
    for doc_type, (label, max_files) in DOCUMENT_TYPES.items():
        items = [item for item in files.getlist(doc_type) if item and item.filename]
        if len(items) > max_files:
            return None, None, (f"{label}: attach at most {max_files} file(s).", 400)
        for item in items:
            extension = Path(item.filename).suffix.lower()
            if extension not in DOCUMENT_SIGNATURES:
                return None, None, (f"{label}: only PDF, JPG or PNG files are accepted.", 400)
            content = item.stream.read(DOCUMENT_MAX_BYTES + 1)
            if len(content) > DOCUMENT_MAX_BYTES:
                return None, None, (f"{label}: each file must be 5 MB or smaller.", 400)
            if not content.startswith(DOCUMENT_SIGNATURES[extension]):
                return None, None, (f"{label}: {item.filename} is not a valid {extension[1:].upper()} file.", 400)
            digest = hashlib.sha256(content).hexdigest()
            if digest in digests:
                return None, None, (f"{label}: {item.filename} is the same file as {digests[digest]}. Attach each document once.", 400)
            digests[digest] = item.filename
            staged.append((doc_type, item.filename, extension, content))
    return staged, digests, None


def _sha_of(item):
    """The SHA-256 of a document on record: the one stored with it, else (a file uploaded before the hash was kept) the hash of its stored bytes
    read back from SAP DMS, so that no old file escapes the duplicate check. "" when it cannot be read."""
    if item.get("sha256"):
        return item["sha256"]
    try:
        content, _mime, _name = sap_dms.get_original(item["blob_name"], item.get("version") or "00")
    except (StorageError, sap_client.SapError):
        log.warning("The stored bytes of document %s could not be read for the duplicate check", item.get("blob_name"))
        return ""
    return hashlib.sha256(content).hexdigest()


def handle_upload(vendor, files, form, args):
    """The upload, apart from the HTTP plumbing: (body, status). `vendor` is the signed-in customer (g.vendor)."""
    vendor_id = vendor["vendor_id"]
    customer = sap_customers.get(vendor_id)
    if customer is None:
        return {"error": "Customer not found"}, 404

    unknown = [key for key in files.keys() if key not in DOCUMENT_TYPES]
    if unknown:
        return {"error": "Unknown document type: " + ", ".join(unknown)}, 400
    # A returned application takes only the documents the return names (Required Changes, "doc_<type>").
    if vendor["stage"] == auth.STAGE_RETURNED:
        asked = rejections.open_field_keys(vendor_id)
        not_asked = [key for key in files.keys() if files.getlist(key) and not rejections.allows_document(asked, key)]
        if not_asked:
            return {"error": "Only the documents our team asked you to correct can be changed: " + ", ".join(not_asked) + " was not."}, 403
    # Who the file is about: "" (the customer itself), "signatory" or "ki:<PAN>". It must be a holder of the customer's checklist whose
    # group takes the type: a director's file cannot be filed under the company.
    holder = str(form.get("holder") or args.get("holder") or "").strip()
    if len(holder) > 20 or (holder and not document_checklist.HOLDER_RE.match(holder)):
        return {"error": "Invalid document holder"}, 400
    if holder:
        try:
            result = checklist_for(customer, vendor_id, [])
        except (StorageError, key_individuals.KeyIndividualsUnavailable, sap_client.SapError):
            log.exception("Reading the checklist of customer %s failed", vendor_id)
            return {"error": UNABLE_TO_SAVE}, 502
        for doc_type in {key for key in files.keys() if files.getlist(key)}:
            if document_checklist.holder_error(result, doc_type, holder):
                return {"error": "Invalid document holder"}, 400

    staged, digests, problem = _checked_files(files)
    if problem:
        return {"error": problem[0]}, problem[1]
    if not staged:
        return {"error": "No documents were attached."}, 400

    uploaded, saved = [], []
    try:
        existing = sap_documents.list_for_customer(vendor_id)
        # Uploading a document type replaces what was uploaded for it (a customer fixing a returned application), unless the request
        # says ?append=1: a type that takes several files (Other) then adds to what is there, up to its limit.
        append = args.get("append") in ("1", "true")
        if append:
            for doc_type, (label, max_files) in DOCUMENT_TYPES.items():
                incoming = sum(1 for item in staged if item[0] == doc_type)
                present = sum(1 for item in existing if item["type"] == doc_type and _slot(item["holder"]) == _slot(holder))
                if incoming and present + incoming > max_files:
                    return {"error": f"{label}: attach at most {max_files} file(s)."}, 400
        # A replacement is the same type AND the same holder ("" and "signatory" are one slot): a director's PAN card never replaces another's.
        replaced_types = set() if append else {doc_type for doc_type, *_ in staged}
        replaced = [item for item in existing if item["type"] in replaced_types and _slot(item["holder"]) == _slot(holder)]
        if len(existing) - len(replaced) + len(staged) > DOCUMENT_MAX_PER_VENDOR:
            return {"error": "This request already has the maximum number of documents."}, 400
        # A file already on record (other than one this upload replaces) is refused, compared by SHA-256.
        replaced_numbers = {item["blob_name"] for item in replaced}
        for item in existing:
            if item["blob_name"] in replaced_numbers:
                continue
            sha = _sha_of(item)
            if sha and sha in digests:
                return {"error": f"{digests[sha]} is already uploaded (as {item['original_name']}). Attach each document once."}, 409

        round_no = customer.get("submission_round") or 0
        for doc_type, original_name, extension, content in staged:
            number = sap_documents.upload(vendor_id, doc_type, original_name, DOCUMENT_CONTENT_TYPES[extension], content, holder=holder, round_no=round_no)
            uploaded.append(number)
            saved.append({"type": doc_type, "original_name": original_name[:255], "blob_name": number, "size": len(content), "uploaded_at": _now_ist_text(), "holder": holder})
    except (StorageError, sap_client.SapError) as err:
        log.exception("Uploading supporting documents for customer %s failed", vendor_id)
        # Do not leave half a set behind: withdraw whatever this request already stored.
        for number in uploaded:
            try:
                sap_documents.withdraw(vendor_id, number)
            except (StorageError, sap_client.SapError):
                log.exception("Could not withdraw %s after a failed upload", number)
        return _sap_failure(err)

    for number in replaced_numbers:
        try:
            sap_documents.withdraw(vendor_id, number)
        except (StorageError, sap_client.SapError):
            log.exception("Could not withdraw the replaced document %s", number)
    return {"documents": saved}, 201


@bp.post("/vendors/<vendor_id>/documents")
@auth.vendor_required(auth.STAGE_DRAFT, auth.STAGE_RETURNED)
@agreement_hold.write_guard
def upload_vendor_documents(vendor_id):
    body, status = handle_upload(g.vendor, request.files, request.form, request.args)
    return jsonify(body), status


@bp.get("/vendors/me/documents")
@auth.vendor_required()
def list_my_documents():
    """The supporting documents already uploaded, so the form can show them and offer to replace or remove them."""
    vendor_id = g.vendor["vendor_id"]
    try:
        documents = sap_documents.list_for_customer(vendor_id)
    except StorageError:
        log.exception("Listing documents for customer %s failed", vendor_id)
        return _error("Unable to load your documents right now.", 502)
    body = {"documents": documents, "storage_configured": True}
    # The checklist: the groups (the entity's own, each key individual's, the signatory's, banking) and what is missing in each. Best effort:
    # the list of files itself never waits on it.
    try:
        # ?legal_entity_type= lets the form ask about a type it has chosen but not saved yet (autosave lags a moment behind the dropdown).
        body["checklist"] = checklist_for(sap_customers.get(vendor_id) or {}, vendor_id, documents, entity=request.args.get("legal_entity_type"))
    except Exception:  # noqa: BLE001
        log.exception("Building the document checklist for customer %s failed", vendor_id)
    return jsonify(body), 200


def file_response(content, mime_type, name):
    """A stored file as a response: shown inline only as a type a browser opens without running anything, never sniffed."""
    mimetype = DOCUMENT_CONTENT_TYPES.get(Path(name or "").suffix.lower()) or (mime_type if mime_type in DOCUMENT_CONTENT_TYPES.values() else "application/octet-stream")
    response = Response(content, mimetype=mimetype)
    response.headers["Cache-Control"] = "private, no-store"
    response.headers["X-Content-Type-Options"] = "nosniff"
    return response


@bp.get("/vendors/me/documents/content")
@auth.vendor_required()
def my_document_content():
    """The bytes of one of the caller's own uploaded documents (?blob_name=<DocNumber>, the identifier from the listing), for the preview."""
    vendor_id, number = g.vendor["vendor_id"], (request.args.get("blob_name") or "").strip()
    try:
        content, mime_type, name = sap_documents.content(vendor_id, number)
    except LookupError:
        return _error("Document not found.", 404)
    except (StorageError, sap_client.SapError):
        log.exception("Reading a document for customer %s failed", vendor_id)
        return _error("Unable to load the document right now.", 502)
    return file_response(content, mime_type, name)


@bp.delete("/vendors/me/documents")
@auth.vendor_required(auth.STAGE_DRAFT, auth.STAGE_RETURNED)
@agreement_hold.write_guard
def delete_my_document():
    """Remove one uploaded supporting document ({doc_type, blob_name}, in the body or the query string)."""
    data = request.get_json(silent=True)
    data = data if isinstance(data, dict) else {}
    doc_type = str(data.get("doc_type") or request.args.get("doc_type") or "").strip()
    number = str(data.get("blob_name") or request.args.get("blob_name") or "").strip()
    if doc_type not in DOCUMENT_TYPES:
        return _error("Unknown document type.", 400)
    vendor_id = g.vendor["vendor_id"]
    if g.vendor["stage"] == auth.STAGE_RETURNED and not rejections.allows_document(rejections.open_field_keys(vendor_id), doc_type):
        return _error("Only the documents our team asked you to correct can be changed.", 403)
    try:
        documents = sap_documents.list_for_customer(vendor_id)
        # Only this customer's own file of that type can be named: nothing else is reachable from here.
        if not any(item["blob_name"] == number and item["type"] == doc_type for item in documents):
            return _error("Document not found.", 404)
        sap_documents.withdraw(vendor_id, number)
        documents = [item for item in documents if item["blob_name"] != number]
    except (StorageError, sap_client.SapError):
        log.exception("Removing a document for customer %s failed", vendor_id)
        return _error("Unable to remove the document. Please try again.", 502)
    return jsonify({"documents": documents, "storage_configured": True}), 200
