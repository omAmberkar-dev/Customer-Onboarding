-- The PDFs LAS emailed with each communication (2026-11-17). Run once on the portal database, after customer_notification.sql;
-- idempotent (IF NOT EXISTS).
--   customer_notification_attachment   one file LAS attached to the email (a Sanction / Drawdown Memo, an invoice, Refund
--                                      Details), the very bytes the customer was sent, kept with its notification
--                                      (notification_center.py). Written once, with the notification, in the same transaction;
--                                      the portal has no route that changes or removes one. Only PDFs are kept.
-- Until this table exists, a push from LAS that carries files is answered 503 (logged once at error level), so LAS's outbox
-- keeps it and sends it again once the table is there: nothing is lost, nothing is kept without its PDF.
-- MEDIUMBLOB holds up to 16 MB; LAS sends at most 5 MB a file and 15 MB a push (approval-mail.mjs portalFiles). MySQL's
-- max_allowed_packet must be above 5 MB (the 8.0 default is 64 MB).

CREATE TABLE IF NOT EXISTS customer_notification_attachment (
  attachment_id     BIGINT         NOT NULL AUTO_INCREMENT,
  notification_id   BIGINT         NOT NULL,
  seq               SMALLINT       NOT NULL,              -- the file's place in the email, from 1
  file_name         VARCHAR(255)   NOT NULL,              -- as emailed
  content_type      VARCHAR(100)   NOT NULL,              -- application/pdf
  size_bytes        INT            NOT NULL,
  sha256            CHAR(64)       NOT NULL,              -- of content, for audit: the copy is the one sent
  content           MEDIUMBLOB     NOT NULL,
  created_at        TIMESTAMP      NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (attachment_id),
  UNIQUE KEY uk_customer_notification_attachment (notification_id, seq),
  CONSTRAINT fk_customer_notification_attachment FOREIGN KEY (notification_id) REFERENCES customer_notification (notification_id)
);
