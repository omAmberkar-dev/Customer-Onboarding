# SAP changes — customer data with no portal database

Target: system DS4, client 100 (dev). Service `ZFS_SD_LASWEB` (OData V4), entity set `LasWebTP`, table `ZFS_LAS_WEB_T009`,
keyed by `RequestID` (10 digits). Documents: `ZFS_LAS_WEB_T017` (`LasCustomerDocument`) + SAP DMS, category C67, types D01–D06.

Verified on 2026-11-25 with one read-only call: HTTP 200; `status` is a text field (the sample row holds `'02'`).
Everything below marked **(confirm)** was inferred from the portal's MySQL schema and must be checked against the real table.

The portal's MySQL schema is in `backend/migrations/*.sql` and the `vendor` dump in `backend/tests/test_application_lifecycle.py`.

---

## 1. Status domain (fixed values) — extend the domain you already have

| Value | Short description | Portal stage | Replaces (MySQL `vendor.status`) |
|---|---|---|---|
| 00 | Draft | `draft` | `registered` |
| 01 | Maker Review | `maker_review` | `Pending` / `pending` |
| 02 | Approved | `approved` | `approved` |
| 03 | Rejected | `rejected` | `rejected` |
| 04 | Returned | `returned` | `returned` |
| 05 | Checker Review | `checker_review` | `01` (the old checker queue) |
| 06 | Resubmitted | `returned` → resubmitted | (new) |
| 07 | Agreement | `agreement` | `agreement_sent` |
| 08 | Agreement Signed | `agreement_signed` | `agreement_signed` |
| 09 | Active | `active` | `active` |
| 10 | Change Request Maker | `change_requested` | `change_req_maker` |
| 11 | Change Request Checker | `change_requested` | `change_req_checker` |
| 12 | *(not decided)* | — | Give it a real name (e.g. Closed) or leave it out. Nothing produces it today. |

Fix the spelling "Reqeuest" in 10.

**Two traps**
1. The portal used `01` for the *checker* queue of a change request. Under the new list `01` is the *maker* queue. Any existing
   row with `01` and an open change request must be reviewed before cut-over.
2. The loan application flow treats `01` as "Returned to Customer" and `02` as "Approved". If loan applications share this
   domain, `01` changes meaning for them. Use a separate domain for loan applications, or map explicitly.

## 2. Fields to add to `ZFS_LAS_WEB_T009` / `LasWebTP`

Existing fields cover most of the customer profile (name, type, PAN, GSTIN, Aadhaar, MSME, address, bank, demat, email, mobile,
`Remark`, `BusinessPartner`, created/changed stamps, `status`). These are **missing** for a portal with no database:

| New field | Type | Replaces |
|---|---|---|
| `PortalPwdHash` | CHAR 64 | `vendor.password` (a hash, never the password) |
| `Source` | CHAR 20 | `vendor.source` (self_service / maker) |
| `SubmissionRound` | INT | `vendor.submission_round` |
| `SubmittedAt`, `ReturnedAt`, `RegisteredAt` | TIMESTAMP | same-named columns |
| `Title`, `ContactName` | CHAR 10 / CHAR 200 | `vendor.title`, `vendor.name` |
| `District` | CHAR 100 | `vendor.district` |
| `DateOfBirth` | DATS | `vendor.date_of_birth` |
| `EmailVerifiedAt`, `PhoneVerifiedAt` | TIMESTAMP | `phone_verification.verified_at` and email OTP state |
| `KeyIndividualsJson` | STRING (LOB) | key individuals (several people per organisation) |
| `DraftJson` | STRING (LOB) | the unsent form, autosaved (also holds the 3-step state) |
| `SubmissionJson` | STRING (LOB) | `vendor_submission.details_json`/`documents_json`, the latest submitted snapshot |
| `ReturnItemsJson` | STRING (LOB) | open return: field key, label, reason code, remark, fixed-at (`vendor_rejection_item`) |
| `ReturnHistoryJson` | STRING (LOB) | past rounds (`vendor_rejection`): round, role, actor, remark, returned/resubmitted times |
| `ChangeRequestJson` | STRING (LOB) | the open customer change request: fields, old and new values, queue, times (`vendor_update_request`) |
| `ChangeHistoryJson` | STRING (LOB) | past change requests |
| `NotifReadJson` | STRING (LOB) | `customer_notification_read` (ids already read, cap at the last 500) |

Notes:
- **No new table** is needed for any of this, but SAP needs LOB (string) fields, and the CDS projection and behaviour definition
  must expose them. Confirm your OData V4 service allows long strings.
- `CompRegno` is probably the registration number / CIN: **(confirm)** which one, so `cin` maps correctly.
- Per-round history in JSON columns is fine at portal volumes but cannot be queried. If compliance needs per-round queries, a
  child entity is the only clean option. This is a decision for you.

## 3. Behaviour of the service

- **Create** a row at sign-up with `status = 00`. `RequestID` comes from a number range; confirm the range allows concurrent
  creation by the technical user.
- **Email is unique** across rows (case-insensitive). Enforce it in the behaviour definition and make `Email` filterable
  (`$filter=Email eq '…'`) — sign-in and duplicate check need it.
- **Optimistic locking:** ETag on `LasWebTP` (`@odata.etag` already comes back). The portal sends `If-Match` on every update.
- **Allowed transitions** (reject anything else with a 4xx and a clear message):

  `00→01` submit · `01→05` maker approves · `01→04` return · `05→02` checker approves · `05→04` return · `05→03` reject ·
  `04→06` customer resubmits · `06→01` / `06→05` back into the queue it came from · `02→07` agreement issued ·
  `07→08` signed · `08→09` final approval · `09→10` change requested · `10→11` maker forwards · `10/11→09` applied or
  rejected · `00/01…→03` reject.
- **Authorisation:** the technical user (`FS_DEV`) needs create/read/update on `LasWebTP` and `LasCustomerDocument`, plus DMS
  create/read for category C67.
- **Server-side validation** the portal currently does in Python (PAN/GSTIN shape, mandatory documents by customer type) stays
  in the portal; SAP only guards status transitions and uniqueness.

## 4. Documents (`T017` + DMS)

Today uploads sit in `onboarding_document` (MEDIUMBLOB) until approval, then go to DMS (`document_transfer`). With no portal
database they must go to DMS **at upload time**, tagged as draft.

Add to `LasCustomerDocument` **(confirm which already exist)**: `DocType` (pan/aadhaar/gstin/bank/cin/other), `LasDocType`
(D01–D06), `OriginalName`, `MimeType`, `SizeBytes`, `Sha256`, `UploadedAt`, `State` (draft / submitted / approved),
`ChangeKind` (add/replace), `ReplacesDocNumber`, `ChangeStatus`, `ChangeNote`, `RejectionReason`.

This also replaces `document_change_request` (add/replace requests after onboarding).

## 5. Data with no home in SAP — decide

| Data | Recommendation |
|---|---|
| `audit_log` | SAP change documents plus `ChangedBy/ChangedDate`. For before/after values, log structured JSON to the host's log store (Azure Application Insights). Not a database, but not queryable like one. |
| `rejection_reason` (static catalogue) | Becomes a JSON file in the portal repo (config, not data). |
| `email_groups`, `notification_events` (who gets staff emails) | Env variable or the shared email service. |
| `phone_verification`, sessions | Stateless signed tokens (see PORTAL-CHANGES.md). |
| `customer_notification*` | Produced by LAS, so see LAS-CHANGES.md §4. |
| `invoices`, `invoice_*`, `vendor_agreement`, `agreement_event` | Legacy supplier-portal tables. Agreements already live in LAS Central. **(confirm)** whether anything still reads the invoice tables. |

## 6. Dev acceptance checklist (DS4/100)

1. All 00–11 values readable in the domain; a row accepts each value.
2. Create → patch (with ETag) → submit → each transition above, and a forbidden transition is refused.
3. Two clients patching the same row: the second gets 412.
4. Duplicate email refused.
5. Each new field round-trips a 100 KB JSON string.
6. A document uploaded in draft is readable, and stays attached after submit.
7. A request with a wrong login is **not** repeated: SAP locks `FS_DEV` after repeated failures.
