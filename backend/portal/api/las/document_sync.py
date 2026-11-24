"""Customer documents between the portal and LAS (user decision, 2026-11-16).

1. Transfer at onboarding. The documents a customer uploads with their application stay in the portal's database (document_store.py,
   no blob storage) until LAS's checker approves the application; LAS now reads them with the application itself (las_integration.py,
   content_base64) and the portal deletes the bytes after the approval. This report-back route remains for a transfer LAS records. LAS then copies each one into SAP DMS against the customer's new T009
   request (T017 link, the file's SHA-256 in T017 Comments) and reports each result here. The portal records it in
   document_transfer (one row per customer and SHA-256, so a repeated report never makes a second row). A transferred blob is
   kept 30 days (retain_until) and is then eligible for deletion; nothing here deletes it.

2. Document change requests. An active customer adds or replaces a document by staging the file here
   (document_change_request, the file in the portal database under doc_change/vendor_<id>/). LAS's maker forwards it (or returns /
   rejects it), and a different LAS checker approves it: LAS writes DMS FIRST (a new document, or a new version of the one it
   replaces), then calls the approve action here with the DMS result. The rules are change_requests_review.py's: the request
   must be in the role's queue, the approving checker cannot be the maker who forwarded it, and nothing is forwarded or
   approved once LAS shows a drawdown disbursed, or when LAS cannot be read (fail closed). LAS asks approval-check before it
   writes DMS, so a refusal never leaves a DMS write behind; approve repeats every check.

Customer routes (signed in):
    GET  /vendors/me/document-transfers               {"transfers": {blob_name: {status, transferred_at}}}
    GET  /vendors/me/document-changes                 {"requests": [...], "allowed", "reason"}            (active)
    POST /vendors/me/document-changes                 multipart: doc_type, file, replaces?, note?          (active)
    GET  /vendors/me/document-changes/<id>/content    the staged file                                     (active)

LAS routes (X-LAS-Key, as las_integration.py):
    GET  /las/customers/<vendor_id>/onboarding-documents
    GET  /las/customers/<vendor_id>/onboarding-documents/content?blob_name=
    POST /las/customers/<vendor_id>/document-transfers
    GET  /las/document-changes?queue=maker|checker|all
    GET  /las/document-changes/<id>
    GET  /las/document-changes/<id>/content
    POST /las/document-changes/<id>/approval-check     {"by"}
    POST /las/document-changes/<id>/actions            {"role", "action", "by", "remark", "dms"}

Every state change writes an audit_log row in the same transaction (application_history.audit). A missing table (the
migration document_sync.sql not yet run) is answered 503 in plain words, never a crash.
"""
import hashlib
import json
import logging
import re
import uuid
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import quote, unquote

from flask import Blueprint, Response, g, jsonify, request
from mysql.connector import Error as MySQLError

from portal.services import agreement_hold
from portal.services.document_store import ContentSettings, StorageError
from portal.services import application_history
from portal.core import auth
from portal.api.las import change_requests_review
from portal.api.las import las_integration
from portal.services import update_requests
from portal.api.customer.customer_journey import LasUnavailable, _las
from portal.core.db import get_connection

log = logging.getLogger(__name__)

bp = Blueprint("document_sync", __name__)
las_bp = Blueprint("las_document_sync", __name__, url_prefix="/las")
las_bp.before_request(las_integration._require_key)
deps = {}

# The portal's document types (app.DOCUMENT_TYPES) as SAP's DMS category C67 types.
LAS_TYPES = {"pan": "D01", "aadhaar": "D02", "gstin": "D03", "bank": "D04", "cin": "D05", "other": "D06"}
RETENTION_DAYS = 30
TRANSFERRED, FAILED, PENDING = "transferred", "failed", "pending"
CHANGE_ENTITY, TRANSFER_ENTITY = "document_change_request", "document_transfer"
REQUESTED, SENT = update_requests.STATUS_REQUESTED, update_requests.STATUS_SENT
APPROVED, REJECTED, RETURNED = update_requests.STATUS_APPROVED, update_requests.STATUS_REJECTED, update_requests.STATUS_RETURNED
OPEN = (REQUESTED, SENT)
QUEUES = {"maker": REQUESTED, "checker": SENT}
ALLOWED = change_requests_review.ALLOWED
STAGED_PREFIX = "doc_change/"
NOT_SET_UP = "Document requests are not available yet. Please try again later."
_SHA = re.compile(r"^[0-9a-f]{64}$")
_DOC_NUMBER = re.compile(r"^\d{1,25}$")
_VERSION = re.compile(r"^\d{1,2}$")
_REQUEST_ID = re.compile(r"^[A-Za-z0-9]{1,10}$")


def configure(**kwargs):
    """docs_container() -> the blob container or None; document_types {key: (label, max)}; signatures {ext: magic};
    content_types {ext: mime}; max_bytes; now_text() -> the upload time text kept in blob metadata."""
    deps.update(kwargs)


def _missing_table(err):
    return getattr(err, "errno", None) in (1146, 1054)


def _db_error(err):
    if _missing_table(err):
        log.error("DOCUMENT_SYNC_NOT_MIGRATED: run document_sync.sql (%s)", err)
        return jsonify({"error": NOT_SET_UP}), 503
    log.exception("DOCUMENT_SYNC_DB_ERROR")
    return jsonify({"error": "Something went wrong. Please try again."}), 500


class _Db:
    def __enter__(self):
        self.conn = get_connection()
        self.cursor = self.conn.cursor(dictionary=True)
        return self.conn, self.cursor

    def __exit__(self, *exc):
        try:
            self.cursor.close()
        finally:
            self.conn.close()


def _plain(value):
    if isinstance(value, datetime):
        return value.strftime("%Y-%m-%d %H:%M:%S")
    if isinstance(value, date):
        return value.isoformat()
    return value


def _row(row):
    return {key: _plain(value) for key, value in row.items()} if row else None


def _utc_now():
    return datetime.now(timezone.utc).replace(tzinfo=None, microsecond=0)


def _label(doc_type):
    return deps["document_types"].get(doc_type, (doc_type, 1))[0]


def _max_files(doc_type):
    return deps["document_types"].get(doc_type, (doc_type, 1))[1]


# --- blob storage -----------------------------------------------------------------------------------------------------

def _container():
    container = deps["docs_container"]()
    if container is None:
        raise LookupError("Document storage is not configured.")
    return container


def _read_blob(container, name):
    return container.get_blob_client(name).download_blob().readall()


def onboarding_documents(container, vendor_id, with_hashes=True):
    """The customer's supporting documents on file (not agreements, not staged change files), each with its SHA-256: from
    the blob's metadata, or computed from its bytes for a file stored before the hash was kept."""
    folder = f"vendor_{vendor_id}/"
    documents = []
    for blob in container.list_blobs(name_starts_with=folder, include=["metadata"]):
        meta = getattr(blob, "metadata", None) or {}
        doc_type = meta.get("doc_type")
        rest = blob.name[len(folder):]
        if doc_type not in deps["document_types"] or "/" in rest or not rest.startswith(f"{doc_type}_"):
            continue  # agreements and anything that is not a supporting document
        sha = meta.get("sha256") or ""
        if with_hashes and not _SHA.match(sha):
            sha = hashlib.sha256(_read_blob(container, blob.name)).hexdigest()
        documents.append({
            "blob_name": blob.name, "doc_type": doc_type, "las_doc_type": LAS_TYPES.get(doc_type), "type_label": _label(doc_type),
            "original_name": unquote(meta.get("original_name") or rest), "size": getattr(blob, "size", None),
            "mime_type": deps["content_types"].get(Path(blob.name).suffix.lower(), "application/octet-stream"),
            "uploaded_at": meta.get("uploaded_at"), "sha256": sha or None,
        })
    return documents


def _file_response(content, name, inline=True):
    extension = Path(name).suffix.lower()
    mimetype = deps["content_types"].get(extension, "application/octet-stream")
    response = Response(content, mimetype=mimetype)
    response.headers["Content-Disposition"] = f"{'inline' if inline else 'attachment'}; filename=\"{quote(Path(name).name)}\""
    response.headers["Cache-Control"] = "private, no-store"
    response.headers["X-Content-Type-Options"] = "nosniff"
    return response


# --- 1. transfer at onboarding ----------------------------------------------------------------------------------------

def _transfers(cursor, vendor_id):
    cursor.execute("SELECT * FROM document_transfer WHERE vendor_id = %s ORDER BY transfer_id", (vendor_id,))
    return [_row(r) for r in cursor.fetchall()]


def _transfer_view(row):
    if not row:
        return None
    retain = row.get("retain_until")
    return {key: row.get(key) for key in ("status", "sap_request_id", "dms_doc_number", "dms_doc_version", "attempts", "error",
                                          "transferred_by", "transferred_at", "retain_until", "updated_at")} | {
        "retention_due": bool(retain) and str(retain) <= _plain(_utc_now()),
    }


def _vendor(cursor, vendor_id):
    cursor.execute("SELECT vendor_id, status, email, vendor_legal_name FROM vendor WHERE vendor_id = %s", (vendor_id,))
    return cursor.fetchone()


@las_bp.get("/customers/<int:vendor_id>/onboarding-documents")
def las_onboarding_documents(vendor_id):
    try:
        with _Db() as (_, cursor):
            vendor = _vendor(cursor, vendor_id)
            if vendor is None:
                return jsonify({"error": "Customer not found."}), 404
            transfers = {t["sha256"]: t for t in _transfers(cursor, vendor_id)}
    except MySQLError as err:
        return _db_error(err)
    try:
        documents = onboarding_documents(_container(), vendor_id)
    except LookupError as err:
        return jsonify({"error": str(err)}), 503
    except StorageError:
        log.exception("Listing onboarding documents for vendor %s failed", vendor_id)
        return jsonify({"error": "Unable to read the customer's documents right now."}), 502
    items = [{**d, "transfer": _transfer_view(transfers.get(d["sha256"]))} for d in documents]
    return jsonify({"portal_customer_id": vendor_id, "customer_status": vendor["status"], "documents": items}), 200


@las_bp.get("/customers/<int:vendor_id>/onboarding-documents/content")
def las_onboarding_document_content(vendor_id):
    blob_name = (request.args.get("blob_name") or "").strip()
    try:
        container = _container()
        match = next((d for d in onboarding_documents(container, vendor_id, with_hashes=False) if d["blob_name"] == blob_name), None)
        if match is None:
            return jsonify({"error": "Document not found."}), 404
        return _file_response(_read_blob(container, blob_name), blob_name)
    except LookupError as err:
        return jsonify({"error": str(err)}), 503
    except StorageError:
        log.exception("Reading an onboarding document for vendor %s failed", vendor_id)
        return jsonify({"error": "Unable to read the document right now."}), 502


def _transfer_body(data):
    """The validated report, or (None, error)."""
    sha = str(data.get("sha256") or "").strip().lower()
    status = str(data.get("status") or "").strip().lower()
    out = {
        "sha256": sha, "blob_name": str(data.get("blob_name") or "").strip(), "status": status,
        "by": str(data.get("by") or "").strip()[:100],
        "sap_request_id": str(data.get("sap_request_id") or "").strip(),
        "dms_doc_number": str(data.get("dms_doc_number") or "").strip().lstrip("0") or "",
        "dms_doc_version": str(data.get("dms_doc_version") or "").strip(),
        "error": re.sub(r"\s+", " ", str(data.get("error") or "")).strip()[:500] or None,
    }
    if not _SHA.match(sha):
        return None, "sha256 must be the file's SHA-256 (64 lower-case hex digits)."
    if status not in (TRANSFERRED, FAILED):
        return None, "status must be transferred or failed."
    if not out["by"]:
        return None, "by (the LAS user) is required."
    if status == TRANSFERRED:
        if not _REQUEST_ID.match(out["sap_request_id"]) or not _DOC_NUMBER.match(out["dms_doc_number"] or "x") or not _VERSION.match(out["dms_doc_version"]):
            return None, "A transferred document needs sap_request_id, dms_doc_number and dms_doc_version."
        out["dms_doc_version"] = out["dms_doc_version"].zfill(2)
        out["error"] = None
    elif not out["error"]:
        return None, "A failed transfer needs its error."
    return out, None


@las_bp.post("/customers/<int:vendor_id>/document-transfers")
def las_record_transfer(vendor_id):
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify({"error": "Request body must be JSON"}), 400
    report, error = _transfer_body(data)
    if error:
        return jsonify({"error": error}), 400
    try:
        documents = onboarding_documents(_container(), vendor_id)
    except LookupError as err:
        return jsonify({"error": str(err)}), 503
    except StorageError:
        log.exception("Listing onboarding documents for vendor %s failed", vendor_id)
        return jsonify({"error": "Unable to read the customer's documents right now."}), 502
    document = next((d for d in documents if d["blob_name"] == report["blob_name"]), None)
    if document is None:
        return jsonify({"error": "The customer has no such document."}), 404
    if document["sha256"] != report["sha256"]:
        return jsonify({"error": "sha256 does not match the document's content."}), 409

    try:
        with _Db() as (conn, cursor):
            if _vendor(cursor, vendor_id) is None:
                return jsonify({"error": "Customer not found."}), 404
            cursor.execute("SELECT * FROM document_transfer WHERE vendor_id = %s AND sha256 = %s", (vendor_id, report["sha256"]))
            existing = _row(cursor.fetchone())
            if existing and existing["status"] == TRANSFERRED:
                same = (existing["dms_doc_number"], existing["sap_request_id"]) == (report["dms_doc_number"], report["sap_request_id"])
                if report["status"] == TRANSFERRED and same:
                    return jsonify({**_transfer_view(existing), "sha256": report["sha256"], "unchanged": True}), 200
                return jsonify({"error": "This document is already recorded as transferred to DMS document "
                                         f"{existing['dms_doc_number']} (request {existing['sap_request_id']}).",
                                "transfer": _transfer_view(existing)}), 409
            now = _utc_now()
            done = report["status"] == TRANSFERRED
            values = (report["status"], report["sap_request_id"] or None, report["dms_doc_number"] or None,
                      report["dms_doc_version"] or None, report["error"], report["by"] if done else None, now if done else None,
                      now + timedelta(days=RETENTION_DAYS) if done else None)
            if existing:
                cursor.execute(
                    "UPDATE document_transfer SET status = %s, sap_request_id = %s, dms_doc_number = %s, dms_doc_version = %s, "
                    "error = %s, transferred_by = %s, transferred_at = %s, retain_until = %s, attempts = attempts + 1, "
                    "blob_name = %s, updated_at = %s WHERE transfer_id = %s AND status = %s",
                    (*values, report["blob_name"], now, existing["transfer_id"], existing["status"]),
                )
                if cursor.rowcount != 1:
                    conn.rollback()
                    return jsonify({"error": "The transfer changed meanwhile; read it again."}), 409
            else:
                cursor.execute(
                    "INSERT INTO document_transfer (vendor_id, blob_name, doc_type, las_doc_type, sha256, original_name, status, "
                    "sap_request_id, dms_doc_number, dms_doc_version, error, transferred_by, transferred_at, retain_until, attempts, "
                    "created_at, updated_at) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, 1, %s, %s)",
                    (vendor_id, report["blob_name"], document["doc_type"], document["las_doc_type"], report["sha256"],
                     document["original_name"][:255], *values, now, now),
                )
            application_history.audit(cursor, vendor_id, f"document_{report['status']}", "las",
                                      {"status": existing["status"] if existing else None},
                                      {key: report[key] for key in ("blob_name", "sha256", "status", "sap_request_id", "dms_doc_number",
                                                                    "dms_doc_version", "error", "by")},
                                      entity_type=TRANSFER_ENTITY)
            conn.commit()
            cursor.execute("SELECT * FROM document_transfer WHERE vendor_id = %s AND sha256 = %s", (vendor_id, report["sha256"]))
            row = _row(cursor.fetchone())
    except MySQLError as err:
        if getattr(err, "errno", None) == 1062:
            return jsonify({"error": "The transfer was recorded meanwhile; read it again."}), 409
        return _db_error(err)
    log.info("DOCUMENT_TRANSFER_%s vendor=%s sha256=%s dms=%s by=%s", report["status"].upper(), vendor_id, report["sha256"],
             report["dms_doc_number"], report["by"])
    return jsonify({**_transfer_view(row), "sha256": report["sha256"]}), 200 if existing else 201


@bp.get("/vendors/me/document-transfers")
@auth.vendor_required()
def my_transfers():
    try:
        with _Db() as (_, cursor):
            rows = _transfers(cursor, g.vendor["vendor_id"])
    except MySQLError as err:
        if _missing_table(err):
            return jsonify({"transfers": {}, "available": False}), 200
        return _db_error(err)
    return jsonify({"available": True, "transfers": {
        r["blob_name"]: {"status": r["status"], "transferred_at": r["transferred_at"]} for r in rows
    }}), 200


# --- 2. document change requests --------------------------------------------------------------------------------------

def _queue_of(status):
    return {REQUESTED: "maker", SENT: "checker"}.get(status)


def _read_change(cursor, request_id):
    cursor.execute(
        "SELECT r.*, v.vendor_legal_name, v.email FROM document_change_request r JOIN vendor v ON v.vendor_id = r.vendor_id "
        "WHERE r.request_id = %s", (request_id,))
    return _row(cursor.fetchone())


def _change_for_customer(row):
    return {
        "id": row["request_id"], "kind": row["kind"], "doc_type": row["doc_type"], "type_label": _label(row["doc_type"]),
        "replaces": row.get("replaces_doc_number"), "original_name": row["original_name"], "size": row["size"],
        "status": row["status"], "note": row.get("customer_note"), "requested_at": row["requested_at"],
        "remark": row.get("rejection_reason") if row["status"] in (RETURNED, REJECTED) else None,
        "dms_doc_number": row.get("dms_doc_number"), "applied_at": row.get("applied_at"),
    }


def _change_for_las(row):
    return {
        "id": row["request_id"], "portal_customer_id": row["vendor_id"], "customer_name": row.get("vendor_legal_name"),
        "customer_email": row.get("email"), "status": row["status"], "queue": _queue_of(row["status"]), "kind": row["kind"],
        "doc_type": row["doc_type"], "las_doc_type": row["las_doc_type"], "type_label": _label(row["doc_type"]),
        "replaces_doc_number": row.get("replaces_doc_number"), "original_name": row["original_name"],
        "mime_type": row["mime_type"], "size": row["size"], "sha256": row["sha256"], "customer_note": row.get("customer_note"),
        "requested_at": row["requested_at"], "maker_actor": row.get("maker_actor"), "checker_actor": row.get("checker_actor"),
        "remark": row.get("rejection_reason"), "dms_request_id": row.get("dms_request_id"),
        "dms_doc_number": row.get("dms_doc_number"), "dms_doc_version": row.get("dms_doc_version"),
        "applied_at": row.get("applied_at"), "updated_at": row.get("updated_at"),
    }


def _las_documents(vendor_id):
    """The customer's documents in SAP DMS from LAS's customer portal API: a list, or raises LasUnavailable."""
    response = _las("/kyc-documents", params={"portalId": vendor_id})
    try:
        body = response.json() if response.status_code == 200 else None
    except ValueError:
        body = None
    if not isinstance(body, dict) or not isinstance(body.get("documents"), list):
        raise LasUnavailable(f"LAS answered HTTP {response.status_code} for the customer's documents")
    return [d for d in body["documents"] if isinstance(d, dict)]


def _file_problem(label, filename, content):
    extension = Path(filename).suffix.lower()
    if extension not in deps["signatures"]:
        return f"{label}: only PDF, JPG or PNG files are accepted."
    if len(content) > deps["max_bytes"]:
        return f"{label}: each file must be 5 MB or smaller."
    if not content.startswith(deps["signatures"][extension]):
        return f"{label}: {filename} is not a valid {extension[1:].upper()} file."
    return None


@bp.get("/vendors/me/document-changes")
@auth.vendor_required(auth.STAGE_ACTIVE)
def my_changes():
    vendor_id = g.vendor["vendor_id"]
    try:
        with _Db() as (_, cursor):
            cursor.execute("SELECT * FROM document_change_request WHERE vendor_id = %s ORDER BY requested_at DESC, request_id DESC",
                           (vendor_id,))
            rows = [_row(r) for r in cursor.fetchall()]
    except MySQLError as err:
        if _missing_table(err):
            return jsonify({"requests": [], "allowed": False, "reason": NOT_SET_UP}), 200
        return _db_error(err)
    locked, reason = change_requests_review.disbursement_lock(vendor_id)
    return jsonify({"requests": [_change_for_customer(r) for r in rows], "allowed": not locked, "reason": reason}), 200


@bp.post("/vendors/me/document-changes")
@auth.vendor_required(auth.STAGE_ACTIVE)
@agreement_hold.write_guard
def stage_change():
    vendor_id = g.vendor["vendor_id"]
    doc_type = str(request.form.get("doc_type") or "").strip()
    # Only the types SAP holds (LAS_TYPES): the onboarding checklist has more (a passport, a partnership deed...), which are not an active customer's to change here.
    if doc_type not in deps["document_types"] or doc_type not in LAS_TYPES:
        return jsonify({"error": "Choose a document type."}), 400
    label = _label(doc_type)
    item = request.files.get("file")
    if item is None or not item.filename:
        return jsonify({"error": "Attach the file."}), 400
    content = item.stream.read(deps["max_bytes"] + 1)
    problem = _file_problem(label, item.filename, content)
    if problem:
        return jsonify({"error": problem}), 400
    replaces = str(request.form.get("replaces") or "").strip().lstrip("0") or None
    if replaces and not _DOC_NUMBER.match(replaces):
        return jsonify({"error": "Choose the document to replace from your documents."}), 400
    note = re.sub(r"\s+", " ", str(request.form.get("note") or "")).strip()[:500] or None
    sha = hashlib.sha256(content).hexdigest()
    extension = Path(item.filename).suffix.lower()

    locked, reason = change_requests_review.disbursement_lock(vendor_id)
    if locked:
        return jsonify({"error": reason.replace("Your details", "Your documents").replace("your details", "your documents")}), 409
    try:
        with _Db() as (_, cursor):
            cursor.execute("SELECT doc_type, status, sha256 FROM document_change_request WHERE vendor_id = %s", (vendor_id,))
            changes = cursor.fetchall()
            transfers = _transfers(cursor, vendor_id)
    except MySQLError as err:
        return _db_error(err)
    if any(c["doc_type"] == doc_type and c["status"] in OPEN for c in changes):
        return jsonify({"error": f"You already have a {label} change with our team. Please wait for it to be reviewed."}), 409
    try:
        container = _container()
        on_file = onboarding_documents(container, vendor_id, with_hashes=False)
    except LookupError as err:
        return jsonify({"error": str(err)}), 503
    except StorageError:
        log.exception("Listing documents for vendor %s failed", vendor_id)
        return jsonify({"error": "Unable to check your documents right now. Please try again."}), 502
    held = {d["sha256"] for d in on_file if d["sha256"]} | {t["sha256"] for t in transfers} | {
        c["sha256"] for c in changes if c["status"] in (*OPEN, APPROVED)}
    if sha in held:
        return jsonify({"error": f"{item.filename} is already one of your documents. Attach a different file."}), 409

    try:
        las_docs = _las_documents(vendor_id)
    except LasUnavailable as err:
        log.warning("DOCUMENT_CHANGE_LAS_UNAVAILABLE vendor=%s: %s", vendor_id, err)
        return jsonify({"error": "We can't check your documents with our loan system right now. Please try again later."}), 503
    las_type = LAS_TYPES[doc_type]
    if replaces:
        target = next((d for d in las_docs if str(d.get("id")) == replaces), None)
        if target is None or target.get("docType") != las_type:
            return jsonify({"error": f"Choose the {label} to replace from your documents."}), 400
    else:
        transferred = {t["blob_name"] for t in transfers if t["status"] == TRANSFERRED}
        waiting = sum(1 for d in on_file if d["doc_type"] == doc_type and d["blob_name"] not in transferred)
        in_las = sum(1 for d in las_docs if d.get("docType") == las_type)
        if in_las >= _max_files(doc_type):
            return jsonify({"error": f"You already have the most {label} files we keep. Replace one instead."}), 409
        if in_las + waiting >= _max_files(doc_type):
            return jsonify({"error": f"Your {label} is still being moved to our loan system. You can replace it once it shows In LAS."}), 409

    blob_name = f"{STAGED_PREFIX}vendor_{vendor_id}/{doc_type}_{uuid.uuid4().hex[:12]}{extension}"
    try:
        container.upload_blob(
            name=blob_name, data=content, overwrite=False,
            content_settings=ContentSettings(content_type=deps["content_types"][extension]),
            metadata={"vendor_id": str(vendor_id), "doc_type": "doc_change", "original_name": quote(item.filename[:255], safe=""),
                      "uploaded_at": deps["now_text"](), "sha256": sha},
        )
    except StorageError:
        log.exception("Staging a document change for vendor %s failed", vendor_id)
        return jsonify({"error": "Unable to save the document. Please try again."}), 502
    try:
        with _Db() as (conn, cursor):
            cursor.execute(
                "INSERT INTO document_change_request (vendor_id, kind, doc_type, las_doc_type, replaces_doc_number, staged_blob_name, "
                "original_name, mime_type, size, sha256, customer_note, status, requested_by, requested_at, updated_at) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, NOW(), NOW())",
                (vendor_id, "replace" if replaces else "add", doc_type, las_type, replaces, blob_name, item.filename[:255],
                 deps["content_types"][extension], len(content), sha, note, REQUESTED, g.vendor.get("email")),
            )
            request_id = cursor.lastrowid
            application_history.audit(cursor, request_id, "requested", "customer", None, {
                "status": REQUESTED, "vendor_id": vendor_id, "doc_type": doc_type, "replaces": replaces, "sha256": sha,
            }, entity_type=CHANGE_ENTITY)
            conn.commit()
            row = _read_change(cursor, request_id)
    except MySQLError as err:
        try:
            container.delete_blob(blob_name)
        except StorageError:
            log.exception("Could not remove the staged file %s", blob_name)
        return _db_error(err)
    log.info("DOCUMENT_CHANGE_REQUESTED request=%s vendor=%s type=%s replaces=%s", request_id, vendor_id, doc_type, replaces)
    return jsonify(_change_for_customer(row)), 201


def _staged_file(row):
    try:
        return _file_response(_read_blob(_container(), row["staged_blob_name"]), row["original_name"] or row["staged_blob_name"])
    except LookupError as err:
        return jsonify({"error": str(err)}), 503
    except StorageError:
        log.exception("Reading staged file of document change %s failed", row["request_id"])
        return jsonify({"error": "Unable to load the document right now."}), 502


@bp.get("/vendors/me/document-changes/<int:request_id>/content")
@auth.vendor_required(auth.STAGE_ACTIVE)
def my_change_content(request_id):
    try:
        with _Db() as (_, cursor):
            row = _read_change(cursor, request_id)
    except MySQLError as err:
        return _db_error(err)
    if row is None or row["vendor_id"] != g.vendor["vendor_id"]:
        return jsonify({"error": "Document not found."}), 404
    return _staged_file(row)


# --- LAS: the maker and checker ---------------------------------------------------------------------------------------

@las_bp.get("/document-changes")
def las_changes():
    queue = (request.args.get("queue") or "maker").lower()
    if queue not in (*QUEUES, "all"):
        return jsonify({"error": "queue must be maker, checker or all"}), 400
    try:
        with _Db() as (_, cursor):
            cursor.execute(
                "SELECT r.*, v.vendor_legal_name, v.email FROM document_change_request r JOIN vendor v ON v.vendor_id = r.vendor_id "
                "ORDER BY r.requested_at DESC, r.request_id DESC")
            rows = [_row(r) for r in cursor.fetchall()]
    except MySQLError as err:
        return _db_error(err)
    if queue != "all":
        rows = [r for r in rows if r["status"] == QUEUES[queue]]
    return jsonify([_change_for_las(r) for r in rows]), 200


@las_bp.get("/document-changes/<int:request_id>")
def las_change(request_id):
    try:
        with _Db() as (_, cursor):
            row = _read_change(cursor, request_id)
            if row is None:
                return jsonify({"error": "Document change request not found."}), 404
            cursor.execute(
                "SELECT action, actor, before_value, after_value, created_at FROM audit_log WHERE entity_type = %s AND entity_id = %s "
                "ORDER BY created_at, id", (CHANGE_ENTITY, str(request_id)))
            history = [{**_row(h), "before_value": _json(h["before_value"]), "after_value": _json(h["after_value"])} for h in cursor.fetchall()]
    except MySQLError as err:
        return _db_error(err)
    locked, reason = (None, None)
    if row["status"] in OPEN:
        locked, reason = change_requests_review.disbursement_lock(row["vendor_id"])
    return jsonify({**_change_for_las(row), "locked": locked, "locked_reason": reason, "history": history}), 200


def _json(value):
    if isinstance(value, (str, bytes)):
        try:
            return json.loads(value)
        except ValueError:
            return value
    return value


@las_bp.get("/document-changes/<int:request_id>/content")
def las_change_content(request_id):
    try:
        with _Db() as (_, cursor):
            row = _read_change(cursor, request_id)
    except MySQLError as err:
        return _db_error(err)
    if row is None:
        return jsonify({"error": "Document change request not found."}), 404
    return _staged_file(row)


def _refusal(row, role, action, by):
    """(message, status) when this step may not be taken now, else None. The same rules as change_requests_review.las_act."""
    if _queue_of(row["status"]) != role:
        return f"The document change request is not with the {role} (status {row['status']}).", 409
    if role == "checker" and action == "approve" and str(row.get("maker_actor") or "").strip().lower() == by.lower():
        return "You forwarded this request as the maker, so another checker must approve it.", 409
    if action == "forward" or (role == "checker" and action == "approve"):
        locked, reason = change_requests_review.disbursement_lock(row["vendor_id"])
        if locked:
            return "Customer documents can't be changed: " + (
                "the customer's loan has been disbursed." if reason == change_requests_review.LOCKED_AFTER_DISBURSEMENT else
                "LAS could not confirm the loan is not yet disbursed. Try again."), 409
    return None


@las_bp.post("/document-changes/<int:request_id>/approval-check")
def las_approval_check(request_id):
    data = request.get_json(silent=True)
    by = str((data or {}).get("by") or "").strip()[:100] if isinstance(data, dict) else ""
    if not by:
        return jsonify({"error": "by (the LAS user) is required."}), 400
    try:
        with _Db() as (_, cursor):
            row = _read_change(cursor, request_id)
    except MySQLError as err:
        return _db_error(err)
    if row is None:
        return jsonify({"error": "Document change request not found."}), 404
    refused = _refusal(row, "checker", "approve", by)
    if refused:
        return jsonify({"ok": False, "error": refused[0], "status": row["status"]}), refused[1]
    return jsonify({"ok": True, **_change_for_las(row)}), 200


def _dms(data):
    """The DMS result of an approve, or (None, error)."""
    dms = data.get("dms")
    if not isinstance(dms, dict):
        return None, "dms {request_id, doc_number, doc_version} is required to approve: LAS writes DMS first."
    out = {"request_id": str(dms.get("request_id") or "").strip(), "doc_number": str(dms.get("doc_number") or "").strip().lstrip("0"),
           "doc_version": str(dms.get("doc_version") or "").strip()}
    if not _REQUEST_ID.match(out["request_id"]) or not _DOC_NUMBER.match(out["doc_number"] or "x") or not _VERSION.match(out["doc_version"]):
        return None, "dms needs request_id (T009), doc_number (DMS) and doc_version."
    out["doc_version"] = out["doc_version"].zfill(2)
    return out, None


@las_bp.post("/document-changes/<int:request_id>/actions")
def las_change_act(request_id):
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify({"error": "Request body must be JSON"}), 400
    role, action = str(data.get("role") or "").lower(), str(data.get("action") or "").lower()
    by = str(data.get("by") or "").strip()[:100]
    remark = re.sub(r"\s+", " ", str(data.get("remark") or "")).strip()[:500] or None
    if (role, action) not in ALLOWED:
        return jsonify({"error": "Allowed: maker forward / return / reject, checker approve / return / reject"}), 400
    if not by:
        return jsonify({"error": "by (the LAS user) is required."}), 400
    if action in ("return", "reject") and not remark:
        return jsonify({"error": f"A remark is required to {action} a document change request."}), 400
    dms = None
    if action == "approve":
        dms, error = _dms(data)
        if error:
            return jsonify({"error": error}), 400

    try:
        with _Db() as (conn, cursor):
            row = _read_change(cursor, request_id)
            if row is None:
                return jsonify({"error": "Document change request not found."}), 404
            if action == "approve" and row["status"] == APPROVED:
                # A repeated approve (LAS retrying after a lost answer) with the same DMS result is not a second change.
                if (row.get("dms_doc_number"), row.get("dms_doc_version")) == (dms["doc_number"], dms["doc_version"]):
                    return jsonify({**_change_for_las(row), "unchanged": True}), 200
                return jsonify({"error": f"The request is already approved with DMS document {row.get('dms_doc_number')} "
                                         f"version {row.get('dms_doc_version')}.", "status": row["status"]}), 409
            refused = _refusal(row, role, action, by)
            if refused:
                return jsonify({"error": refused[0], "status": row["status"]}), refused[1]
            if dms and row["kind"] == "replace" and dms["doc_number"] != row["replaces_doc_number"]:
                return jsonify({"error": f"This request replaces DMS document {row['replaces_doc_number']}; "
                                         f"the new version must be of that document."}), 409
            new_status = {("maker", "forward"): SENT, ("maker", "return"): RETURNED, ("maker", "reject"): REJECTED,
                          ("checker", "approve"): APPROVED, ("checker", "return"): REQUESTED,
                          ("checker", "reject"): REJECTED}[(role, action)]
            stamp = "maker_actor = %s, maker_actioned_at = NOW()" if role == "maker" else "checker_actor = %s, checker_actioned_at = NOW()"
            extra, params = "", []
            if dms:
                retain = _utc_now() + timedelta(days=RETENTION_DAYS)
                extra = ", dms_request_id = %s, dms_doc_number = %s, dms_doc_version = %s, applied_at = NOW(), retain_until = %s"
                params = [dms["request_id"], dms["doc_number"], dms["doc_version"], retain]
            cursor.execute(
                f"UPDATE document_change_request SET status = %s, {stamp}, rejection_reason = %s, updated_at = NOW(){extra} "
                "WHERE request_id = %s AND status = %s",
                (new_status, by, remark if action in ("return", "reject") else row.get("rejection_reason"), *params, request_id,
                 row["status"]),
            )
            if cursor.rowcount != 1:
                conn.rollback()
                return jsonify({"error": "The document change request changed meanwhile; reload it."}), 409
            application_history.audit(cursor, request_id, f"{role}_{action}", role, {"status": row["status"]}, {
                "status": new_status, "by": by, **({"remark": remark} if remark else {}), "vendor_id": row["vendor_id"],
                **({"dms": dms} if dms else {}),
            }, entity_type=CHANGE_ENTITY)
            if dms:
                application_history.audit(cursor, row["vendor_id"], "document_changed", "checker", None, {
                    "request_id": request_id, "doc_type": row["doc_type"], "kind": row["kind"], "by": by, **dms,
                })
            conn.commit()
            row = _read_change(cursor, request_id)
    except MySQLError as err:
        return _db_error(err)
    log.info("DOCUMENT_CHANGE_%s_%s request=%s by=%s", role.upper(), action.upper(), request_id, by)
    return jsonify(_change_for_las(row)), 200
