# LAS changes — LAS becomes the only door to SAP for all customer data

Rule kept: only LAS talks to SAP. The portal calls LAS (`X-Portal-Key`), LAS reads and writes SAP. The portal never holds
SAP credentials. These are instructions for the LAS developer — the portal team does not edit LAS.

LAS already has most of the pieces: `config/sap-services.json` defines `lasWeb` (`LasWebTP`, `ZFS_LAS_WEB_T009`, described as
`CUSTOMER_STORE=sap`) and `lasCustomerDoc` (`T017`). Reuse the existing SAP customer store; do not write a second one.

---

## 1. New portal-facing API (`/api/customer-portal/…`, header `X-Portal-Key`)

All responses use the existing envelope. Every write takes `If-Match: <etag>` and returns the new `@odata.etag`; a stale
etag returns 409 `STALE_VERSION` (map SAP's 412).

| Method and path | Does | SAP |
|---|---|---|
| `POST /customers` | Sign-up: create the row, `status 00`, unique email, returns `requestId` | create `LasWebTP` |
| `GET /customers/by-email?email=` | Sign-in lookup (returns hash, status, id) | `$filter=Email eq` |
| `GET /customers/{id}` | Whole record incl. JSON fields, etag | read |
| `PATCH /customers/{id}` | Save draft or any allowed field set; body lists only changed fields | update |
| `POST /customers/{id}/submit` | `00→01`; sets round, `SubmissionJson`, `SubmittedAt` | update |
| `POST /customers/{id}/resubmit` | `04→06`, marks return items fixed | update |
| `POST /customers/{id}/change-requests` | `09→10`, writes `ChangeRequestJson` | update |
| `GET /customers/{id}/documents`, `POST …/documents`, `DELETE …/documents/{docId}`, `GET …/documents/{docId}/content` | Upload at draft time straight into DMS (C67), list, delete while draft/returned | `T017` + DMS |
| `POST /customers/{id}/documents/{docId}/change` | add / replace after onboarding | `T017` |
| `GET /customers/{id}/notifications` and `POST …/notifications/read` | see §4 | `NotifReadJson` |

Keep the existing endpoints (`/loan-applications`, drawdowns, finance, agreements, etc.) unchanged.

## 2. Maker and checker (LAS screens)

Today the portal exposes `/las/*` and LAS calls it to read, return, approve and reject onboarding requests. With no portal
database:
- LAS's maker and checker screens read and write `LasWebTP` directly and set `status` per the transition table in
  `SAP-CHANGES.md` §3.
- A return writes `ReturnItemsJson` / `ReturnHistoryJson`, `ReturnedAt`, `status 04`.
- Approve/reject set `02` / `03`, and LAS creates the business partner as it does now.
- The portal's `/las/*` routes become unused. Stop calling them once the portal flag is on.

## 3. Status handling

- One module in LAS owns the code↔name map (00–11) and the allowed-transition table. Both the portal API and LAS screens use it.
- Reject illegal transitions with 409 and a message.
- Loan applications keep their own statuses (do not reuse this domain unless SAP confirms it is separate).

## 4. Notifications and the read flag

LAS already produces the customer's communications and pushes them to the portal (`/las/notifications`). The portal can no
longer store them. LAS must instead:
1. Serve `GET /customers/{id}/notifications?since=` from wherever LAS already keeps the communication log.
2. **Decision needed:** if LAS keeps that log in its own database, that is a database in the "entire application". If it must
   be in SAP, a SAP table or the existing document store is required; I cannot see one for it.
3. Attachments (PDFs of sanction, drawdown, refund) are served from LAS on demand, not copied.
4. Read-state: `POST …/notifications/read` appends ids to `NotifReadJson`.

Same for refunds: `customer_refund` becomes a read from LAS's refund requests (`RF-…`).

## 5. Agreements

The portal stores no agreement data already. Change only the status writes: LAS sets `07` when it issues, `08` on signature
(from the signing callback), `09` on the checker's final approval. Stop sending `las.agreement.sent.v1` for the portal to write
status — the portal reads status from SAP.

## 6. Operational

- **Relay mode.** Portal calls arrive with no browser tab, so they use the job relay (`SAP_JOB_RELAY_URL`). That means one
  always-on VPN machine running `sap-relay.exe`. Every customer click now depends on it. Plan for it, or switch the LAS host to
  direct mode (`SAP_TRANSPORT=server`) once it can reach DS4.
- **Lock-out guard.** After one 401, LAS stops all SAP calls until restart. Keep that; never retry a 401.
- **Load.** The portal polls every 10 seconds per open tab. Add a short in-process cache (5–10 s) for `GET /customers/{id}` and
  coalesce identical concurrent reads, or SAP will be hit constantly.
- **Size.** `DraftJson`/`SubmissionJson` can be large; set a 1 MB limit with a clear error.
- **Idempotency.** Accept an `Idempotency-Key` header on `POST /customers` and `…/submit`, so a retried click does not create a
  second row or a second round.
- **Tests.** Cover each endpoint with a fake SAP (as `sap-relay.test.mjs` does), including 412→409 and 401 stopping calls.

## 6b. Notices written to SAP (replaces the push to `/las/notifications`), 2026-12-07

Decision: option A. LAS writes every customer notice to SAP at the point it is sent, in the same place it calls
`pushPortalNotice` (`server/integrations/approval-mail.mjs`). The portal's push route is gone, so until this lands the
notices the push sends (sanction memos, drawdown memos, invoices, receipts and the rest) reach neither SAP nor the
portal; the LAS outbox drops them after 7 days (404 is retried, then dropped).

Scope: every notice `pushPortalNotice` handles for a portal customer. The notice types are `memo`, `invoice`, `email`,
`refund`, `closure`, `sanction`, `drawdown`, `receipt`, `allocation`, `collateral`.

1. **Write T033 (`LasCommunication`, service `ZFS_SD_LASCOMM`), one row per notice.** Field names as in
   `backend/portal/services/sap_loans.py` (`P_COMM`); confirm them against the service's `$metadata` and report any mismatch:
   - `CustomerId` = the portal id's digits (the T009 RequestID, `PORTAL-<n>` minus the prefix)
   - `SourceKey` = the notice's `source_key` (≤160 chars)
   - `CommType` = the notice `type`; `Subject` (≤300), `Summary` (≤1000), `Body` (≤200,000 chars; cut and log if longer)
   - `BodyFormat` = `document` for a whole HTML page, `html` for sanitised HTML, `text` otherwise
   - `SentTo` = the customer's own address only (empty when `toFromSap` is false, as today)
   - `ApplicationRef`, `SanctionNo`, `DrawdownNo`, `DocKind`, `DocId`, `AttachmentNames` (the notice `attachment`), `SentAt` (UTC), `SentByUser`
   - `MailStatus` = `sent`, `failed`, `temporary` or `none`, set after the mail attempt (see 3)
2. **Idempotent on (`CustomerId`, `SourceKey`).** A second insert with the same key returns the existing row and never
   overwrites it. This is what makes a retried approval safe.
3. **Order (decision for the LAS owner).** Proposed: insert T033 with `MailStatus = none`, send the mail, then update
   `MailStatus`. If the mail fails, the row stays and says so. If the SAP write fails, do not send the mail, and show the
   approver the error, so the customer never gets a memo the portal cannot show.
4. **PDFs go to SAP DMS, then T034 (`LasCommAttachment`).** For each PDF `pushPortalNotice` would have sent, upload to DMS
   (the document type and category for communications are not yet decided; the schema plan proposes a new category C68),
   then write one T034 row per file: `CommId`, `Seq` (1..n), `FileName`, `ContentType` (`application/pdf`), `SizeBytes`,
   `Sha256`, `DocNumber`, `DocVersion`. Write T033 and T034 in one LUW after the uploads. If the LUW fails, flag the
   uploaded DMS documents for deletion. Limits as the current code: 10 files, 5 MB each, 15 MB total, `%PDF-` header.
5. **Source keys.** Keep `sanction-approved:<cc>-<srNo>` and `drawdown-approved:<cc>-<srNo>` for the memos. Remove
   `Date.now()` from the receipt, loan and collateral keys (`server/integrations/portal-events.mjs`): a replayed command
   must produce the same key, not a second notice.
6. **Reads that stay as they are.** The portal reads T033, T034 and the DMS bytes; LAS does not serve notices over HTTP.
7. **Backfill.** The memos and other notices dropped from the LAS outbox since the cutover need a one-time write to T033 and
   T034. The list comes from the LAS outbox log (`PORTAL_NOTIFICATION_DROPPED`) and the mail log.

Acceptance:
- One approved sanction memo produces exactly one T033 row and one T034 row, and the portal's Notification Center shows it
  with its PDF.
- Running the same approval again produces no second row.
- A forced SAP write failure sends no mail and shows the approver an error.

Open for the LAS owner: the DMS document type and category; the write order in point 3; and the `$metadata` check in point 1.

## 7. Prompt to hand to the LAS developer

**Current prompt: notices written to SAP (section 6b), 2026-12-07**

> The full, standalone LAS prompt is in the chat reply of 2026-12-07 and is repeated here in brief.
> Change LAS (repo: NEW LAS-APPLICATION/Loans-Against-Securities) so each customer notice it emails is written to SAP instead of
> pushed to the portal. Replace the `/las/notifications` push in `server/integrations/approval-mail.mjs` (`pushPortalNotice`).
> Write one T033 `LasCommunication` row per notice (service ZFS_SD_LASCOMM), with the field names listed in the full prompt;
> write each PDF to SAP DMS and one T034 `LasCommAttachment` row per file. Idempotent on (CustomerId, SourceKey). Insert T033
> with MailStatus none, send the mail, then set MailStatus sent or failed; if the SAP insert fails, send no mail. Replace the
> Date.now() keys with the keys in the full prompt. Field names are unverified; report any SAP rejects. SAP only: no database,
> no file store, no portal change. Do not commit.

**Earlier prompt: portal-facing customer API (still in force for that work)**

> Implement the portal-facing customer API in `docs/no-db/LAS-CHANGES.md` on top of the existing `lasWeb` (T009) and
> `lasCustomerDoc` (T017) SAP services. Add the new T009 fields listed in `SAP-CHANGES.md` §2. One status module with the 00–11
> map and transition table. Writes need `If-Match`. Idempotency keys on create and submit. Documents go to DMS at upload time.
> Do not add a database. Do not retry a 401. Add tests with a fake SAP.
