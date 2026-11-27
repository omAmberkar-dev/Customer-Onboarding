"""SAP DMS, called directly with the portal's SAP technical user: the same service LAS uses (ZFS_SD_ALMDMSDOC, binding zfs_sb_almdmsdoc_o4_api),
with the contract read from LAS's working code (SAP / LASCC-Re-Architecture, 2026-11-27).

    Upload              POST Document/SAP__self.Upload   body {FileName, MimeType, Description (max 40), Content}
                        content = base64url WITH "=" padding; NO category or type here (those live in the link rows T015/T017)
                        answer {DocumentNumber (padded: stored here without leading zeros), DocumentVersion ("00" by default)}
    Deletion flag       POST Document(DocumentNumber='<25 padded>',DocumentVersion='<v>')/SAP__self.SetDeletionFlag   body {} (no If-Match);
                        every version of a multi-version document is flagged. DMS never deletes physically.
    Download            GET  Document(DocumentNumber='<25 padded>',DocumentVersion='<v>')/SAP__self.GetOriginal()  -> {FileName, MimeType, Content}
    New version         POST .../SAP__self.CreateNewVersion  (same body as Upload; not used yet)

The portal files a signed agreement here and only quotes its number in T047.signed_doc_number (no T015 link from the portal). Customer
documents are filed here and then linked by a T017 row (services/sap_documents.py). Nothing is kept in process memory.
"""
import base64
import binascii
import logging

from portal.integrations import sap_client

log = logging.getLogger(__name__)

SERVICE = "zfs_sd_almdmsdoc"
BINDING = "zfs_sb_almdmsdoc_o4_api"
ENTITY = "Document"
ACTION_UPLOAD = "SAP__self.Upload"
ACTION_FLAG = "SAP__self.SetDeletionFlag"
FUNCTION_ORIGINAL = "SAP__self.GetOriginal"
NUMBER_WIDTH = 25
DEFAULT_VERSION = "00"
DESCRIPTION_MAX = 40


def encode(content):
    """DMS wants base64url with '=' padding."""
    return base64.urlsafe_b64encode(content).decode("ascii")


def decode(text):
    """The bytes of a base64url answer (padding restored if DMS left it off). ValueError when it is not base64."""
    text = str(text or "")
    try:
        return base64.urlsafe_b64decode((text + "=" * (-len(text) % 4)).encode("ascii"))
    except (binascii.Error, ValueError) as err:
        raise ValueError("The document content is not valid base64.") from err


def padded(doc_number):
    """A document number as DMS URLs take it (zero padded to 25)."""
    return str(doc_number).strip().zfill(NUMBER_WIDTH)


def bare(doc_number):
    """The number without leading zeros, as T047 stores it ('' stays '')."""
    return str(doc_number or "").strip().lstrip("0")


def _key(doc_number, version):
    return f"{ENTITY}(DocumentNumber={sap_client.odata_string(padded(doc_number))},DocumentVersion={sap_client.odata_string(version or DEFAULT_VERSION)})"


def upload(file_name, mime_type, content, description=""):
    """File `content` in DMS; returns (document number without leading zeros, version). Raises sap_client.SapError; nothing was filed unless the
    answer carried a number."""
    body = {"FileName": file_name[:255], "MimeType": mime_type, "Description": description[:DESCRIPTION_MAX], "Content": encode(content)}
    answer, _ = sap_client.request(SERVICE, "POST", f"{ENTITY}/{ACTION_UPLOAD}", json=body, binding=BINDING)
    number = bare((answer or {}).get("DocumentNumber"))
    if not number:
        raise sap_client.SapError("SAP_NO_DOCUMENT", "We couldn't file your document. Please try again.", 502, "DMS Upload answered without a DocumentNumber")
    return number, str((answer or {}).get("DocumentVersion") or DEFAULT_VERSION)


def upload_signed_agreement(file_name, content, description=""):
    """The signed agreement PDF -> DMS. Returns the document number (no leading zeros) for T047.signed_doc_number."""
    return upload(file_name, "application/pdf", content, description)[0]


def get_original(doc_number, version=DEFAULT_VERSION):
    """(bytes, mime_type, file_name) of one stored document version. Raises sap_client.SapError (NOT_FOUND for no such document)."""
    answer, _ = sap_client.request(SERVICE, "GET", f"{_key(doc_number, version)}/{FUNCTION_ORIGINAL}()", binding=BINDING)
    try:
        content = decode((answer or {}).get("Content"))
    except ValueError as err:
        raise sap_client.SapError("SAP_BAD_RESPONSE", "The document could not be read. Please try again.", 502, str(err)) from err
    return content, (answer or {}).get("MimeType") or "application/octet-stream", (answer or {}).get("FileName") or ""


def flag_for_deletion(doc_number, versions=(DEFAULT_VERSION,)):
    """Set the DMS deletion flag on every given version (an upload whose link row was refused, or a withdrawn document). Best effort: a
    failure is logged with the number so it can be flagged by hand, never raised, because the customer's answer must not depend on it.
    True when every version was flagged."""
    done = True
    for version in versions:
        try:
            sap_client.request(SERVICE, "POST", f"{_key(doc_number, version)}/{ACTION_FLAG}", json={}, binding=BINDING)
        except sap_client.SapError as err:
            done = False
            log.error("DMS_NOT_FLAGGED document=%s version=%s: %s %s", doc_number, version, err.code, err.detail)
    return done
