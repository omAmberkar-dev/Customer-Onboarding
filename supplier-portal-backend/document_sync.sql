-- Customer documents between the portal and LAS (document_sync.py, 2026-11-16). Run once on the portal database.
-- Every statement is idempotent (IF NOT EXISTS), so running it twice changes nothing. Until it is run, the routes that need
-- these tables answer 503 "Document requests are not available yet." and the customer's lists show nothing.
--
--   document_transfer        one row per customer and file (SHA-256): LAS's copy of an onboarding document from the portal's
--                            blob storage into SAP DMS at the checker's approve. status: transferred | failed (no row = pending).
--                            retain_until = transferred_at + 30 days: after it the blob is eligible for deletion (no job deletes
--                            it yet). Times are UTC.
--   document_change_request  an active customer's request to add or replace a document: the staged file (blob
--                            doc_change/vendor_<id>/...), the LAS maker's and checker's steps, and the DMS result the checker's
--                            approve recorded. Statuses as vendor_update_request: update requested | sent for approval | approved |
--                            rejected | returned.

CREATE TABLE IF NOT EXISTS document_transfer (
  transfer_id      INT           NOT NULL AUTO_INCREMENT,
  vendor_id        INT           NOT NULL,
  blob_name        VARCHAR(400)  NOT NULL,
  doc_type         VARCHAR(20)   NOT NULL,                -- the portal's type: pan | aadhaar | gstin | bank | cin | other
  las_doc_type     VARCHAR(4)    NOT NULL,                -- SAP DMS category C67 type: D01 .. D06
  sha256           CHAR(64)      NOT NULL,
  original_name    VARCHAR(255)  NULL,
  status           VARCHAR(20)   NOT NULL,                -- pending | transferred | failed
  sap_request_id   VARCHAR(10)   NULL,                    -- the T009 RequestID the T017 link names
  dms_doc_number   VARCHAR(25)   NULL,                    -- without leading zeros, as T017 holds it
  dms_doc_version  VARCHAR(2)    NULL,
  error            VARCHAR(500)  NULL,                    -- the last failure, for LAS's retry
  attempts         INT           NOT NULL DEFAULT 0,
  transferred_by   VARCHAR(100)  NULL,
  transferred_at   DATETIME      NULL,
  retain_until     DATETIME      NULL,
  created_at       DATETIME      NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updated_at       DATETIME      NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (transfer_id),
  UNIQUE KEY uq_document_transfer (vendor_id, sha256),
  KEY ix_document_transfer_retain (status, retain_until)
);

CREATE TABLE IF NOT EXISTS document_change_request (
  request_id           INT           NOT NULL AUTO_INCREMENT,
  vendor_id            INT           NOT NULL,
  kind                 VARCHAR(10)   NOT NULL,            -- add | replace
  doc_type             VARCHAR(20)   NOT NULL,
  las_doc_type         VARCHAR(4)    NOT NULL,
  replaces_doc_number  VARCHAR(25)   NULL,                -- the DMS document a replace makes a new version of
  staged_blob_name     VARCHAR(400)  NOT NULL,
  original_name        VARCHAR(255)  NOT NULL,
  mime_type            VARCHAR(50)   NOT NULL,
  size                 INT           NOT NULL,
  sha256               CHAR(64)      NOT NULL,
  customer_note        VARCHAR(500)  NULL,
  status               VARCHAR(30)   NOT NULL,
  requested_by         VARCHAR(255)  NULL,
  requested_at         DATETIME      NOT NULL DEFAULT CURRENT_TIMESTAMP,
  maker_actor          VARCHAR(100)  NULL,
  maker_actioned_at    DATETIME      NULL,
  checker_actor        VARCHAR(100)  NULL,
  checker_actioned_at  DATETIME      NULL,
  rejection_reason     VARCHAR(500)  NULL,                -- the latest return / rejection remark (shown to the customer)
  dms_request_id       VARCHAR(10)   NULL,
  dms_doc_number       VARCHAR(25)   NULL,
  dms_doc_version      VARCHAR(2)    NULL,
  applied_at           DATETIME      NULL,
  retain_until         DATETIME      NULL,                -- applied + 30 days: the staged blob is then eligible for deletion
  updated_at           DATETIME      NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (request_id),
  KEY ix_document_change_vendor (vendor_id, status),
  KEY ix_document_change_status (status)
);
