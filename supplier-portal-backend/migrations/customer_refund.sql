-- The Refund screen's table (2026-11-20). Run once on the portal database, after customer_notification.sql and
-- customer_notification_attachment.sql; idempotent (IF NOT EXISTS).
--   customer_refund   one refund the bank's checker approved in LAS (refund request RF-xxxx), as LAS pushed it with its
--                     notification (type refund, notification_center.py). Written in the same transaction as the notification and
--                     its Refund Details PDF, so a refund is never kept unapproved, never twice (UNIQUE vendor_id + refund_ref) and
--                     never without the notification that carries its PDF. The portal has no route that creates, edits or removes
--                     one: the Refund screen (customer_refunds.py) only reads them, for the signed-in customer.
-- Until this table exists a refund push from LAS is answered 503 (logged once at error level), so LAS's outbox keeps it and sends it
-- again once the table is there: nothing is lost.

CREATE TABLE IF NOT EXISTS customer_refund (
  refund_id         BIGINT         NOT NULL AUTO_INCREMENT,
  vendor_id         INT            NOT NULL,
  notification_id   BIGINT         NOT NULL,              -- the communication that carries the PDF
  refund_ref        VARCHAR(40)    NOT NULL,              -- LAS's refund request id (RF-xxxxxxxx)
  amount            DECIMAL(15,2)  NOT NULL,              -- total refunded, in the currency below
  currency          CHAR(3)        NOT NULL DEFAULT 'INR',
  refund_date       DATE           NULL,                  -- the refund's date on the Refund Details PDF
  approved_at       DATETIME       NOT NULL,              -- when the checker approved it (UTC)
  status            VARCHAR(20)    NOT NULL DEFAULT 'Approved',
  sanction_nos      VARCHAR(300)   NULL,                  -- comma separated
  drawdown_nos      VARCHAR(300)   NULL,                  -- comma separated
  receipts_json     MEDIUMTEXT     NULL,                  -- the receipts refunded: [{receiptNo, receiptDate, utrNo, sanctionNo, disbursementNo, receiptAmount, keptForDues, refundAmount}]
  created_at        TIMESTAMP      NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (refund_id),
  UNIQUE KEY uk_customer_refund_ref (vendor_id, refund_ref),
  UNIQUE KEY uk_customer_refund_notification (notification_id),
  KEY idx_customer_refund_vendor (vendor_id, approved_at),
  CONSTRAINT fk_customer_refund_vendor FOREIGN KEY (vendor_id) REFERENCES vendor (vendor_id),
  CONSTRAINT fk_customer_refund_notification FOREIGN KEY (notification_id) REFERENCES customer_notification (notification_id)
);
