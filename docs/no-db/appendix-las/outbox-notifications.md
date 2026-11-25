# Schema report: outbox and notifications (scope "outbox-notifications", new-table prefix NEW-F)

Paths are relative to `server/` unless they start with `src/`, `config/` or `docs/`. Read-only: no repo file was edited.

Files read in full: `workspace/portal-outbox-store.mjs`, `integrations/portal-outbox.mjs`, `integrations/portal.mjs`, `integrations/event-notices.mjs`, `integrations/portal-events.mjs`, `integrations/portal-tell.mjs`, `integrations/approval-mail.mjs`, `integrations/notifications.mjs`. Also read for context: `integrations/portal-sync.mjs`, `integrations/portal-loan-pushback.mjs`, `integrations/portal-agreement-notice.mjs`, `controllers/frontend-services.controller.mjs`, `controllers/command.controller.mjs`, `src/local-api/browser/portal-sync.js`, `src/local-api/browser/notifications.js`, `data/portal-outbox.json`.

---

## 0. Summary

- There is one durable store in scope: the portal outbox, a JSON file `data/portal-outbox.json` (`workspace/portal-outbox-store.mjs:20`). This violates AGENTS.md ("all data storage ... on SAP", "no files"). It must move to a SAP table (NEW-F-1).
- There is no communication log. A notice that the portal accepted leaves no LAS record, apart from the outbox row while it waits, the console log, and the approval result. NEW-F-2 and NEW-F-3 are proposed for that, with the attachment bytes in SAP DMS.
- One in-memory cache lives in `integrations/portal-events.mjs:299-309` (partner to PORTAL id, 10 min TTL). It is a cache of SAP-derived data and breaks the AGENTS.md no-cache rule. Flagging for the lead; the fix is to read `externalId` from SAP each time or accept the extra read.
- The biggest correctness risks found: (a) receipt, loan and collateral notice keys include `Date.now()`, so a replayed command sends a second notice; (b) if the outbox write fails while a notice is being queued, the notice is lost (`portal-outbox.mjs:113-114`); (c) a corrupt outbox file makes every later enqueue fail.

---

## 1. Store S1: portal outbox (SAP target: NEW-F-1)

### 1.1 Fields (outbox item)

Source: `workspace/portal-outbox-store.mjs:1-13` (header shape), `integrations/portal-outbox.mjs:40-49` (creation), `:91` (retry update).

| Field | JS type | Max / format seen | Required | Default | Where |
|---|---|---|---|---|---|
| `id` | string (UUID v4 from `randomUUID`) | 36 chars | yes | new on enqueue | portal-outbox.mjs:41 |
| `source_key` | string | <=160 chars (`portalSourceKey`, approval-mail.mjs:422-428, hash suffix if longer), charset `[A-Za-z0-9_.:/|-]` | yes | none | portal-outbox.mjs:42 |
| `portal_id` | string (digits) | not capped in code | yes | none | portal-outbox.mjs:43 |
| `body` | object (the full notice payload, see 4) | includes base64 PDFs, up to about 20 MB (see 6) | yes | none | portal-outbox.mjs:44 |
| `queuedAt` | ISO string | 24 chars | yes | first enqueue time, kept on replace (line 45) | portal-outbox.mjs:45 |
| `attempts` | number (int) | unbounded (stops only by age, 7 days) | yes | `before.attempts + 1` (line 46) | portal-outbox.mjs:46, :91 |
| `nextAt` | ISO string | 24 chars | yes | `now + backoff(attempts)` (line 47) | portal-outbox.mjs:47, :91 |
| `lastError` | string | sliced to 300 (line 48, :91) | yes | `""` | portal-outbox.mjs:48 |

File envelope: `{ version: 1, items: [...] }` (`STORE_VERSION`, store line 19, written at line 64 with 2-space indent).

Backoff (portal-outbox.mjs:31): `min(60000 * 2^(attempts-1), 3600000)` ms. Max age `PORTAL_OUTBOX_MAX_DAYS` default 7 (line 28). Retry tick `PORTAL_OUTBOX_RETRY_MS` default 60000 (line 29), first tick after 5 s (line 147).

### 1.2 Keys, uniqueness, lookups

- Natural key: `source_key`, one item per key. `enqueue` removes any item with the same `source_key` and inserts a new one with a new `id` (portal-outbox.mjs:39, :50). A newer push replaces the older one.
- Lookup by `id` in the flush update (line 79). Due scan is a filter on `nextAt <= now` (line 63). Count check is `items.length` (line 135). No other secondary lookup.
- Proposed SAP keys: primary `SOURCE_KEY CHAR(160)`. Secondary index on `NEXT_AT` for the due scan. Optional index on `PORTAL_ID`.

### 1.3 Status and transitions

No status field. State is implicit:

- queued (row exists, `nextAt` in the future)
- due (row exists, `nextAt <= now`)
- delivered: row removed (portal-outbox.mjs:81-85, log `PORTAL_NOTIFICATION_DELIVERED`)
- dropped: row removed. Reasons: non-retryable error (line 71: 400, 409, 422, 404 "No portal customer") or older than 7 days (line 70). Log `PORTAL_NOTIFICATION_DROPPED` (line 88).
- replaced: a newer push with the same `source_key` (line 50).

Retryable (portal-outbox.mjs:33): no status (network), status >= 500, 408, 429, or 404 whose message is exactly `HTTP 404`.

Proposed SAP status column: `STATUS CHAR(1)` with values Q (queued), D (delivered; row kept or moved to the log), X (dropped). Current code deletes rows, so the log (NEW-F-2) is what keeps the history.

### 1.4 Arrays and nested structures

- `body` nests the notice payload (section 4). Child tables are needed only for attachments (NEW-F-3) and for the `refund.receipts[]` array (section 4).
- No other arrays.

### 1.5 Lifecycle, retention, idempotency, concurrency

- Create: `deliverNotice` on a retryable error (portal-outbox.mjs:104-125, enqueue at :114).
- Update: `flushOutbox` (:59-98), which pushes due items sequentially, then rewrites the list under the file lock (:76-94).
- Delete: on delivery or drop, by filtering the list in the update (:81-90).
- Retention: a row lives until delivered, dropped, or 7 days old. Delivered rows are not kept anywhere today.
- Idempotency: the portal dedupes on `source_key` (`duplicate: true`, portal.mjs:153). A retry after a lost answer is therefore safe as far as the portal is concerned.
- Concurrency:
  - Process-level: `flushing` singleton (portal-outbox.mjs:54-59) and `busy` flag in the timer (:130-134).
  - File-level: `<file>.lock` created with `wx` (store :34-53). Waits up to 50 tries x 100 ms (about 5 s), then throws 503 "The portal outbox is busy" (store :49). A lock older than 60 s is taken over (:48).
  - Read-modify-write: the due list is read outside the lock (:63), so a concurrent enqueue of the same key during a push is kept, as the comment at :79 says.
  - Write: whole file rewritten each time to `<file>.<pid>.<ts>.tmp`, fsynced, then renamed over the file. Rename retried 5 times on EPERM/EBUSY/EACCES (:72-79).
- Proposed SAP concurrency: an enqueue and a flush claim per row with a lease column `LOCK_UNTIL TIMESTAMP` (replaces the file lock and the 60 s stale rule). Use SAP's own locking (enqueue object) or an update with a version check.

### 1.6 Volume and size

- Current data: `data/portal-outbox.json` is `{"version":1,"items":[]}` (33 bytes) at read time. No pending items.
- Each item carries the full notice, including any PDFs base64-encoded inside `body.attachments` (about 1.33x the raw bytes). Limits per notice: 5 MB per PDF, 10 files, 15 MB total raw (approval-mail.mjs:150-152). So one item can hold about 20 MB of base64.
- The whole file is rewritten on every enqueue and every flush (store :64), so a backlog of big items makes each write expensive.
- Outbox retention is at most 7 days. Expected backlog depends on portal outages (unknown).

### 1.7 Proposed SAP target: NEW-F-1 "portal outbox"

| Column | Type (proposed) | Notes |
|---|---|---|
| `SOURCE_KEY` | CHAR(160), primary key | portal's dedupe key |
| `ITEM_ID` | CHAR(32) (GUID, raw) | the current `id` |
| `PORTAL_ID` | CHAR(20) | digits, currently unbounded in code |
| `NOTICE_TYPE` | CHAR(20) | see section 4 enum |
| `PAYLOAD` | STRING (or LRAW) | notice JSON without attachment bytes; attachments referenced via NEW-F-3 |
| `QUEUED_AT` | TIMESTAMP (UTC) | |
| `ATTEMPTS` | INT4 | |
| `NEXT_AT` | TIMESTAMP (UTC) | index |
| `LAST_ERROR` | CHAR(300) | |
| `STATUS` | CHAR(1) | Q / X |
| `LOCK_UNTIL` | TIMESTAMP | lease for the flush |
| `SENT_BY` | CHAR(12) | see PII, section 4 |

Attachment bytes are not stored in the outbox row in the target design. They are written to DMS when the notice is queued (see NEW-F-3) and the row holds only the link.

---

## 2. Store S2: in-process outbox flush state (no persistence, no SAP target)

- `flushing` promise (portal-outbox.mjs:54, :96-97) and `busy` flag (:130, :134, :141). Process memory only. Not a store, but it defines single-flight behaviour per process.
- `busy`/`flushing` do not coordinate across processes. Only the file lock does (see 1.5).
- Proposed: none. Replace the process flag with the SAP lease (`LOCK_UNTIL`) if more than one LAS server runs.

---

## 3. Store S3: portal id cache (in memory) (no persistence, no SAP target)

Source: `integrations/portal-events.mjs:299-309`.

- `IDS` is a `Map` keyed by unpadded partner number, value `{ id, at }`. The id is `externalId` matching `PORTAL-<digits>` (`PORTAL_CUSTOMER` at :47). Empty string is cached for a non-portal customer.
- TTL 10 minutes (`IDS_TTL_MS`, :300). Cleared by `forgetPortalIds` (:309).
- Read: `readCustomerDetails(sapService("bp"), p)` (:301-305, the `read` default). One SAP read per partner per 10 min per process.
- Concern: this is a cache of SAP data outside SAP, against AGENTS.md ("Do not cache/store data in any other forms of storage"). Lead to decide: accept the extra SAP read, or put the cache in a SAP table. No target proposed beyond that.
- Note: `portalIdOf` returns `""` for a non-portal customer and caches that too, so a customer that gets a PORTAL id later stays "not portal" for up to 10 minutes.

---

## 4. Notice payload (transient, and the body stored in S1; the proposed communication log is NEW-F-2)

Built in `integrations/portal.mjs` (pushNotification :149-154, passes the body as-is), `integrations/approval-mail.mjs` (`pushPortalNotice` :490-548, field list :506-529), `integrations/portal-events.mjs` (`announce` :315-340, body spread at :327), `integrations/event-notices.mjs` (`withPdf` :29-32), and `integrations/portal-loan-pushback.mjs:87-101`.

Empty values are dropped before sending (approval-mail.mjs:528; portal-events.mjs:327). Field presence is therefore optional.

| Field | JS type | Limit in LAS code | Required | Source / where set |
|---|---|---|---|---|
| `portal_id` | string (digits) | none | yes | approval-mail.mjs:495, 508; portal-events.mjs:319, 327 |
| `source_key` | string | <=160 (`portalSourceKey`) | yes | approval-mail.mjs:422, 509; event-notices.mjs; portal-events.mjs:97, 113, 164, 196, 240 |
| `type` | string enum (see below) | none in server path | yes | every producer |
| `subject` | string | sliced to 300 (approval-mail.mjs:511). Not sliced in portal-events.mjs | no | |
| `summary` | string | sliced to 1000 in approval-mail.mjs:512 and pushbackNotice (portal-loan-pushback.mjs:89) and closureNotice (portal-events.mjs:198). Not sliced in `announce` or receipt/loan/collateral notices | no | |
| `body` | string | none in code. Email notices carry the full HTML of the approval email (approval-mail.mjs:174-177), with the logo as a data: URI | no | approval-mail.mjs:513 |
| `sent_to` | string (comma-joined emails, customer's own address only) | none | no | approval-mail.mjs:515 |
| `application_ref` | string | sliced to 40 for closure (event-notices.mjs:195; portal-events.mjs:201). Otherwise unbounded | no | |
| `sanction_no` | string (unpadded digits) | none | no | |
| `drawdown_no` | string (unpadded digits) | none | no | |
| `doc_kind` | string: "invoice" or "agreement" | none | no | approval-mail.mjs:469, 274 |
| `doc_id` | string (base64url invoice id, or agreement id) | none | no | approval-mail.mjs:438-444, 275 |
| `refund` | object (see below) | none | no | approval-mail.mjs:631-649 |
| `attachment` | string (file name) | none | no | approval-mail.mjs:522 (`n.attachment ?? mail.attachment`); event-notices.mjs:31 |
| `attachments` | array of `{file_name, content_type: "application/pdf", content_base64}` | 10 files, 5 MB each, 15 MB total raw (approval-mail.mjs:150-152, 157) | no | approval-mail.mjs:161, 525 |
| `sent_at` | ISO string | 24 chars | yes (set by LAS) | approval-mail.mjs:500, 523; portal-events.mjs:327 (`now()`) |
| `sent_by` | string (LAS username, or the literal "LAS" from collateral-monitor.mjs:126) | none | no | approval-mail.mjs:524; frontend-services.controller.mjs:101 (`user.username`) |

### 4.1 `type` enum

- Relay check (`controllers/frontend-services.controller.mjs:91`, :97): memo, invoice, email, refund, closure, sanction, drawdown, receipt, allocation, collateral.
- Producers seen but NOT in the relay list: `agreement` (approval-mail.mjs:270, used by controllers/command.controller.mjs:284). If that call runs in browser relay mode, it is refused with 400. Unverified which mode it runs in. Lead to check.
- Also produced: `memo` (controllers/command.controller.mjs:128), `collateral` (integrations/collateral-monitor.mjs:126, :135, and portal-events.mjs:239), `email` (integrations/limit-monitor.mjs:140, integrations/portal-refunds.mjs:246, approval-mail.mjs:624), `sanction` (portal-events.mjs:130-136, portal-loan-pushback.mjs:94), `drawdown` (portal-events.mjs:125-128, 239 for a repayment), `receipt`, `allocation`, `closure`, `invoice`, `refund`.
- Proposed SAP: CHAR(20) with a domain fixed value list. Add `agreement` to the list if it is ever relayed.

### 4.2 `refund` object (approval-mail.mjs:631-649)

| Field | JS type | Note |
|---|---|---|
| `ref` | string (RF-xxxxxxxx) | refund request id |
| `amount` | number, rupees | `refund.refundAmount` |
| `currency` | string, default INR | |
| `date` | string (date) | |
| `approved_at` | ISO string | defaults to now (line 636) |
| `sanction_nos` | string[] | unique, non-empty |
| `drawdown_nos` | string[] | unique, non-empty |
| `receipts` | array of objects, see below | |

Each receipt: `receiptNo` (string), `receiptDate` (string), `utrNo` (string, a bank UTR), `sanctionNo`, `disbursementNo`, `receiptAmount` (number), `keptForDues` (number), `refundAmount` (number). Child table for NEW-F-2: `COMM_REFUND_RECEIPT` (ID, SEQ, RECEIPT_NO, RECEIPT_DATE, UTR_NO, SANCTION_NO, DRAWDOWN_NO, RECEIPT_AMT, KEPT_FOR_DUES, REFUND_AMT). Use DEC(15,2) for amounts.

### 4.3 PII and content rules (as stated in the code)

- Claimed exclusions: no checker remark, no SAP user, no FI document, no Allocation No. (portal-events.mjs:31-32; event-notices.mjs:15).
- Conflict: `sent_by` carries the LAS username on every notice (approval-mail.mjs:524; frontend-services.controller.mjs:101). Whether that is a "SAP user" is not decided in the code. Lead to confirm.
- `sent_to` and the email `body` carry the customer's own email and content (approval-mail.mjs:513, 515). `body` for approval emails is the full HTML, so the communication log will hold the customer's email content: retention and access rules needed.
- `customerFacing(stage, receipt)` (portal-events.mjs:68-71) is a TODO(human) policy hook that currently returns true for every receipt stage. No policy decided.

---

## 5. Store S4: notices sent (proposed communication log) (no store today, SAP target NEW-F-2, NEW-F-3)

Today the only record of a sent notice is:
- the portal's Notification Center (remote),
- console lines (`PORTAL_NOTIFICATION_DELIVERED`, `CUSTOMER_MAIL_SENT`, `PORTAL_NOTIFICATION_FAILED`, `PORTAL_NOTIFICATION_QUEUED`),
- the approval's result object (`portal` outcome, approval-mail.mjs:749, :745).

The emails themselves are sent through mailer.mjs (SMTP or the temporary mailbox with `previewUrl`, approval-mail.mjs:735). mailer.mjs keeps no record in this scope.

### 5.1 NEW-F-2 "portal communication log" (one row per notice, after the portal answers or is given up)

| Column | Type (proposed) | Source |
|---|---|---|
| `COMM_ID` | CHAR(32) GUID, key | new |
| `SOURCE_KEY` | CHAR(160), unique | notice |
| `PORTAL_ID` | CHAR(20) | notice |
| `BP_PARTNER` | NUMC(10) | `mail.partner` (approval-mail.mjs:224 and similar) |
| `EXTERNAL_ID` | CHAR(20) (`PORTAL-<n>`) | `mail.externalId` |
| `NOTICE_TYPE` | CHAR(20) | notice `type` |
| `SUBJECT` | CHAR(300) | notice `subject` |
| `SUMMARY` | CHAR(1000) | notice `summary` |
| `BODY` | STRING | notice `body` (full HTML for approval emails) |
| `SENT_TO` | CHAR(255) (see note) | notice `sent_to` |
| `APPLICATION_REF` | CHAR(40) | notice |
| `SANCTION_NO` | CHAR(20) | notice |
| `DRAWDOWN_NO` | CHAR(20) | notice |
| `DOC_KIND` | CHAR(20) | notice |
| `DOC_ID` | CHAR(200) | notice (base64url, long for F| ids) |
| `ATTACHMENT_NAME` | CHAR(120) | notice `attachment` |
| `SENT_AT` | TIMESTAMP | notice `sent_at` |
| `SENT_BY` | CHAR(12) | notice `sent_by` (see PII) |
| `MAIL_STATUS` | CHAR(12) | sent / failed / temporary / none (approval-mail.mjs:735-746) |
| `PORTAL_STATUS` | CHAR(12) | pushed / duplicate / queued / skipped / error / dropped (outcome values: approval-mail.mjs:533-538; portal-outbox.mjs:82-94) |
| `PORTAL_NOTICE_ID` | CHAR(40) | portal's `answer.id` (portal.mjs:153) |
| `ATTEMPTS` | INT4 | portal-outbox.mjs:46 |
| `LAST_ERROR` | CHAR(300) | |
| `DELIVERED_AT` | TIMESTAMP | |

Note on `SENT_TO` length: a comma-joined list of addresses. 255 may be short for lists; proposed 255 as a start, lead to confirm.

### 5.2 NEW-F-3 "notice attachment" (child of NEW-F-2, one row per PDF)

| Column | Type (proposed) | Source |
|---|---|---|
| `COMM_ID` | CHAR(32), key with `SEQ` | NEW-F-2 |
| `SEQ` | NUMC(3) | order in `attachments` |
| `FILE_NAME` | CHAR(120) | `file_name` (approval-mail.mjs:161) |
| `CONTENT_TYPE` | CHAR(60), always application/pdf today | approval-mail.mjs:161 |
| `SIZE_BYTES` | INT4 | raw size (limit 5 MB per file, 15 MB total per notice) |
| `SHA256` | CHAR(64) | to prove the portal copy is the bytes sent (approval-mail.mjs:146-148 says this is the point) |
| `DMS_DOC_NUMBER` | CHAR(25) | SAP DMS document number, to be created |
| `DMS_DOC_TYPE` | CHAR(3) | D01 to D06 exist (sap/customer-documents.mjs:7); pick one per SAP |
| `DMS_CATEGORY` | CHAR(3) | existing categories: C65 (sanction docs, ZFS_T_018), C67 (customer documents). A new category for communications is proposed; SAP to assign (not verified). |
| `DMS_VERSION` | NUMC(3) | |

### 5.3 Attachments and DMS (current vs target)

- Today the PDF bytes are held only in the outbox JSON (base64, in `body.attachments`) while queued. Once delivered they are dropped. They are not kept, and the portal is the only copy.
- The code relies on the emailed bytes being the bytes the portal keeps (approval-mail.mjs:145-149), so the target stores the bytes in DMS at queue time and links them (NEW-F-3).
- PDFs are rebuilt from SAP for other flows (for example `portalFiles` drops all files when over a limit, see 8.4). A DMS copy avoids rebuild differences.
- Sizes measured: a single-section notice PDF made with `noticePdf` (src/pages/notices/noticePdf.js:21) is 3,591 bytes (table plus two rows). Memo, invoice and refund-details PDFs were not measured (unverified). The logo is 20,946 bytes (src/assets/fs-logo.png). The portal logo data URI is embedded in the notice body via portal-logo.mjs (file 4,257 bytes).

### 5.4 Notices that never reach a store (no log today)

- Customer request emails (integrations/notifications.mjs): sent to the shared-services email API or through SMTP. Parameters carry customer name, email, free-text rejection reason, review URL and the request id (notifications.mjs:8, 74-80, 87-99, 105-112, 181-211). Logged only by name and reason (line 8). No store. Propose NEW-F-2 with `NOTICE_TYPE = "request_email"` if a log is wanted.
- portal-tell (integrations/portal-tell.mjs): a fire-and-forget wrapper. No store. Its notices go through `announce` and the outbox.

---

## 6. Store S5: draft notice bodies in memory (not persisted)

Notices built in `event-notices.mjs`, `portal-events.mjs` and `approval-mail.mjs` are plain objects, passed straight to `notifyPortal` (portal-sync.mjs:15) and then the outbox or the relay. Nothing else is stored. Listed for completeness; the target is NEW-F-1 `PAYLOAD` for the queued case, and NEW-F-2 for the sent case.

---

## 7. Lifecycle and event triggers (where a notice is created)

| Trigger | Notice | Where |
|---|---|---|
| Sanction approved (memo) | sanction email + notice | approval-mail.mjs:194-229 via customerMail (command.controller.mjs:281, 323) |
| Agreement offered | agreement email + notice | approval-mail.mjs:237-277 (command.controller.mjs:284) |
| Drawdown approved (memo) | drawdown | approval-mail.mjs:280-318 |
| Invoices posted | invoice (one per invoice) | approval-mail.mjs:452-475 (command.controller.mjs:161, 417) |
| Refund requested / forwarded / paid | refund | event-notices.mjs:74-145; approval-mail.mjs:612-653 |
| Refund email | refund or email | approval-mail.mjs:552-605 |
| Pledge successful | sanction | event-notices.mjs:41-69 (sanction-pipeline.mjs) |
| Prepayment approved | collateral/drawdown + PDF | portal-events.mjs:382-405, event-notices.mjs:148-171 |
| Closure initiated / approved / unpledged / closed | closure | event-notices.mjs:174-233; portal-events.mjs:406-425; approval-mail.mjs:671-721 |
| Loan paid | drawdown | event-notices.mjs:237-263, called via tellCustomer at command.controller.mjs:402 |
| Receipt recorded/approved/rejected/returned/resubmitted | receipt | portal-events.mjs:50-105, 362-370 |
| Allocation applied | allocation | portal-events.mjs:108-121, 426-430 |
| Drawdown / sanction request steps | drawdown / sanction | portal-events.mjs:124-173 |
| Collateral sale / addition / repayment steps | collateral / drawdown | portal-events.mjs:212-259, 377-381 |
| Details missing (demat, bank) | sanction / drawdown, one per day | portal-events.mjs:277-297 |
| Pushback to customer | sanction (round-numbered key) | portal-loan-pushback.mjs:87-101, 130-133 (direct, see 8.8) |

Commands fire `announceCommand` in the background (command.controller.mjs:227) and never fail the command.

---

## 8. Edge cases, risks and unverified items

### 8.1 Non-idempotent source keys (important)

- Receipt keys include `moment()` (portal-events.mjs:97): `receipt:<cc>-<srNo>:<stage>:<Date.now base36>`.
- Loan keys include `moment()` (:164). Collateral without a reference includes `moment()` (:240).
- Consequence: a replayed command (for example a browser retry after the SAP commit but before the answer) produces a new key, so the portal does not dedupe and the customer gets a second notice. The header comment says "the same event told twice is the portal's duplicate" (portal-events.mjs:24-29) and that is not true for these notices.
- The retry safety only holds for the outbox retry of one built body (portal-events.mjs:88 comment).

### 8.2 Lost notice when the outbox write fails (important)

- `deliverNotice` catches a retryable error and calls `enqueue` (portal-outbox.mjs:113-114). `enqueue` calls `updateOutbox`, which throws DomainError 503 when the lock is busy for about 5 s (store :49) or 500 when the rename fails 5 times (store :74-77). The error is not caught in `deliverNotice`, so the notice is neither delivered nor queued.
- The approval caller reports `{ error }` (approval-mail.mjs:536-538). The notice is lost and nothing logs that it was dropped.

### 8.3 Corrupt outbox file blocks everything (important)

- `readOutbox` throws when the JSON cannot be parsed (store :24-31) and the file is "left as it is".
- Effect: `enqueue` fails, so 8.2 applies to every notice until someone repairs the file. The timer logs `PORTAL_OUTBOX_FLUSH_FAILED` every minute (portal-outbox.mjs:139-140).

### 8.4 File dropping when one PDF is too big

- `portalFiles` returns `[]` for all attachments when any single file is over 5 MB, the count is over 10, or the total is over 15 MB (approval-mail.mjs:157-159). The notice is still pushed, without its PDFs. The portal then has no copy of the memo. The code says the portal "still opens memos and invoices by doc_kind / doc_id", so only invoices and agreements are recoverable this way; memos, refund details and closure letters are not.

### 8.5 Outbox size and write cost

- Each write rewrites the whole file with 2-space indent and fsync (store :64). Large base64 bodies make each write costly. Target: DMS for bytes, row for the link.

### 8.6 Approval wait versus queued notices

- `pushPortalNotice` races `notifyPortal` against a 6 s timeout (approval-mail.mjs:478, 531-532). A slow portal reports `{ error: "no answer ... within 6s" }` to the caller, but `deliverNotice` may still queue it later (portal-outbox.mjs:114). The UI then shows an error for a notice that is later delivered. No reconciliation.

### 8.7 Flush bursts

- On the first success after an outage, `deliverNotice` calls `flushOutbox({ force: true })` (portal-outbox.mjs:119-120), which pushes every item including those not yet due, sequentially, with no cap. Each push has a 5 s timeout (portal.mjs:149).

### 8.8 Pushback bypasses the outbox

- `portal-loan-pushback.mjs:53` sets `push: (body) => pushNotification(body, { timeout: 15000 })`. Failure is returned to the user as 502 (portal-loan-pushback.mjs:133-136), nothing is queued, and the user repeats the press. This is a deliberate choice in the code. Note that it is the only notice path that does not reach the outbox.

### 8.9 Stale comment about the loan-paid notice

- `event-notices.mjs:11` and :235-236 say "builder only ... nothing calls this until the business names the signal". `controllers/command.controller.mjs:400-402` calls `loanPaidNotice` through `tellCustomer`. Lead to decide whether the comment or the call is wrong.

### 8.10 Relay type check excludes "agreement"

- See 4.1. Unverified whether `agreementNotice` runs in relay mode.

### 8.11 Duplicated doc comment and duplicated key

- `integrations/portal.mjs:15-22` and `:25-33` repeat the same comment block.
- `approval-mail.mjs:521` and `:527` both set the `refund` key in the object literal. Same value in both cases (the object is built only from `n.refund`), so no bug today; remove one.

### 8.12 Summary and subject limits not applied everywhere

- Only approval-mail.mjs slices summary to 1000 and subject to 300. `announce` (portal-events.mjs:327) and the receipt, loan and collateral builders do not. Their texts are short today; the portal's own limits are not verified here (portal repo not in this workspace).

### 8.13 Unbounded closure `reason` in body

- `closureNotice` puts the closure's `payload.reference` into `body` with no cap (portal-events.mjs:192, 199). The remark length limit is not verified.

### 8.14 PII in the payload

- `sent_to`, `body`, `sent_by`, the receipt UTR (`receiptFacts`, portal-events.mjs:79) and the refund receipt record. See 4.3.

### 8.15 Unverified

- The portal's validation of `source_key` (160), subject, summary, attachments limits, and `type` values. Only the LAS-side limits are visible here.
- Whether `agreementNotice` and the other server-side notices run in relay mode.
- Sizes of memo, invoice and refund-details PDFs (only a 3.6 KB notice was measured).
- The mailer's own storage of the `previewUrl` (mailer.mjs not in scope).
- A second durable notice store exists in `integrations/portal-agreement-notice.mjs` (JSON store `workspace/portal-agreement-store.mjs`, its own retry and lease) for the agreement event. It is outside this scope but is the same kind of outbox and needs the same SAP move.
- Refund request ids (RF-xxxx) come from `refund-requests.controller.mjs`, which is out of scope; its JSON store `data/refund-requests.json` also needs the SAP move.

---

## 9. Proposed SAP targets (summary)

| New table | Purpose | Key | Children |
|---|---|---|---|
| NEW-F-1 | portal outbox (replaces data/portal-outbox.json) | SOURCE_KEY | none (attachments via NEW-F-3) |
| NEW-F-2 | portal communication log (one row per notice) | COMM_ID; unique SOURCE_KEY | refund receipts (NEW-F-2 child, see 4.2) |
| NEW-F-3 | notice attachment (DMS link per PDF) | COMM_ID + SEQ | none |

No existing ZFS_LAS_WEB_T0xx table is a fit for these notices. Existing references: ZFS_LAS_WEB_T017 holds DMS document links for customer requests (docs/abap and sap/customer-documents.mjs), ZFS_LAS_WEB_T009 holds customer requests, ZFS_LAS_WEB_T010 holds the invoice register (docs/abap/ZFS_LAS_WEB_T010-invoice-register.md). None is changed here. A notice's `doc_id` for an invoice refers to the invoice register rows; a linked row in T010 may be enough for the invoice case, unverified.
