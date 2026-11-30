"""The customer's documents in SAP: T017 (service zfs_sd_lasdoc, binding zfs_sb_lasdoc_o4, entity LasCustomerDocument), bytes in SAP DMS
(SAP-SCHEMA-PLAN §3.2, §11; AGENTS.md: files live in DMS, tracked by T017). Replaces the portal's `onboarding_document` table and its
DbContainer shim (document_store.py, deleted).

Done the way LAS does it (SAP, 2026-11-27; there are no custom UploadContent / GetContent / Withdraw actions on T017):

    upload    DMS Upload (services/sap_dms.py), then POST the T017 link row (State D, DocCategory C67, DocType D01..D06, DocTypeId, Holder,
              RoundNo, Sha256, OriginalName, UploadedAt, UploadedByUser, Source PORTAL). If the link is refused the new DMS document is flagged.
    withdraw  PATCH the link State X (If-Match), then the DMS deletion flag (best effort). DMS never deletes physically.
    content   the link row is read for the customer's OWN RequestID first (ownership), then DMS GetOriginal.

T017 `State` (§3.2): D draft, S submitted, H held for approval, A approved, R replaced, X withdrawn, U upload not linked. State C is ASSUMED for
a file staged for a document change request (T046), so it never shows in the customer's own list: not in the plan, to be confirmed.

Nothing is kept in memory; every call reads or writes SAP.
"""
import hashlib
import logging
from datetime import datetime, timezone

from portal.integrations import sap_client
from portal.services import document_checklist, sap_dms, sap_doc_changes

log = logging.getLogger(__name__)

# ---- SAP names -------------------------------------------------------------------------------------------------------------------
# T017 is the one entity whose property names are confirmed: CamelCase (SAP-SCHEMA-PLAN §3.2, verified). Keep them CamelCase.
SERVICE = "zfs_sd_lasdoc"                 # service as the code has always named it (plan §12 says ZAPI_FS_LAS_WEB_T017_O4: to reconcile)
BINDING = "zfs_sb_lasdoc_o4"
ENTITY_SET = "LasCustomerDocument"
CATEGORY = "C67"          # DMS category of customer documents (the link row carries it)
SOURCE = "PORTAL"
STATE_WITHDRAWN = "X"

# portal key -> T017 property (CamelCase, confirmed)
P_DOC = {
    "request_id": "RequestID", "doc_number": "DocNumber", "doc_version": "DocVersion", "doc_type_id": "DocTypeId", "doc_type_code": "DocType",
    "holder": "Holder", "state": "State", "round": "RoundNo", "original_name": "OriginalName", "file_name": "FileName",
    "file_size": "FileSize", "mime_type": "MimeType", "uploaded_at": "UploadedAt", "uploaded_by": "UploadedByUser", "source": "Source",
    "category": "DocCategory", "sha256": "Sha256", "description": "Description",
    "created_by": "CreatedBy", "created_date": "CreatedDate", "created_time": "CreatedTime",   # nothing on the SAP side fills these (SAP, 2026-11-27)
}
CREATED_BY = "portal"   # CHAR 12 at most

LISTED_STATES = ("D", "S", "H", "A")  # what the customer's own list shows (replaced / withdrawn / unlinked rows are history)
STAGED_STATE = "D"                    # a file staged for a T046 request is an ordinary State D row (SAP: there is no State C); T046 points at it

# The portal's document types (ids shared exactly with LAS) and how many files each takes.
DOCUMENT_TYPES = {doc_id: (spec["label"], int(spec.get("max_files", 1))) for doc_id, spec in document_checklist.CONFIG["types"].items()}
DOCUMENT_MAX_BYTES = 5 * 1024 * 1024  # exactly 5,242,880 bytes is accepted
# One identity kit per key individual (up to 20) and the signatory's, besides the entity's own and the banking documents.
DOCUMENT_MAX_PER_VENDOR = 150
# A file must actually start the way its extension says, so a renamed .exe is not accepted as a PDF.
DOCUMENT_SIGNATURES = {".pdf": b"%PDF", ".png": b"\x89PNG\r\n\x1a\n", ".jpg": b"\xff\xd8\xff", ".jpeg": b"\xff\xd8\xff"}
DOCUMENT_CONTENT_TYPES = {".pdf": "application/pdf", ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg"}
# The portal types SAP has a document type code for (DMS category C67); every other type is filed under D06 and keeps its real id in DocTypeId.
LAS_TYPES = {"pan": "D01", "aadhaar": "D02", "gstin": "D03", "bank": "D04", "cin": "D05", "other": "D06"}


class StorageError(Exception):
    """The documents could not be read or written right now; the message says what to tell the customer."""


def _wrap(err):
    if err.code == "NOT_FOUND":
        return err
    log.warning("SAP_DOCUMENTS_FAILED %s %s", err.code, err.detail)
    return StorageError("Document storage is not available right now. Please try again.")


def _lit(value):
    return sap_client.odata_string(value)


def _view(row):
    """A T017 row in the shape the documents screens always had; `blob_name` is the DocNumber now."""
    doc_type = str(row.get(P_DOC["doc_type_id"]) or "").strip()
    # SAP's type field comes back upper-case ("PAN"), but every id the portal knows is lower-case ("pan"): without this the form's slots
    # (keyed by id) never match the uploaded list, and a file just uploaded vanished from its row and the preview.
    if doc_type.lower() in DOCUMENT_TYPES:
        doc_type = doc_type.lower()
    return {
        "type": doc_type,
        "original_name": row.get(P_DOC["original_name"]) or row.get(P_DOC["file_name"]) or "",
        "size": int(row.get(P_DOC["file_size"]) or 0),
        "uploaded_at": row.get(P_DOC["uploaded_at"]),
        "blob_name": str(row.get(P_DOC["doc_number"]) or ""),
        "holder": str(row.get(P_DOC["holder"]) or ""),
        "held": True,  # the file is in DMS: it can always be previewed
        "state": row.get(P_DOC["state"]) or "",
        "version": str(row.get(P_DOC["doc_version"]) or ""),
        "sha256": row.get(P_DOC["sha256"]) or "",
        "doc_type_code": row.get(P_DOC["doc_type_code"]) or LAS_TYPES.get(doc_type, "D06"),
        "etag": row.get("@odata.etag"),
    }


def list_for_customer(request_id, states=LISTED_STATES, *, top=500, include_staged=False):
    """The customer's documents in these states, oldest first. Files staged for a not-yet-applied document change request are left out
    (they are not the customer's documents yet) unless `include_staged`. Raises StorageError."""
    state_filter = " or ".join(f"{P_DOC['state']} eq {_lit(state)}" for state in states)
    try:
        rows, _ = sap_client.query(
            SERVICE, ENTITY_SET, binding=BINDING, top=top, orderby=f"{P_DOC['uploaded_at']} asc",
            filter=f"{P_DOC['request_id']} eq {_lit(request_id)} and ({state_filter})")
        hidden = set() if include_staged else sap_doc_changes.staged_numbers(request_id)
    except sap_client.SapError as err:
        raise _wrap(err) from err
    return [_view(row) for row in rows if str(row.get(P_DOC["doc_number"]) or "").strip().lstrip("0") not in hidden]


def find(request_id, doc_number, states=None):
    """One of the customer's documents by DocNumber (staged files included), or None (also when it belongs to another customer)."""
    for item in list_for_customer(request_id, states or LISTED_STATES, include_staged=True):
        if item["blob_name"] == str(doc_number):
            return item
    return None


def upload(request_id, doc_type, file_name, mime_type, content, *, holder="", round_no=0, state="D", uploaded_by=""):
    """File one file in DMS and link it with a T017 row; returns its document number. The same bytes for the same slot are one document (the
    existing row's number comes back), so a double click or a retry does not file a second copy. A refused link row flags the new DMS
    document. Raises StorageError / sap_client.SapError for the refusals SAP itself gives (FILE_TOO_LARGE 413, UNSUPPORTED_TYPE 415, ...)."""
    sha256 = hashlib.sha256(content).hexdigest()
    try:
        same = [item for item in list_for_customer(request_id, LISTED_STATES)
                if item["sha256"] == sha256 and item["type"] == doc_type and item["holder"] == (holder or "")]
    except StorageError:
        raise
    if same:
        return same[0]["blob_name"]
    try:
        number, version = sap_dms.upload(file_name, mime_type, content, description=file_name)
    except sap_client.SapError as err:
        raise _wrap(err) from err
    moment = datetime.now(timezone.utc)
    now = moment.strftime("%Y-%m-%dT%H:%M:%SZ")
    link = {
        P_DOC["request_id"]: request_id, P_DOC["doc_number"]: number, P_DOC["doc_version"]: version, P_DOC["file_name"]: file_name[:255],
        P_DOC["original_name"]: file_name[:255], P_DOC["mime_type"]: mime_type, P_DOC["file_size"]: len(content), P_DOC["sha256"]: sha256,
        P_DOC["doc_type_id"]: doc_type, P_DOC["doc_type_code"]: LAS_TYPES.get(doc_type, "D06"), P_DOC["category"]: CATEGORY,
        P_DOC["holder"]: holder or "", P_DOC["state"]: state, P_DOC["round"]: int(round_no or 0), P_DOC["uploaded_at"]: now,
        P_DOC["uploaded_by"]: uploaded_by or f"portal:{request_id}", P_DOC["source"]: SOURCE, P_DOC["description"]: file_name[:40],
        # nothing on the SAP side fills these. Date as YYYY-MM-DD and time as HH:MM:SS (the format of LAS's localStamp() is to be confirmed).
        P_DOC["created_by"]: CREATED_BY[:12], P_DOC["created_date"]: moment.strftime("%Y-%m-%d"), P_DOC["created_time"]: moment.strftime("%H:%M:%S"),
    }
    try:
        sap_client.post(SERVICE, ENTITY_SET, link, binding=BINDING)
    except sap_client.SapError as err:
        sap_dms.flag_for_deletion(number, (version,))   # the document is not tracked in T017: do not leave it in DMS
        if err.code in ("FILE_TOO_LARGE", "UNSUPPORTED_TYPE", "SLOT_FULL", "DOC_LIMIT", "DUPLICATE_KEY"):
            raise
        raise _wrap(err) from err
    return number


def withdraw(request_id, doc_number):
    """Withdraw one of the customer's documents: the link row goes to State X first (so it vanishes from every list), then the DMS
    deletion flag is set. A document that is not there is already gone."""
    item = find(request_id, doc_number)
    if item is None:
        return False
    path = sap_client.entity_path(ENTITY_SET, **{P_DOC["request_id"]: request_id, P_DOC["doc_number"]: item["blob_name"],
                                                 P_DOC["doc_version"]: item["version"] or sap_dms.DEFAULT_VERSION})
    try:
        sap_client.patch(SERVICE, path, {P_DOC["state"]: STATE_WITHDRAWN}, item["etag"] or "*", binding=BINDING)
    except sap_client.SapError as err:
        if err.code == "NOT_FOUND":
            return False
        raise _wrap(err) from err
    sap_dms.flag_for_deletion(item["blob_name"], (item["version"] or sap_dms.DEFAULT_VERSION,))
    return True


def content(request_id, doc_number):
    """(bytes, mime_type, file_name) of one of the customer's own documents. Raises StorageError; LookupError when it is not theirs: the
    link row is read for this customer's RequestID first, DMS is only asked for a number that row names."""
    item = find(request_id, doc_number)
    if item is None:
        raise LookupError("Document not found.")
    try:
        data, mime, name = sap_dms.get_original(item["blob_name"], item["version"] or sap_dms.DEFAULT_VERSION)
    except sap_client.SapError as err:
        if err.code == "NOT_FOUND":
            raise LookupError("Document not found.") from err
        raise _wrap(err) from err
    return data, mime or item.get("mime_type") or "application/octet-stream", name or item["original_name"]
