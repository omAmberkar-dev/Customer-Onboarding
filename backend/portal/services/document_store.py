"""Where the customer's uploaded documents are kept: the portal database (onboarding_document.sql), not blob storage.

The onboarding documents and the files staged for a document change request were kept in an Azure Blob container. They are
now rows of `onboarding_document`, so LAS can read each file from GET /las/applications/<id> (content_base64) and copy it into SAP
when its checker approves. `DbContainer` keeps the few calls the callers already make (list_blobs, upload_blob, delete_blob,
get_blob_client().download_blob().readall()), so the upload, listing, preview, delete and change-request code did not have to change;
nothing here talks to Azure. Every failure is a `StorageError` saying what to tell the customer, never a database error.
"""
import json
import logging
import re
from dataclasses import dataclass, field

from mysql.connector import Error as MySQLError

from portal.core.db import get_connection

log = logging.getLogger(__name__)

_MISSING_TABLE = (1146, 1054)
_VENDOR_OF = re.compile(r"(?:^|/)vendor_(\d+)/")


class StorageError(Exception):
    """The documents could not be read or written right now."""


@dataclass
class ContentSettings:
    """What a stored file is (kept for callers that name its content type; the type is also known from its extension)."""
    content_type: str = "application/octet-stream"


@dataclass
class StoredFile:
    name: str
    size: int
    metadata: dict = field(default_factory=dict)
    held: bool = True  # False once its bytes were sent to LAS and released (release_blob): the row is only its record


def _fail(err, what):
    if getattr(err, "errno", None) in _MISSING_TABLE:
        log.error("ONBOARDING_DOCUMENT_TABLE_MISSING: run onboarding_document.sql on the portal database (%s)", err)
        return StorageError("Document storage is not set up yet. Please try again later.")
    log.error("ONBOARDING_DOCUMENT_STORE_FAILED (%s): %s", what, err)
    return StorageError("Document storage is not available right now. Please try again.")


class _Db:
    def __enter__(self):
        try:
            self.conn = get_connection()
            self.cursor = self.conn.cursor(dictionary=True)
        except MySQLError as err:
            raise _fail(err, "connect") from err
        return self.conn, self.cursor

    def __exit__(self, *exc):
        try:
            self.cursor.close()
        finally:
            self.conn.close()


def _vendor_id(name, metadata):
    match = _VENDOR_OF.search(name)
    value = match.group(1) if match else (metadata or {}).get("vendor_id")
    return int(value) if str(value or "").isdigit() else 0


class _Download:
    def __init__(self, content):
        self._content = content

    def readall(self):
        return self._content


class _Client:
    def __init__(self, container, name):
        self._container, self._name = container, name

    def download_blob(self):
        return _Download(self._container.read(self._name))


class DbContainer:
    """The documents of every customer, as rows. Names are unique keys: vendor_<id>/<type>_<random>.<ext>."""

    def list_blobs(self, name_starts_with="", include=None):
        """The files whose name starts with the prefix, in name order, without their bytes: [StoredFile]."""
        try:
            with _Db() as (_, cursor):
                # SUBSTR rather than LIKE: "_" in vendor_84/ is a wildcard to LIKE.
                cursor.execute(
                    "SELECT blob_name, size_bytes, metadata_json, LENGTH(content) AS held_bytes FROM onboarding_document "
                    "WHERE SUBSTR(blob_name, 1, %s) = %s ORDER BY blob_name",
                    (len(name_starts_with), name_starts_with),
                )
                rows = cursor.fetchall()
        except MySQLError as err:
            raise _fail(err, "list") from err
        files = []
        for row in rows:
            try:
                metadata = json.loads(row["metadata_json"]) if row["metadata_json"] else {}
            except ValueError:
                metadata = {}
            files.append(StoredFile(row["blob_name"], int(row["size_bytes"]), metadata if isinstance(metadata, dict) else {}, held=bool(row["held_bytes"])))
        return files

    def upload_blob(self, name, data, overwrite=False, content_settings=None, metadata=None):
        content = bytes(data)
        try:
            with _Db() as (conn, cursor):
                try:
                    if overwrite:
                        cursor.execute("DELETE FROM onboarding_document WHERE blob_name = %s", (name,))
                    cursor.execute(
                        "INSERT INTO onboarding_document (blob_name, vendor_id, metadata_json, size_bytes, content) VALUES (%s, %s, %s, %s, %s)",
                        (name, _vendor_id(name, metadata), json.dumps(metadata or {}, separators=(",", ":")), len(content), content),
                    )
                    conn.commit()
                except MySQLError:
                    conn.rollback()
                    raise
        except MySQLError as err:
            raise _fail(err, "upload") from err

    def delete_blob(self, name):
        try:
            with _Db() as (conn, cursor):
                cursor.execute("DELETE FROM onboarding_document WHERE blob_name = %s", (name,))
                conn.commit()
        except MySQLError as err:
            raise _fail(err, "delete") from err

    def release_blob(self, name):
        """Drops a file's bytes but keeps its row (name, size, metadata): it was sent to LAS, which now holds it."""
        try:
            with _Db() as (conn, cursor):
                cursor.execute("UPDATE onboarding_document SET content = %s WHERE blob_name = %s", (b"", name))
                conn.commit()
        except MySQLError as err:
            raise _fail(err, "release") from err

    def read(self, name):
        try:
            with _Db() as (_, cursor):
                cursor.execute("SELECT content FROM onboarding_document WHERE blob_name = %s", (name,))
                row = cursor.fetchone()
        except MySQLError as err:
            raise _fail(err, "read") from err
        if row is None:
            raise StorageError("That document is no longer held.")
        if not row["content"]:
            raise StorageError("That document was sent to the bank's system and is no longer held here.")
        return bytes(row["content"])

    def get_blob_client(self, name):
        return _Client(self, name)
