-- The Notification Center's two tables (2026-11-16). Run once on the portal database; idempotent (IF NOT EXISTS).
-- Without them every communication LAS pushes (POST /las/notifications, notification_center.py) is lost: the root cause of the
-- empty Notification Center found on 2026-11-16 (fsnxtdev-dbserver / supplier_portal had neither table).
--   customer_notification_read  which items the customer has read (Notification Center and header bell)
--   customer_notification       one communication LAS sent the customer: an email (customer creation, sanction, drawdown,
--                               approvals, other notices), a memo or an invoice. source_key is LAS's own key for it, so a
--                               repeated push is ignored (UNIQUE vendor_id + source_key): never a second notification.
-- Same definitions as portal_las_sync.sql, plus `body` (the email's content) and `application_ref` (the customer request /
-- application reference), which the 2026-11-16 brief asks the Notification Center to show.
-- Where customer_notification was already created from portal_las_sync.sql (without those two columns), add them once:
--   ALTER TABLE customer_notification ADD COLUMN body MEDIUMTEXT NULL AFTER summary,
--                                     ADD COLUMN application_ref VARCHAR(40) NULL AFTER sent_to;
-- Until the tables are right, POST /las/notifications answers 503 (logged once at error level) so LAS's outbox retries.

CREATE TABLE IF NOT EXISTS customer_notification_read (
  vendor_id       INT          NOT NULL,
  notification_id VARCHAR(120) NOT NULL,
  read_at         DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (vendor_id, notification_id)
);

CREATE TABLE IF NOT EXISTS customer_notification (
  notification_id   BIGINT         NOT NULL AUTO_INCREMENT,
  vendor_id         INT            NOT NULL,
  source_key        VARCHAR(160)   NOT NULL,              -- LAS's key for the communication (dedupe)
  type              VARCHAR(20)    NOT NULL,              -- memo | invoice | email | agreement | receipt | allocation (2026-11-19: no schema change, the column is free text)
  subject           VARCHAR(300)   NOT NULL,
  summary           VARCHAR(1000)  NULL,
  body              MEDIUMTEXT     NULL,                  -- the email's content as sent (plain text or sanitised HTML)
  sent_to           VARCHAR(200)   NULL,                  -- the address LAS emailed
  application_ref   VARCHAR(40)    NULL,                  -- customer request / application reference
  sanction_no       VARCHAR(40)    NULL,
  drawdown_no       VARCHAR(40)    NULL,
  doc_kind          VARCHAR(20)    NULL,                  -- sanction | drawdown | invoice (a document the customer may open)
  doc_id            VARCHAR(200)   NULL,
  attachment        VARCHAR(300)   NULL,                  -- the attached file's name(s), as emailed
  sent_at           DATETIME       NOT NULL,
  sent_by           VARCHAR(100)   NULL,
  created_at        TIMESTAMP      NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (notification_id),
  UNIQUE KEY uk_customer_notification_source (vendor_id, source_key),
  KEY idx_customer_notification_vendor (vendor_id, sent_at),
  CONSTRAINT fk_customer_notification_vendor FOREIGN KEY (vendor_id) REFERENCES vendor (vendor_id)
);
