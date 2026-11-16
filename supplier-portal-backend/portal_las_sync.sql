-- Portal <-> LAS synchronisation (2026-11-16). Run once on the portal database, after customer_notification_read.sql.
-- Every statement is idempotent (IF NOT EXISTS), so running it twice changes nothing.
--
--   loan_application        NO LONGER USED (2026-11-16). The portal now passes a customer's loan application straight to LAS,
--                           which creates it in SAP (ZFS_LAS_WEB_T001, Status 01 Pending) and is the only place it is kept;
--                           loan_applications.py reads its status back from LAS. No portal code reads or writes this table,
--                           so it need not be created; where it already exists it can be left (or dropped) without effect.
--                           Its CREATE below is kept only as a record of the old design.
--   customer_notification   a communication LAS sent the customer (sanction / drawdown memo, invoice, other emails), pushed by
--                           LAS through POST /las/notifications (notification_center.py). source_key is LAS's own key for the
--                           communication, so a repeated push is ignored, never a second notification.
-- Read marks for both live in customer_notification_read (customer_notification_read.sql).
--
-- SUPERSEDED for customer_notification and customer_notification_read (2026-11-16): create both from customer_notification.sql,
-- which adds `body` (the email's content) and `application_ref` that notification_center.py now writes and reads. The two
-- CREATEs below are the older definitions, kept as a record; run customer_notification.sql first, so these (IF NOT EXISTS)
-- change nothing. A customer_notification table already made from this file needs the two columns added (see
-- customer_notification.sql); until then the Notification Center answers LAS's pushes with 503 and LAS retries them.

CREATE TABLE IF NOT EXISTS customer_notification_read (
  vendor_id       INT          NOT NULL,
  notification_id VARCHAR(120) NOT NULL,
  read_at         DATETIME     NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (vendor_id, notification_id)
);

-- NO LONGER USED since 2026-11-16 (see above): loan applications live only in LAS / SAP.
CREATE TABLE IF NOT EXISTS loan_application (
  application_id    INT            NOT NULL AUTO_INCREMENT,
  vendor_id         INT            NOT NULL,
  status            VARCHAR(30)    NOT NULL,              -- submitted | converting | returned | rejected | forwarded
  round_no          INT            NOT NULL DEFAULT 1,
  requested_amount  DECIMAL(18,2)  NOT NULL,
  currency          VARCHAR(3)     NOT NULL DEFAULT 'INR',
  tenure_months     INT            NULL,
  start_date        DATE           NULL,
  purpose           VARCHAR(500)   NOT NULL,
  collateral        JSON           NOT NULL,              -- [{security_name, isin, quantity}]
  customer_remarks  VARCHAR(1000)  NULL,
  submitted_at      DATETIME       NOT NULL,
  maker_actor       VARCHAR(100)   NULL,
  maker_actioned_at DATETIME       NULL,
  decision_remark   VARCHAR(1000)  NULL,                  -- the maker's reason for the latest return / rejection
  converting_by     VARCHAR(100)   NULL,                  -- the LAS maker creating the LAS application (a lock)
  converting_at     DATETIME       NULL,
  las_ref           VARCHAR(40)    NULL,                  -- <company code>-<SrNo> of the LAS application (ZFS_LAS_WEB_T001)
  las_status        VARCHAR(30)    NULL,                  -- under_review | approved | not_approved, from LAS's journey
  las_stage         VARCHAR(30)    NULL,                  -- the journey stage (with_checker, returned_to_maker, ...)
  las_sanction_no   VARCHAR(40)    NULL,
  las_synced_at     DATETIME       NULL,
  created_at        TIMESTAMP      NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updated_at        TIMESTAMP      NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  PRIMARY KEY (application_id),
  UNIQUE KEY uk_loan_application_las_ref (las_ref),
  KEY idx_loan_application_vendor (vendor_id),
  KEY idx_loan_application_status (status),
  CONSTRAINT fk_loan_application_vendor FOREIGN KEY (vendor_id) REFERENCES vendor (vendor_id)
);

CREATE TABLE IF NOT EXISTS customer_notification (
  notification_id   BIGINT         NOT NULL AUTO_INCREMENT,
  vendor_id         INT            NOT NULL,
  source_key        VARCHAR(160)   NOT NULL,              -- LAS's key for the communication (dedupe)
  type              VARCHAR(20)    NOT NULL,              -- memo | invoice | email | agreement
  subject           VARCHAR(300)   NOT NULL,
  summary           VARCHAR(1000)  NULL,
  sent_to           VARCHAR(200)   NULL,                  -- the address LAS emailed
  sanction_no       VARCHAR(40)    NULL,
  drawdown_no       VARCHAR(40)    NULL,
  doc_kind          VARCHAR(20)    NULL,                  -- sanction | drawdown (a document the customer may open)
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
