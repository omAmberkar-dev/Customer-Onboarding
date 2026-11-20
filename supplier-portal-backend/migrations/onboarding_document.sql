-- Customer onboarding documents, held in the portal database instead of Azure Blob Storage (2026-11-20). Run once on the portal
-- database; idempotent (IF NOT EXISTS).
--   onboarding_document   one uploaded file (PDF, JPG or PNG, at most 5 MB, validated as before) kept with the application until the
--                         LAS checker approves it. LAS reads it from GET /las/applications/<id> (content_base64) and copies it into SAP
--                         at that moment; the portal then deletes the bytes (las_integration.py, documents.release_documents).
--                         Also holds the files a customer stages in a document change request (doc_change/vendor_<id>/...), which
--                         used the same container.
-- The columns keep the names the portal already used for a stored file: blob_name is the file's unique key,
-- vendor_<id>/<type>_<random>.<ext> (doc_change/vendor_<id>/<id>_<random>.<ext> for a staged change), and metadata_json what was kept
-- beside it (doc_type, original_name percent-encoded, uploaded_at, sha256). Nothing here is an Azure resource any more.
-- MEDIUMBLOB holds up to 16 MB; the portal accepts at most 5 MB a file. MySQL's max_allowed_packet must be above 5 MB (the 8.0
-- default is 64 MB).
-- Until the table exists, uploading or reading a document answers 503 in plain words (logged once at error level).

CREATE TABLE IF NOT EXISTS onboarding_document (
  blob_name       VARCHAR(400)  NOT NULL,
  vendor_id       INT           NOT NULL,
  metadata_json   TEXT          NULL,
  size_bytes      INT           NOT NULL,
  content         MEDIUMBLOB    NOT NULL,
  created_at      TIMESTAMP     NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (blob_name),
  KEY idx_onboarding_document_vendor (vendor_id)
);
