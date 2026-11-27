# SAP schema plan — every table both applications need (no local storage)

Version 1, 2026-11-25. Target: DS4 / client 100 (dev), then QA/prod via transport.
Audience: the agent that will create the SAP objects. Supersedes the table lists in `SAP-CHANGES.md` and
`REVISION-1.md` §2 where they differ.

Sources. Portal: six read-only code surveys of this repo (customer/auth, documents, returns/change requests,
notifications/refunds/loans, invoices, agreements/audit). LAS (`Loans-Against-Securities` repo): ten surveys, copied verbatim to `appendix-las/*.md` — use them for file:line evidence.
**Both sets were produced by fast models and are unreviewed; every length marked (confirm) must be checked against
DDIC before activation.** Live SAP was not read (ADT login returned 401; not retried, to avoid locking the user).

**Decisions received from Om Amberkar (Slack, 2026-11-25):** (1) retire invoices; (2) "save it [caching] on SAP" — follow-up pending on what exactly; (3) widen the T009 fields in SAP; (4) "a customer master table that stores both applications' data" — follow-up pending on meaning; (5) no masking anywhere, keep values unmasked.

Rule (AGENTS.md): all data, caches and files live in SAP tables or SAP DMS (tracked by SAP tables). Nothing in files,
SQLite, MySQL, Azure Blob, process memory or browser storage.

---

## Contents

0. Conventions every object must follow
1. Decisions this plan takes (and why)
2. Object index (all tables, new and changed)
3. Changes to existing tables (T001, T004, T009, T017, T021, T022, T023)
4. Shared tables (both apps)
5. Customer onboarding tables (portal-originated)
6. LAS workflow tables (agreements, closure, loan origin, refunds)
7. Monitoring tables (collateral and limit)
8. User preference tables
9. Invoices (only if the business keeps the feature)
10. Lock objects, number ranges, domains
11. DMS categories and document types
12. Services (CDS / behaviour / OData V4)
13. Cross-cutting edge cases the implementation must handle
14. Data migration notes (old store → new table)
15. Open questions (blocking marked ●)
16. Acceptance checklist

---

## 0. Conventions

| Topic | Rule |
|---|---|
| Names | `ZFS_LAS_WEB_Tnnn`. New tables are numbered **T024–T025 and T030–T087 (provisional; T080–T085 not used)**; T024/T025 were reserved by the LAS team for returns (grep-confirmed unused in LAS). T006, T011, T016 are unreferenced in both repos but are **not** reused. T020–T022 are taken (sale lines, closure). The SAP team confirms the block is free before creating anything. |
| Programming model | RAP managed BO per table (or per header + children as a composition), CDS view entity `ZI_FS_LAS_*`, projection `ZC_FS_LAS_*`, OData V4 service binding. No draft tables (the apps hold no drafts; drafts are rows with a state). |
| Client | Every table: `CLIENT` (MANDT) as first key field. |
| Timestamps | `TIMESTAMPL` (UTC, 7 decimals) for every "...At" field. Business dates `DATS`. Never local time. |
| Admin fields | `CREATED_BY` (SYUNAME, CHAR 12), `CREATED_AT`, `CHANGED_BY`, `CHANGED_AT`, `LOCAL_LAST_CHANGED_AT` (ETag, `@Semantics.systemDateTime.localInstanceLastChangedAt`). The technical user writes these; the real actor goes in explicit `..._BY_USER` fields (CHAR 100, a LAS username or `portal:<customer id>`), because every call uses the technical user `FS_DEV`. |
| Optimistic lock | Every updatable entity exposes the ETag; callers send `If-Match`. SAP 412 → caller maps to 409 `STALE_VERSION`. |
| Booleans | `ABAP_BOOLEAN` (`X` / space). |
| Amounts | `DEC 23,2` + currency `WAERS` (CUKY reference). Rupees, never paise (LAS refund lines mix units today; normalise on migration). |
| Long text / JSON | `STRING` (SSTRING ≤ 1333 where a bounded string is enough). JSON stored as UTF-8 text, validated by the caller. Max 1 MB enforced by the caller. |
| Emails | CHAR 241 (matches T009 `Email`), stored **lower-case and trimmed** at write time so `$filter=Email eq` works and uniqueness is exact. |
| Phone | CHAR 16, E.164 (`+` and up to 15 digits), normalised before write. |
| Hashes | CHAR 64 lower-case hex. |
| IDs from the apps | CHAR, never INT (OData returns strings; portal ids become strings). |
| Personal data | Columns marked **PII** need an authorisation object restricting read (S_TABU_NAM / a custom auth on the service). Per owner decision (Om, 2026-11-25; confirmed by the user, reason: SAP is the only source of truth) **no masking anywhere**: Aadhaar, PAN, bank account and demat ids are stored in full, unmasked, in T009, T023, T025, T045 and T086. Read access is restricted to the technical user in the service layer (recommended; ask raised with Om). |
| Deletion | Physical delete only where stated. Otherwise status/flag. DMS has no physical delete: use the deletion flag. |
| Purge | Rows with an `EXPIRES_AT` are purged by one background job (`ZFS_LAS_PURGE`, hourly). |

---

## 1. Decisions this plan takes

1. **Customer identity stays T009.** A portal customer is a T009 row from sign-up. `RequestID` (CHAR 10) becomes the
   customer id for both apps; the portal's integer `vendor_id` is kept only in `LegacyVendorId` for migration.
2. **Two status fields on T009, not one.** `status` keeps the confirmed LAS meaning (01 Pending, 02 Approved,
   03 Rejected, 04 Reversed — `config/sap-customer-fields.json`, confirmed). A new `PortalStatus` (00–11) carries the
   onboarding lifecycle. This removes both "01 means two things" traps in `SAP-CHANGES.md` §1.
3. **One generic event history** (T030) replaces `audit_log` and every per-entity `history[]` the LAS surveys
   proposed separately (NEW-B-2, NEW-C-1, NEW-D-5, NEW-E-3, NEW-E-6, NEW-G-8). Structured children are kept only where
   a screen queries them (returns, pushback items).
4. **One ephemeral-key table** (T032) holds every short-lived "seen this before / count this" record: captcha nonces,
   login throttles, OTP proofs (single use), inbound event ledgers, idempotency keys, session revocations, support
   dedupe, agreement OTP rate limits. Insert-on-unique-key is the atomic primitive.
5. **One verification table** (T031) for email and phone OTPs of both apps (portal `phone_verification`, portal
   `email_otp._records`, LAS email/phone OTP memory).
6. **The portal outbox and the agreement-notice outbox disappear.** LAS writes notifications straight into T033 and
   sets `PortalStatus` directly; the portal reads. Nothing has to be delivered, so nothing has to be queued
   (drops LAS NEW-F-1 and NEW-A-4, the signed `las.agreement.sent.v1` push to the portal's
   `/integrations/las/events`, its HMAC secret `LAS_CALLBACK_SECRET`, and the portal's `/las/notifications` route).
7. **`customer_refund` is not a table.** It is the approved subset of the LAS refund request (T054) and its lines
   (T055). The portal reads refunds where `Status = Approved`.
8. **Change requests are one table** (T044 + T045) for: portal profile changes (`vendor_update_request`), portal
   application-level corrections (`vendor.correction_fields`), and LAS demat/bank detail requests
   (`customer-details-requests.json`). Same maker/checker flow, same target (T009 fields).
9. **Documents: T017 is the single register.** Portal draft uploads, portal "held" files waiting for approval (LAS
   `data/portal-documents/`), and approved documents are all T017 rows with a `State`; bytes go to DMS at upload time.
   `document_transfer` disappears (there is no transfer any more).
10. **Caches.** No stored cache anywhere (workspace 20 s, lookup lists, PAN check, readiness, Central agreements,
    missing-route memo). In-process **single-flight** (coalescing identical concurrent reads, holding no data after the
    read returns) is allowed. ● Confirm this reading with the owner (Q1).
11. **Agreements stay authoritative in LAS Central / T015.** The portal stores no agreement data. LAS's own signing
    evidence moves to T047.
12. **Config is data.** the per-entity return field list (T040), e-mail groups (T036–T038) and monitor config (T039) are SAP tables,
    not JSON files in a repo.

---

## 2. Object index

| Table | Name | Replaces | Writers | Readers |
|---|---|---|---|---|
| T001 (chg) | Sanction | + sent-to-checker, portal link | LAS | LAS |
| T004 (chg) | Drawdown | + portal stage/round | LAS | LAS, portal via LAS |
| T009 (chg) | Customer | portal `vendor`; T009 gaps | portal via LAS, LAS | both |
| T017 (chg) | Customer document | `onboarding_document`, `document_transfer`, LAS `portal-documents/` | LAS (portal via LAS) | both |
| T021 (chg) | Closure | + request link | LAS | LAS |
| T022 (chg) | Closure line | + ETag | LAS | LAS |
| T023 (reuse) | Key individuals | portal key individuals in `audit_log` | LAS (portal via LAS) | both |
| T030 | Event history | `audit_log`, all `history[]` | both | both |
| T031 | Verification (OTP) | `phone_verification`, email OTP memory (both apps) | both | both |
| T032 | Ephemeral key | captcha nonces, throttles, OTP proofs, event ledgers, idempotency, revocations | both | both |
| T033 | Communication | `customer_notification`, LAS outbox, LAS communication log | LAS | portal, LAS |
| T034 | Communication attachment | `customer_notification_attachment` (bytes → DMS) | LAS | portal |
| T035 | Communication read | `customer_notification_read` | portal | portal |
| T036 | E-mail group | `email_groups` | admin (LAS) | both |
| T037 | E-mail group member | `email_group_members` | admin | both |
| T038 | Notification event recipient | `notification_events`, `notification_event_recipients` | admin | both |
| T039 | Configuration | `collateral-monitoring` config file, other key/value | admin | LAS |
| T040 | Return field list `LasReturnField` (per entity; no reasons) | (new; `rejection_reason` is not migrated) | admin | both |
| T041 | Submission snapshot | `vendor_submission` | portal | both |
| T024 | Return round (generic, every review) | `vendor_rejection`, all LAS returns | LAS | both |
| T025 | Return item | `vendor_rejection_item` | LAS, portal (`Fixed`) | both |
| T086 | Field change log (written by SAP, see 5.3d) | (new) | SAP guard | both |
| T087 | Return entity config (plug-in per EntityType) | (new) | admin | both |
| view | `LasOpenReturnField` | — | — | LAS |
| T044 | Change request | `vendor_update_request`, `correction_fields`, LAS details requests | portal, LAS | both |
| T045 | Change request value | `old_values`/`new_values`, LAS `values` | portal, LAS | both |
| T046 | Document change request | `document_change_request` | portal, LAS | both |
| T047 | Agreement signing evidence | LAS `portal-agreements.json` (agreements) | LAS | LAS |
| T048 | Agreement renewal request | LAS `portal-agreements.json` (renewals) | LAS | both |
| T049 | Closure request | LAS `portal-closure-requests.json` | LAS | both |
| T050 | Loan origin | LAS `portal-loan-origin.json` | LAS | LAS |
| T051 | Loan origin collateral | origin `collateral[]` | LAS | LAS |
| T052 | Pushback round | origin `pushback` | LAS | both |
| T053 | Pushback item | `pushback.items[]` | LAS | both |
| T054 | Refund request | LAS `refund-requests.json`, portal `customer_refund` | LAS | both |
| T055 | Refund request line | `lines[]`, `receipts_json`, `doneReceipts` | LAS | both |
| T056 | Refund FI document | `result.documents` | LAS | LAS |
| T060–T074 | Monitoring (15 tables) | `collateral-monitoring.json`, `limit-monitoring.json` | LAS | LAS |
| T076 | Table layout | `table-layouts.json` | LAS | LAS |
| T077 | Table layout item | layouts[] | LAS | LAS |
| T078 | User preference | `_standard` layout, theme, report rail, localStorage | LAS | LAS |

Dropped with no table (state why in code comments when removing): LAS `portal-outbox.json` (decision 6),
`closure-simulation.json` (dev stand-in; delete once T021/T022 live), `sent-to-checker.json` (→ T001 fields), portal
`loan_application` (dead since 2026-11-16), `vendor_agreement` / `agreement_event` (no production reader; synthesised
from Central), LAS outbox flush state, portal id cache, `customer_refund` (decision 7).

---

## 3. Changes to existing tables

### 3.1 T009 `ZFS_LAS_WEB_T009` / `LasWebTP` — the customer

Existing fields (from LAS `customer-requests.mjs` LIMITS; confirm): RequestID 10 (key), BusinessPartner 10, Gstin 20,
Pan 10, Aadhar 12, CustomerType 2 (01 Individual, 02 Organization), YearEst 4, MsmeStatus 3 (01/02/03), UdyamRegNo 20,
Rm 10, ClientName 200, ClientAddress 200, Country 3, PostalCode 10, StateName 20, City 40, CompRegno 21, MobileNo 30,
Email 241, AcNo 20, AcName 200 (doc says 20: confirm), BankName 20, Branch 20, Ifsc 20, Currency 3, demat_id 16,
dp_id 8, bo_id 16, depository 4, status 2, LegalEntityType 30, admin fields.

Gaps found against the portal `vendor` table:
- **Widen in SAP (decided by Om):** `BankName` 20→200, `Branch` 20→200, `StateName` 20→100, `City` 40→100, `ClientAddress` 200→255. `AcName` is already 200 in code (doc says 20: confirm); `Ifsc` 20 is enough (11).
- Portal `street` 255 vs `ClientAddress` 200. Widen to 255.
- Portal `cin` must be exactly 21 alnum; `CompRegno` 21 is assumed to be CIN. ● Q5 confirm.

**Add:**

| Field | Type | Req | Default | Purpose / rules |
|---|---|---|---|---|
| `PortalStatus` | CHAR 2, domain `ZDO_LAS_PSTAT` (§10) | yes | `00` | Onboarding lifecycle. Transition table §10.2, enforced in behaviour (validation on modify). |
| `Source` | CHAR 20 | yes | `SELF_SERVICE` | `SELF_SERVICE` (portal sign-up), `MAKER` (LAS-created), `MIGRATED` (loaded from MySQL, see §14). Origin for returns: `SELF_SERVICE`/`MIGRATED` = PORTAL, `MAKER` = LAS. |
| `PortalPwdHash` | CHAR 128 | no | | **PII-adjacent.** Today unsalted SHA-256 hex (64). Size 128 so a KDF string (e.g. `scrypt$...`) fits when the portal upgrades. Empty = no login. Never returned by the general read; only by `by-email` lookup for the technical user. |
| `PwdChangedAt` | TIMESTAMPL | no | | Lets the portal reject tokens issued before a password change (fixes "no revocation"). |
| `Title` | CHAR 10 | no | | `vendor.title` |
| `ContactName` | CHAR 200 | no | | `vendor.name` (mirrors legal name today; approve path does not mirror — fix in code) |
| `District` | CHAR 100 | no | | |
| `DateOfBirth` | DATS | no | | Individuals; ≥ 21 years enforced by the portal. |
| `CurrencyCode` | — | | | Use existing `Currency`. |
| `AssignedRm` | — | | | Use existing `Rm` (10). **Decided (user):** the target is the LAS Central user id (shown by full name). Interim hack: store the RM's **first name** (cut to 10); a later migration maps first names to user ids. |
| `SubmissionRound` | INT4 | yes | 0 | +1 on each customer submit, never on maker/checker actions. |
| `RegisteredAt`, `SubmittedAt`, `ReturnedAt` | TIMESTAMPL | no | | `ReturnedAt` is not cleared on resubmit. |
| `EmailVerifiedAt`, `PhoneVerifiedAt` | TIMESTAMPL | no | | Written on successful OTP. |
| `IsDraft` | ABAP_BOOLEAN | yes | space | Maker-saved draft (LAS). |
| `LegacyVendorId` | CHAR 10 | no | | Portal MySQL `vendor_id`, migration only; secondary index. |
| `SapVendor` | CHAR 20 | no | | `vendor.sap_vendor` (confirm still used; else drop). |
| `DraftJson` | STRING | no | | Unsent onboarding form state (incl. 3-step wizard). ≤ 1 MB. |

Not added (moved to child tables instead of JSON columns as `SAP-CHANGES.md` proposed): submission snapshots (T041),
returns (T024/T025), change requests (T044/T045), key individuals (T023), read state (T035).

**Keys and indexes**
- Key: `RequestID`.
- Secondary unique: `Email` (lower-case). Enforced in behaviour **and** as a unique secondary index. Rule: unique
  among rows whose `PortalStatus` ≠ `03` (rejected) — a rejected customer may sign up again. Because a DB unique index
  cannot be conditional, implement as: unique index on (`Email`, `EmailSlot`) where `EmailSlot` CHAR 10 = `ACTIVE` for
  live rows and = `RequestID` for rejected rows (set when moving to 03). ● Q7 confirm.
- Secondary non-unique: `Pan` (duplicate PAN check), `BusinessPartner`, `PortalStatus`, `LegacyVendorId`.

**Number range for RequestID.** LAS today generates `CR` + 8 hex in code (not concurrency-safe across hosts). New:
SAP number range object `ZFS_LAS20`, prefix `CR`, 8 digits, assigned in the behaviour `early numbering`. ● Q8.

**Behaviour rules**
- Create: requires `Email`, `Source`; sets `PortalStatus 00`, `RegisteredAt`.
- `PortalStatus` changes only through actions (`submit`, `makerApprove`, `return`, `checkerApprove`, `reject`,
  `resubmit`, `issueAgreement`, `signAgreement`, `activate`, `requestChange`, `forwardChange`, `closeChange`), each
  validating the from-state (§10.2) and writing a T030 row in the same LUW.
- `submit` / `resubmit` also: `SubmissionRound += 1`, `SubmittedAt`, insert T041, close the open T024 round (`Status 03`, `ResubmittedAt`).
- Moving to `03`: set `EmailSlot = RequestID`, clear `PortalPwdHash`.

**Edge cases**
- Two concurrent sign-ups with the same e-mail: the unique index makes the second fail → map to 409 `EMAIL_TAKEN`.
- Old portal rows with `status 01` + open change request: map to `PortalStatus 11` on migration (§14).
- Status strings stored with mixed case in MySQL (`Pending`, `Rejected`, `returned`): the migration lower-cases
  before mapping.

### 3.2 T017 `ZFS_LAS_WEB_T017` / `LasCustomerDocument` — every customer document

Existing: RequestID, DocNumber (key), DocVersion, DocCategory (C67), DocType (D01–D06), Description 40, FileName 200,
MimeType, FileSize, Comments, admin. Proposed in LAS ABAP doc, not confirmed live: `Holder` CHAR 20, `DocTypeId` CHAR 64.

**Add / confirm:**

| Field | Type | Req | Purpose |
|---|---|---|---|
| `Holder` | CHAR 20 | no | `''` (the customer), `signatory`, `ki:<PAN>` (regex `^ki:[A-Z]{5}[0-9]{4}[A-Z]$`). |
| `DocTypeId` | CHAR 64 | yes | Portal type id (25 ids, up to 26 chars: `shop_establishment_licence`). Fixes the VARCHAR(20) truncation. |
| `State` | CHAR 1, domain | yes | `U` uploaded-not-linked (journal), `D` draft, `S` submitted, `H` held for approval (LAS portal-applications), `A` approved/permanent, `R` replaced (superseded by a later round's file), `X` withdrawn (DMS deletion flag set). |
| `Round` | INT4 | no | Submission round the file belongs to. |
| `OriginalName` | CHAR 255 | yes | Raw name (not percent-encoded). |
| `Sha256` | CHAR 64 | yes | Server-computed. |
| `UploadedAt` | TIMESTAMPL | yes | |
| `UploadedByUser` | CHAR 100 | yes | `portal:<id>` or LAS user. |
| `Source` | CHAR 10 | yes | `PORTAL`, `LAS`. |
| `ReplacedBy` | CHAR 25 | no | DocNumber that replaced this file in the same slot. |
| `SupersedesDocNumber` | CHAR 25 | no | the inverse link: the DocNumber this file replaced. |

- `DocType` (D01–D06) stays; ids without a D-code map to **D06** (the portal's 19 extra types). `DocTypeId` keeps the
  real type, so nothing is lost. Fixes the transfer failure on non-SAP types.
- Secondary unique: (`RequestID`, `Sha256`) among `State` ≠ `X` — same bytes cannot be uploaded twice (portal rule 2).
  Implement in behaviour (index non-unique on `RequestID, Sha256`).
- Secondary: (`RequestID`, `DocTypeId`, `Holder`, `State`) for slot lookups.

**Flow (replaces three stores)**
1. Upload: DMS `Upload` (category C67) → insert T017 `State U` with the DMS number → update to `D` (portal draft) or
   `H` (LAS held; the customer's T009 RequestID exists from sign-up, so held documents always have the T017 key — the
   LAS `portal-applications/{id}/documents` route must resolve the portal id to RequestID). A crash between DMS upload and T017 insert leaves an orphan DMS document: insert the T017 row with
   `State U` **before** linking, carrying an idempotency key (T032 `IDEMP`), and let the purge job flag `U` rows older
   than 1 h (replaces LAS NEW-I-2 journal).
2. Replace in slot: new row `D`, old row `X` + DMS deletion flag, `ReplacedBy` set. `?append=1` keeps both (max per
   slot: 1, `other` 3; per customer 150, excluding agreement files).
3. Submit: `D` → `S`. Checker approval: `S`/`H` → `A`. Reject/return: unchanged (fixes "bytes never released" — DMS keeps
   them; no portal copy exists).
4. Customer delete (draft/returned only): `X` + DMS deletion flag. Never physical.

Limits enforced by callers: 5 MiB per file (exactly 5,242,880 accepted), PDF/PNG/JPEG by magic bytes, Description ≤ 40.

### 3.3 T023 `LasKeyIndividual` — reuse for portal key individuals

Fields already match the portal's `key_individuals_saved` JSON (pan 10, person_name 100, aadhaar CHAR 12 (full, unmasked; was masked CHAR 20), mobile 16,
address_line1–3 100, district/city/state_name 60, pin_code 10, pan_verified, pan_verified_date/time). Portal writes go
through LAS. Max 20 per customer (portal `MAX_INDIVIDUALS`). Replace = delete-by-key + create, in one LUW (already
tested 2026-11-24). Legal entity type → T009 `LegalEntityType` (exists). No new fields.
Edge: a removed key individual leaves T017 rows with `Holder ki:<PAN>`; they stay (counting ignores them).

### 3.4 T001 `LasSanction` — add

| Field | Type | Purpose |
|---|---|---|
| `SentToCheckerBy` | CHAR 100 | Replaces `sent-to-checker.json`; ETag covers the race. Clear on checker approve, **reject**, return and on proposal delete (today `proposalDelete` leaves stale ids). |
| `SentToCheckerAt` | TIMESTAMPL | |
| `PortalCustomerId` | CHAR 10 | T009 RequestID of the portal customer (no link exists today). |
| `Remark` | CHAR 255 | Confirm exists (config says yes, code says not yet). Latest remark only; history in T030. |
| `SancStage` | CHAR 2 | Confirm exists. |

### 3.5 T004 `LasDrawdown` — add

`PortalCustomerId` CHAR 10; `PortalStage` CHAR 10 (domain: `maker`, `checker`, `returned`, `rejected`);
`PortalRound` NUMC 3; `PortalSubmittedAt` TIMESTAMPL; `DrawdownProductKey` CHAR 10. ● Q9: confirm whether `Status`
exists on T004 (description says removed 2026-10-08; defaults still name it). History → T030 (`OBJ_TYPE DRAWDOWN`).

### 3.6 T021 / T022 — closure

T021 add `CustReqId` CHAR 11 (link to T049, replaces parsing the id out of `ZinitRemarks`). Add a DDIC domain on
`Zstatus` (01–05). T022 add `LOCAL_LAST_CHANGED_AT` so line updates can use `If-Match` instead of `*`.

---

## 4. Shared tables

### 4.1 T030 Event history (generic audit)

| Field | Type | Key | Req | Notes |
|---|---|---|---|---|
| `EventUuid` | SYSUUID_X16 | K | yes | |
| `ObjType` | CHAR 30, domain | | yes | `CUSTOMER`, `CHANGE_REQ`, `DOC_CHANGE_REQ`, `DOCUMENT`, `LOAN_APP`, `DRAWDOWN`, `REFUND_REQ`, `CLOSURE_REQ`, `DETAILS_REQ`, `SUPPORT`, `AGREEMENT`, `MONITOR` |
| `ObjKey` | CHAR 60 | | yes | e.g. RequestID, `1000/00000012` |
| `Seq` | INT4 | | yes | Per (ObjType, ObjKey), from a per-object counter; used for ordering. Ties resolved by `At`. |
| `Action` | CHAR 60 | | yes | Values: see list below. |
| `ActorRole` | CHAR 20 | | yes | `customer`, `maker`, `checker`, `las`, `system`, `central` |
| `ActorUser` | CHAR 100 | | no | LAS username or customer email. **PII.** Never shown to customers. |
| `Round` | INT4 | | no | |
| `StatusBefore`, `StatusAfter` | CHAR 30 | | no | |
| `Remark` | STRING | | no | |
| `BeforeJson`, `AfterJson` | STRING | | no | Field values; for customer detail changes store **field names only** for bank/ID fields (portal rule), values elsewhere. |
| `At` | TIMESTAMPL | | yes | |

Indexes: (`ObjType`, `ObjKey`, `Seq`); (`ObjType`, `Action`, `At`); (`ObjType`, `At`) for date-range reads of high-volume monitor rows (daily runs × facilities). If monitor volume hurts customer-history reads, split `MONITOR` into its own table with the same layout.
Append-only: no update, no delete (behaviour: create only).
Actions known today (non-exhaustive, keep as free text with this list documented): `signed_up`, `submitted`,
`resubmitted`, `approval_recorded`, `returned_for_correction`, `returned_to_maker`, `rejected`, `maker_edited`,
`details_updated`, `demat_details_saved`, `legal_entity_type_saved`, `key_individuals_saved`,
`sap_business_partner_created`, `support_request_sent`, `submitted_to_las`, `resubmitted_to_las`,
`document_uploaded`, `document_withdrawn`, `requested`, `maker_forward`, `maker_return`, `maker_reject`,
`checker_approve`, `checker_return`, `checker_reject`, `document_changed`, `approved`, `reversed`, `cancelled`,
`returned`, `agreement_signed`,
`renewal_requested`, `renewal_withdrawn`, monitor actions.
Edge: the write must be in the **same LUW** as the change it records (portal does this today; LAS audit writes are
best-effort and must become same-LUW).

### 4.2 T031 Verification (OTP)

| Field | Type | Key | Notes |
|---|---|---|---|
| `VerificationId` | CHAR 36 | K | UUID |
| `App` | CHAR 5 | | `PORTAL`, `LAS` |
| `Purpose` | CHAR 20 | | `SIGNUP_EMAIL`, `SIGNUP_PHONE`, `AGREEMENT`, `LAS_LOGIN`, ... |
| `Channel` | CHAR 5 | | `EMAIL`, `PHONE` |
| `Address` | CHAR 241 | | Lower-case email or E.164 phone. **PII.** |
| `SubjectRef` | CHAR 40 | | Customer id / agreement id the code is for (blank at sign-up) |
| `CodeHash` | CHAR 64 | | HMAC-SHA256(secret, `<id>:<code>`). Never the code. |
| `Attempts` | INT1 | | 0..5 |
| `SentAt`, `ExpiresAt` | TIMESTAMPL | | 10 min validity |
| `VerifiedAt`, `SupersededAt`, `ConsumedAt` | TIMESTAMPL | | `ConsumedAt` new: makes a verification single-use (fixes "one verified phone backs several sign-ups"). |
| `PurgeAt` | TIMESTAMPL | | SentAt + 24 h |

Index: (`Channel`, `Address`, `SentAt`) for resend (60 s) and hourly (5) limits.
Atomic rules (behaviour actions, not caller read-then-write):
- `verify`: `UPDATE … SET Attempts = Attempts + 1 WHERE Attempts < 5 AND VerifiedAt IS INITIAL AND SupersededAt IS
  INITIAL AND ExpiresAt > now` — implement as an action that locks the row (enqueue) then checks. Correct code sets
  `VerifiedAt`.
- `send`: lock (`Channel`, `Address`) via enqueue (§10), count rows in the last hour, supersede older live rows, insert,
  **then** send the message (portal today sends first; reversing removes the "code sent but not recorded" case — on a
  send failure, delete the row).
- Status read by id is unauthenticated today; keep the id unguessable (UUID) and return only the status.

### 4.3 T032 Ephemeral key

| Field | Type | Key | Notes |
|---|---|---|---|
| `KeyType` | CHAR 20 | K | domain below |
| `KeyValue` | CHAR 128 | K | Raw value, or SHA-256 hex if longer than 128 |
| `Counter` | INT4 | | |
| `WindowStart` | TIMESTAMPL | | |
| `ExpiresAt` | TIMESTAMPL | | purge after |
| `Digest` | CHAR 64 | | SHA-256 of the request body (EVENT_IN replay check: same key + same digest = replay 200; different digest = 409) |
| `Payload` | STRING | | optional (stored response for IDEMP) |
| `CreatedAt` | TIMESTAMPL | | |

| KeyType | KeyValue | Semantics | TTL |
|---|---|---|---|
| `CAPTCHA_NONCE` | nonce | insert = consume; duplicate key = already used | 5 min |
| `LOGIN_FAIL` | sha256(lower(email) + ip) | counter, fixed 15 min window, block at 5 (portal); LAS: 10/min per address | 15 min |
| `PWD_CHANGE_FAIL` | same | separate counter (portal shares one today — fix) | 15 min |
| `OTP_PROOF` | proof id | insert = use; duplicate → 409 `otp_proof_used` (LAS NEW-A-3) | 30 days |
| `EVENT_IN` | event id | inbound event ledger (LAS NEW-A-2); `Digest` = body digest; duplicate with same digest = replay (200), different digest = 409 | 90 days ● Q10 |
| `IDEMP` | `<route>:<Idempotency-Key>` | Payload = stored response; create/submit/upload | 24 h |
| `SESSION_REVOKED` | sha256(token) | LAS logout list (optional) | token expiry |
| `SUPPORT_DUP` | sha256(customer + topic + ref + message) | 120 s dedupe | 120 s |
| `RATE` | `<scope>:<subject>` e.g. `support:<id>`, `agr-otp-send:<id>`, `agr-sign:<id>`, `agr-preview:<id>`, `captcha-issue:<ip>` | counter in window | 1 h |
| `OTP_RESEND` | `<agreement>:<customer>` | next allowed send | 60 s |

Atomicity: create with unique key (duplicate → `cx_..._duplicate` → caller maps). Counters: read + update with ETag,
retry once on 412. Edge: SAP writes through LAS's `sapRequest` clear LAS's workspace cache (`sap/client.mjs`); T032
writes must use a path that does not (LAS survey `prefs-caches.md` S13).

### 4.4 T033 Communication (one row per customer communication)

| Field | Type | Key | Req | Notes |
|---|---|---|---|---|
| `CommId` | SYSUUID_X16 | K | yes | Portal exposes `comm-<CommId>` (portal id regex must widen from `comm-\d{1,18}`). |
| `CustomerId` | CHAR 10 | | yes | T009 RequestID |
| `BusinessPartner` | CHAR 10 | | no | |
| `SourceKey` | CHAR 160 | | yes | `^[\w.:/|-]{1,160}$`. Unique per customer. |
| `CommType` | CHAR 20 | | yes | `memo`, `invoice`, `email`, `agreement`, `receipt`, `allocation`, `drawdown`, `sanction`, `collateral`, `refund`, `closure` |
| `Subject` | CHAR 300 | | yes | |
| `Summary` | CHAR 1000 | | no | |
| `Body` | STRING | | no | ≤ 200,000 chars (caller cuts and logs) |
| `BodyFormat` | CHAR 10 | | no | `text`, `html`, `document` |
| `SentTo` | CHAR 1000 | | no | **PII**; comma list (255 too short) |
| `ApplicationRef` | CHAR 40 | | no | `RF-…`, `CR-…`, `CLS-…`, sanction/drawdown ref |
| `SanctionNo`, `DrawdownNo` | CHAR 40 | | no | |
| `DocKind` | CHAR 20 | | no | `sanction`, `drawdown`, `invoice` (both or neither with DocId) |
| `DocId` | CHAR 200 | | no | |
| `AttachmentNames` | CHAR 300 | | no | as e-mailed |
| `SentAt` | TIMESTAMPL | | yes | |
| `SentByUser` | CHAR 100 | | no | **PII** |
| `MailStatus` | CHAR 12 | | no | `sent`, `failed`, `temporary`, `none` |

Indexes: unique (`CustomerId`, `SourceKey`); (`CustomerId`, `SentAt` desc); (`CustomerId`, `CommType`, `ApplicationRef`).
Edge cases:
- **LAS builds some source keys with `Date.now()`** (`portal-events.mjs:88`, used at :97, :113, :164, :240): replays
  create duplicates. Agreed replacements: receipt `<companyCode>-<srNo>:<stage>`; allocation `<allocationNo>`;
  application `<cc>-<no>:<stage>:<round>`; collateral `<sanction>:<requestId>:<stage>`. A deliberate re-notice
  carries a round or sequence. (LAS code change, not done.)
- Insert with an existing (`CustomerId`, `SourceKey`) → return the existing row (idempotent 200), never overwrite.
- The portal's old rule "a duplicate refund under another source key drops the whole push" disappears because refunds
  are T054, not part of this insert.
- Lists capped at 500 today with no paging; the service must support `$top/$skip`.

### 4.5 T034 Communication attachment

Key `CommId` + `Seq` (NUMC 3). Fields: `FileName` CHAR 255, `ContentType` CHAR 100 (`application/pdf` only),
`SizeBytes` INT4, `Sha256` CHAR 64, `DmsDocNumber` CHAR 25, `DmsDocVersion` CHAR 2, `DmsCategory` CHAR 3 (new, §11).
Limits: 10 per communication, 5 MB each, 15 MB total; `%PDF-` header. Written in the same LUW as T033 after the DMS
uploads; on failure the DMS documents get the deletion flag. Refund PDF = the attachment with `Seq 1` of the refund
communication (portal rule kept; consider a `Purpose` CHAR 20 field instead of relying on Seq 1 — recommended).

### 4.6 T035 Communication read

Key `CustomerId` CHAR 10 + `ItemId` CHAR 120 (`comm-<uuid>`, `agr-<id>-v<n>-issued|signed`, bell ids such as
`payment-<receipt>-alloc-<day>`). `ReadAt` TIMESTAMPL. Insert-only; duplicate key = already read (no error).
Edge: the bell accepts any well-formed id today; keep the regex `^[\w.:-]{1,120}$` and cap 200 ids per call.
Retention ● Q11 (none today; propose purge of rows whose item is older than 1 year).

### 4.7 T036–T038 E-mail groups and event recipients

- T036 `EmailGroup`: key `GroupCode` CHAR 30 (`SUPPORT`, maker/checker group codes …); `Description` CHAR 100;
  `IsActive` ABAP_BOOLEAN.
- T037 `EmailGroupMember`: key `GroupCode` + `Email` CHAR 241; `IsActive`.
- T038 `NotificationEventRecipient`: key `EventCode` CHAR 40 (e.g. MSME invoice event) + `GroupCode`; `IsActive`.
Today these live in another app's database ("Configure Emails" screen). ● Q12: who maintains them after the move (a LAS
admin screen, or SM30 maintenance view)? Readers fall back to `MAKER_EMAIL` / `SUPPORT_EMAIL` env when empty.

### 4.8 T039 Configuration

Key `Scope` CHAR 20 + `ConfigKey` CHAR 60; `ValueJson` STRING; `ChangedByUser`. Holds monitor scheduler, reminders,
escalation, e-mail footer (PII: contact row), `limitMonitoring.consecutiveDays`.

### 4.9 T040 `LasReturnField` — per-entity list of flaggable fields

User ruling (2026-11-26, approved by LASCO-UI-Worker via LASCO-Re-Architecture): return reasons are **free text** (T025
`Remark`, required on every item). There is no reason catalogue; `ReasonCode`/`ReasonLabel` exist nowhere; the portal's
`rejection_reason` table is **not migrated** (the `/las/return-reasons` dependency is dropped). T040 (entity
`LasReturnField`) is only the list of fields that may be flagged. Key (`EntityType`, `FieldKey`).

| Field | Type | Key | Notes |
|---|---|---|---|
| `EntityType` | CHAR 30, `ZDO_LAS_OBJTYPE` | K | |
| `FieldKey` | CHAR 40 | K | form key, or `doc_<DocTypeId>` |
| `FieldLabel` | CHAR 100 | | |
| `FieldGroup` | CHAR 30 | | |
| `EditCustomer`, `EditMaker`, `EditChecker` | ABAP_BOOLEAN | | which role may edit the field |
| `LockedByGstin` | ABAP_BOOLEAN | | locked only while `T009.Gstin` is non-blank |
| `Active` | ABAP_BOOLEAN | | |
| `SortOrder` | INT4 | | |

There is **no separate `Locked` column**: "locked" means all three `Edit*` flags are blank (CUSTOMER rows for `email`,
`registration_number`, `contact_person`).

`LockedByGstin = X` on `vendor_legal_name`, `street`, `region`, `postal_code`, `pan`, and `gstin` itself.

**Offered list for a target role** = `Active` rows with `Edit<role> = X`, minus `LockedByGstin` rows when `T009.Gstin <> ''`.
The service evaluates `T009.Gstin` **at return-create time, in the same LUW** (the GSTIN can change mid-application). Any
other `FieldKey` gets 422 `FIELD_NOT_FLAGGABLE`. Decided (user): fields the returned-to role cannot edit are hidden from the
reviewer's marking screen and cannot be flagged; the same rule applies by role for MAKER and CHECKER targets.

**Do not merge with the change-request lock list (T044/T045).** Post-activation change requests use an **unconditional**
locked list (`gstin`, `pan`, `vendor_legal_name`, `street`, `region`, `postal_code`; portal `profile.py` `LOCKED_PROFILE_FIELDS`),
while returns follow the **conditional** `LockedByGstin` rule above (portal `change_requests.py` `_field_master` locks only
when the customer has a GSTIN). The frontend `profileFields.js` `LOCKED_KEYS` also includes `email`, consistent with "plain
locked". The UI's field lists are read from here (interim: the portal keeps its hard-coded lists until the read endpoint
exists). `date_of_birth` needs no reason row (moot).

---

## 5. Customer onboarding tables

**No parallel tables for the portal's pushback design** (reconciled with LASCO-Re-Architecture / LASCO-UI-Worker, 2026-11-25):
the proposed `ZLAS_APP_*` objects map as RETURN→T024 (`EntityType CUSTOMER`), RETURN_ITEM→T025, LINK→T009 itself
(`LegacyVendorId`; `GstinAtSubmit` in T041), SUBMISSION→T041, SUBMISSION_CHG→T086, DOC→T017, STATUS→T009 `PortalStatus` plus
T030 history, field list→T040 (no reason catalogue). Source note: `onboarding-pushback-reconciled.md` in the LAS session scratchpad. Its
masking statements ("last 4 characters only") are superseded by the owner's no-masking decision.

### 5.1 T041 Submission snapshot

Key `CustomerId` + `Round` (INT4). `DetailsJson` STRING (email, the 22 onboarding fields, demat, DOB — **add** key
individuals and legal entity type, which today are missing from the snapshot), `DocumentsJson` STRING (T017 rows of
that round: DocNumber, DocTypeId, Holder, OriginalName, SizeBytes, Sha256), `SubmittedAt`.
Added columns (reconciliation 2026-11-25): `AnswersReturnNo` NUMC 3 (the T024 `RoundNo` this submission answers; 0 for the
first submit), `SubmittedBy` CHAR 241 (the customer's e-mail, **PII**), `DocsComplete` and `ReadyForCheck` ABAP_BOOLEAN,
`GstinAtSubmit` CHAR 20. LAS reads T041 and T017 rows in state `S`/`A` only, never drafts (T009 `DraftJson`, T017 `D`); an
access control (DCL) hides drafts from the LAS technical user.
Today a failed snapshot insert is swallowed; here it is part of the submit LUW (submit fails if it fails). Duplicate
(`CustomerId`, `Round`) is impossible because `SubmissionRound` is incremented in the same LUW.

### 5.2 T024 Return round — generic, every LAS review (scope change 2026-11-25)

Field-wise mark-and-return applies to **every** maker/checker review, not only portal customers (user decision via
LASCO-UI-Worker; design agreed with LASCO-Re-Architecture). Entity `LasReturn`, RAP root with composition to T025,
lock master + total ETag on the root, deep create. There are no `PORTAL_*` entity types: a portal loan application is a
T001 row and a portal drawdown a T004 row; the customer appears as role `CUSTOMER`.

| Field | Type | Key | Notes |
|---|---|---|---|
| `EntityType` | CHAR 30, domain `ZDO_LAS_OBJTYPE` (shared with T030 `ObjType`) | K | `CUSTOMER` (T009), `LOAN_APP` (T001), `DRAWDOWN` (T004), `RECEIPT` (T007), `PREPAYMENT` (T014), `SALE` (T019), `CLOSURE` (T021), `REFUND_REQ` (T054), `CHANGE_REQ`, … |
| `EntityKey` | CHAR 60 (same as T030 `ObjKey`) | K | e.g. RequestID, `1000/00000012` |
| `RoundNo` | NUMC 3 | K | SAP `max(RoundNo)+1` per entity; concurrent create → 409, re-read, retry |
| `ReturnedFromRole` | CHAR 10 | | `MAKER`, `CHECKER` |
| `ReturnedToRole` | CHAR 10 | | `MAKER`, `CHECKER`, `CUSTOMER` |
| `ReturnedByUser` | CHAR 100 | | explicit LAS user; internal only |
| `ReturnedAt` | TIMESTAMPL | | |
| `EntityRound` | INT4 | | renamed from `SubmissionRound`: the entity's own submit counter at return time (T009 `SubmissionRound`, T050 `PushbackRound`, T004 `PortalRound` …), 0 when it has none. No customer column remains in T024/T025 |
| `OverallRemark` | CHAR 1000 | | |
| `Status` | CHAR 2, `ZDO_LAS_RETSTAT` | | 01 Pending send (legacy) · 02 With customer · 03 Resubmitted · 04 Failed (legacy) · 05 With an internal role · 06 Withdrawn |
| `Reply` | CHAR 255 | | (was PortalReply) |
| `SentAt`, `ResubmittedAt` | TIMESTAMPL | | |
| `WithdrawnAt` | TIMESTAMPL | | set when LAS withdraws an open round (reconciliation 2026-11-25) |
| `WithdrawnBy` | CHAR 100 | | LAS user; internal only |
| `ItemCount` | NUMC 3 | | determination |

Transitions (RAP validations): 01→02, 01→04 (Reply required), 02→03, 05→03, and 01/02/05→06 (withdraw, LAS only). Rounds
returned to `CUSTOMER` now **start at 02**: there is no send step, because the return and `PortalStatus 04` are written in
one LUW (01 and 04 stay only as legacy/migration codes). This also removes "the portal flips on first read"; a "customer
has seen it" time, if wanted, is T035 read state, not a status. Rounds returned to `MAKER`/`CHECKER` start at 05.
Withdrawal reverts `PortalStatus 04` to the queue it came from (01 or 05).
Concurrency uses the RAP total ETag (`LocalLastChangedAt`) with `If-Match`; the portal confirmed it can send `If-Match`, so no
`Version` column is added. A return is a deep create with `RoundNo = max+1`; a clash returns 409. **One open round (01/02/05) per (EntityType, EntityKey).** A return
needs a remark or ≥ 1 item. Kept forever as history.

### 5.3 T025 Return item (entity `LasReturnItem`)

| Field | Type | Key | Notes |
|---|---|---|---|
| `EntityType`, `EntityKey`, `RoundNo` | | K | from parent |
| `ItemNo` | NUMC 3 | K | |
| `FieldKey` | CHAR 40 | | unique per round (validation + secondary unique index) |
| `FieldLabel` | CHAR 100 | | |
| `FieldGroup` | CHAR 30 | | free text (was Section): Contact, Bank, Demat, Collateral, Documents … |
| `Remark` | CHAR 255 | | the free-text reason; **required on every item** |
| `ValueShown` | CHAR 255 | | the value as shown to the editor, unmasked; display only |
| `Fixed` | ABAP_BOOLEAN | | one-way; set only by the return guard (5.3d) when a T086 row exists for the field, never by the client or by value comparison |
| `FixedAt` | TIMESTAMPL | | |
| `ConfirmedUnchanged` | ABAP_BOOLEAN | | the customer confirmed the flagged value is already correct |
| `ConfirmedAt` | TIMESTAMPL | | |

On resubmit every item must be `Fixed` or `ConfirmedUnchanged`; otherwise the resubmit is refused (409 `UNANSWERED_ITEMS`).
**Write owners** (RAP feature control on the calling technical user's role): the portal writes only `Fixed`, `FixedAt`,
`ConfirmedUnchanged`, `ConfirmedAt`; LAS writes everything else. **Superseded (17.3 #8):** Customer Central now calls SAP directly; the CUSTOMER-only field split is enforced by the guard in SAP. Was: the portal never calls SAP (only LAS does; PORTAL-CHANGES §1, REVISION-1 #3). The split is therefore enforced by a
**LAS-side portal writer path** (e.g. `runPortalCustomerWrite`, field allow-list: T025 `Fixed`, `FixedAt`, `ConfirmedUnchanged`,
`ConfirmedAt`; T009 flagged fields only) that calls SAP with a **separate LAS technical user** from the maker/checker path
(today both would use `FS_DEV`). RAP feature control keys on that user's role.

### 5.3a CDS view `ZI_FS_LAS_OPENRETURNFIELD` (entity `LasOpenReturnField`, read-only)

T025 ⋈ T024 where T024 `Status` in (01, 02, 05). Columns: EntityType, EntityKey, RoundNo, ReturnedToRole, FieldKey,
Fixed. Used for the rule "while a round is open, only flagged fields may change, and only by the role it was returned
to".

### 5.3b T086 Field change log (entity `LasFieldChange`)

| Field | Type | Key | Notes |
|---|---|---|---|
| `EntityType` | CHAR 30 (`ZDO_LAS_OBJTYPE`) | K | |
| `EntityKey` | CHAR 60 | K | |
| `ChangeNo` | NUMC 6 | K | max+1 per entity |
| `BatchUuid` | SYSUUID_X16 | | groups the fields of one save |
| `EventUuid` | SYSUUID_X16 | | the T030 row of that save |
| `RoundNo` | NUMC 3 | | open T024 round, if any |
| `FieldKey` | CHAR 40 | | |
| `FieldLabel` | CHAR 100 | | |
| `FieldGroup` | CHAR 30 | | |
| `OldValue`, `NewValue` | CHAR 255 | | stored in full, unmasked (owner decision) |
| `Truncated` | ABAP_BOOLEAN | | set when a value was cut to 255 (the `Masked` flag is dropped) |
| `ChangedByUser` | CHAR 100 | | **PII** |
| `ChangedByRole` | CHAR 10 | | `MAKER`, `CHECKER`, `CUSTOMER`, `SYSTEM` |
| `ChangedAt` | TIMESTAMPL | | |

**Protection of full values.** T025 `ValueShown` and T086 `OldValue`/`NewValue` hold full Aadhaar, PAN and account numbers
forever (append-only, no purge). Protection therefore rests on DCL / authorizations on those columns: the portal's technical
user must not be able to read them for other customers (own `RequestID` only), and LAS must keep not logging bank values
(`portal-details-requests.mjs` header). Retention is an open decision (Q20).

Append-only (create only). **Written by SAP, not LAS**: the return guard (5.3d) writes the T086 rows and the T030 row inside
the same LUW as the record change, so they cannot be skipped or forged from the browser (covers relay mode). Index
(`EntityType`, `EntityKey`, `ChangedAt`). T024 has an association `_Changes` to T086 on (`EntityType`, `EntityKey`, `RoundNo`).

### 5.3c T087 `LasReturnEntity` — plug-in config per EntityType

One row per returnable entity type. Adding an entity = one T087 row + its T040 rows + one line in its behaviour definition.

| Field | Type | Notes |
|---|---|---|
| `EntityType` | CHAR 30 K | `ZDO_LAS_OBJTYPE` |
| `ServiceName`, `EntitySet` | CHAR 40, CHAR 40 | where the record lives (e.g. `ZFS_SD_LASSANCTION` / `LasSanction`) |
| `KeyFormat` | CHAR 60 | canonical key pattern, e.g. `CCCC/NNNNNNNN` |
| `StatusField` | CHAR 30 | the record's status column (T001 `Status`, T009 `PortalStatus` …) |
| `StatusOnReturnCust`, `StatusOnReturnInt` | CHAR 4 | status set on return to the customer / to maker or checker |
| `StatusOnResubmitToMaker`, `StatusOnResubmitToChecker` | CHAR 4 | status set on resubmit, by returner |
| `SnapshotKind` | CHAR 10 | `T041` (customer), `T086` (default: the change rows are the snapshot), `NONE` |
| `TargetByMaker`, `TargetByChecker` | CHAR 30 | allowed `ReturnedToRole` values when a maker/checker returns (non-customer entities) |
| `Active` | ABAP_BOOLEAN | |

Status maps (to confirm per entity): CUSTOMER: return to customer `PortalStatus 04`, internal return `01`, resubmit `01`/`05`.
SANCTION (T001) and DRAWDOWN (T004): return gives **new `ZDE_LAS_STATUS 05 Returned`** (today 01–04 only; TBC), resubmit gives 01.
T087 row `CUSTOMER`: `TargetByMaker = CUSTOMER`, `TargetByChecker = MAKER`.
Other entities: no status field confirmed yet.

### 5.3d `ZCL_LAS_RETURN_GUARD` — enforcement for every edit

One shared ABAP class called from every returnable entity's behaviour (LAS or portal edits alike).
- **Validation on save:** while `LasOpenReturnField` has an open round for the key, every changed field must be in it and
  `caller_role = ReturnedToRole`; otherwise `FIELD_NOT_FLAGGED`. Outside a round, normal rules apply.
- **Determination on save:** writes the T086 rows (old/new from the before-image) and the T030 row, and sets T025 `Fixed`,
  in the same LUW.
- **`caller_role`:** passed as the `Role` parameter of the entity action `correct` (every edit during a round goes through
  it); the portal writer user is always CUSTOMER.
- The LAS-side check stays as advisory UX; the portal keeps `restrict_to_open_return`. This settles Q22 as option (c).

**Return target** is computed by SAP, never chosen by the client (`TARGET_NOT_ALLOWED`, 422). **Decided (owner):** a
LAS-created customer returns to the LAS maker; only a portal-created one returns to CUSTOMER; no invite flow. Origin is a CDS
element derived from T009 `Source` (`SELF_SERVICE`/`MIGRATED` = PORTAL, `MAKER` = LAS); no new column unless `Source` can change.

| Origin | Returned by | ReturnedToRole |
|---|---|---|
| PORTAL | MAKER | CUSTOMER |
| PORTAL | CHECKER | MAKER only (user ruling) |
| LAS | CHECKER | MAKER |
| LAS | MAKER | not allowed |

**Service contract** (`ZFS_SD_LASRETURN`; the LAS API mirrors it under `/api/customer-portal/returns/*` with `X-Portal-Key`,
scoped to the customer's own key, reaching SAP via the second, server-only LAS technical user). Every write carries
`If-Match` and returns the new ETag (`@odata.etag` and header). Actions: `LasReturn/resubmit {RoundNo, EntityRound}`,
`LasReturn/withdraw {Remark}` (FS_DEV, returner or checker), entity action `correct`. `LasOpenReturnField` stays narrow and
indexed on (`EntityType`, `EntityKey`); the portal re-reads it after every edit, so no expand and no workspace build.

| Code | HTTP | When |
|---|---|---|
| `STALE_VERSION` | 409 | ETag mismatch, or `RoundNo`/`EntityRound` sent differs from current |
| `UNANSWERED_ITEMS` | 409 | resubmit with an item neither `Fixed` nor `ConfirmedUnchanged` |
| `ROUND_OPEN` | 409 | create while a round is open for the key (also the loser of two concurrent creates) |
| `ROUND_CLOSED` | 409 | answer, resubmit or withdraw on a closed round |
| `FIELD_NOT_FLAGGABLE` | 422 | unknown, inactive, locked (all `Edit*` blank), `LockedByGstin` with a non-blank GSTIN, or not editable by the target role |
| `FIELD_NOT_FLAGGED` | 422 | correcting a field not in the open round |
| `DUPLICATE_FIELD` | 422 | same `FieldKey` twice in one round |
| `TARGET_NOT_ALLOWED` | 422 | target not allowed for (origin, returner) |
| `ROLE_MISMATCH` | 403 | caller is not the role the action requires |

### 5.4 T044 Change request (header)

| Field | Type | Notes |
|---|---|---|
| `ChangeReqId` | CHAR 11 (K) | number range `ZFS_LAS21`, prefix `UR-`/`DU-` kept for display ● Q8 |
| `CustomerId` | CHAR 10 | |
| `BusinessPartner` | CHAR 10 | |
| `Kind` | CHAR 12 | `PROFILE` (portal profile fields), `CORRECTION` (application-level, before approval), `DEMAT`, `BANK` (LAS details requests) |
| `Origin` | CHAR 10 | `portal`, `las` |
| `Status` | CHAR 20, domain | `REQUESTED` (maker queue), `FORWARDED` (checker queue), `RETURNED`, `REJECTED`, `APPLIED`, `CANCELLED` |
| `CustomerReason` | STRING | customer-visible reason (maker return / reject) |
| `RequestedByUser`, `RequestedAt` | | customer email **PII** |
| `MakerUser`, `MakerAt`, `CheckerUser`, `CheckerAt` | | internal |
| `AppliedAt` | TIMESTAMPL | |

Rules: one open request (`REQUESTED`/`FORWARDED`) per customer and `Kind` group — enforce with T032-style unique slot
or enqueue on `CustomerId` (portal today checks then inserts: race). Four-eyes: checker ≠ maker (case-insensitive) on
approve. Disbursement lock (any drawdown disbursed/settled, or LAS unreadable → fail closed) blocks create, forward and
approve. Approve applies T045 `NewValue`s to T009 only if T009's current values still equal `OldValue`s (stale →
409), all in one LUW with T030 rows. `CORRECTION` kind sets `PortalStatus 10/11` and has no values (field keys only).
Fixes found: demat fields must be in the checker's allowed list (portal F-1 bug); legal-name approve must also set
`ContactName` (F-2).

### 5.5 T045 Change request value

Key `ChangeReqId` + `FieldKey` CHAR 40. `T009Field` CHAR 30, `OldValue` CHAR 255, `NewValue` CHAR 255.
**PII** (bank account, demat ids): restrict read. Locked fields once GSTIN/PAN registered: `gstin`, `pan`,
`vendor_legal_name`, `street`, `region`, `postal_code` (validated by caller and by behaviour). This list is **unconditional** and is not the conditional return list in T040 (§4.9). 1–30 keys per request.

### 5.6 T046 Document change request

Key `DocChangeId` CHAR 11 (number range). `CustomerId`, `Kind` (`add`/`replace`), `DocTypeId` CHAR 64 (only the six
D-mapped ids accepted today), `DocType` CHAR 3, `ReplacesDocNumber` CHAR 25, `StagedDocNumber` CHAR 25 (the staged file
is a T017 row with `State D` and DMS link — no bytes in the request), `OriginalName` 255, `MimeType` 50, `SizeBytes`,
`Sha256`, `CustomerNote` CHAR 500, `Status` (as T044), `CustomerReason` CHAR 500, maker/checker user+at,
`AppliedDocNumber`, `AppliedDocVersion`, `AppliedAt`.
Rules: one open request per (`CustomerId`, `DocTypeId`) — enforce atomically (portal race). Dedupe on `Sha256` against
T017 non-withdrawn rows and open/approved requests (not against failed transfers, which no longer exist). For
`replace`, approved DMS number must equal `ReplacesDocNumber`. Customer cannot cancel (no route today) ● Q14.

---

## 6. LAS workflow tables

### 6.1 T047 Agreement signing evidence (LAS NEW-A-1)

Key `AgreementId` CHAR 40 (`<CompanyCode>-<SrNo>-<Version>`). Fields: `CompanyCode` 4, `SrNo` NUMC 8, `Version` NUMC 3,
`CustomerId` CHAR 10, `SignedAt`, `ReceivedAt` TIMESTAMPL, `SignedByUser` CHAR 241, `ClientIp` CHAR 64, `UserAgent`
CHAR 400, `IssuedSha256`, `SignedSha256` CHAR 64, `SignerName` 100, `SignerDesignation` 100, `SignerMobileMasked` 20,
`OtpChannel` 10, `OtpVerifiedAt`, `OtpProofId` CHAR 100, `SignatureMethod` 10 (`draw`/`type`/`upload`),
`SignatureBlockApplied` ABAP_BOOLEAN, `DetailsConfirmedAt`, `SignedDocNumber` CHAR 25 (T015 link).
Index: `CustomerId`. Written once (upsert on the same event = no-op). OTP proof single-use via T032 `OTP_PROOF` in the
same LUW. Event replay via T032 `EVENT_IN`.
Edge: the portal sends a new event id on every request (double click = two events); T032 `OTP_PROOF` is what stops the
second signature.

### 6.2 T048 Agreement renewal request (LAS NEW-A-5)

Key `AgreementId`. `State` CHAR 10 (`none`, `requested`), `RequestedAt`, `Note` CHAR 500, `EventId` CHAR 36,
`WithdrawnAt`. The row is the "one open request" constraint.

### 6.3 T049 Closure request (LAS NEW-B-1)

Key `ClosureReqId` CHAR 11, `CL-` + 8 digits from number range `ZFS_LAS23` (agreed with LAS; replaces `CR-` + 8 hex from `randomUUID` in `portal-closures.mjs:252`, which collided with T009 `CR` ids). Existing `CR-` closure ids, if any, get a mapping at migration. Fields:
`CompanyCode` 4, `SrNo` NUMC 8, `SanctionNo` CHAR 13, `BusinessPartner` 10, `CustomerId` 10, `Note` CHAR 200,
`Status` CHAR 10 (`REQUESTED`, `DECLINED`, `INITIATED` — the last set when T021 is created and `CustReqId` linked),
`RequestedAt`, `DeclinedByUser`, `DeclinedAt`, `Remarks` CHAR 500.
Index: (`CompanyCode`, `SrNo`, `Status`) — one open request per facility (enforce); `BusinessPartner`; `CustomerId`.
History → T030 `CLOSURE_REQ`.

### 6.4 T050–T053 Loan origin and pushback (LAS NEW-D-1..4)

- **T050 Loan origin**: key `CompanyCode` + `SrNo` (= T001 key; a T001 row may have no origin, and an origin may outlive
  a deleted T001 row — no FK cascade). `CustomerId` 10, `SubmittedAt`, `Purpose` CHAR 1000, `Remarks` STRING (≤ 2000),
  `RequestedAmount` DEC 23,2 + `Currency`, `TenureMonths` INT2 (1–360), `Form` CHAR 20, `StartDateCust` DATS,
  `PenalInterestCust` DEC 10,7, `PushbackStatus` CHAR 30 (`Returned to Customer`, `Resubmitted by Customer`, blank),
  `PushbackRound` INT4, `ResubmittedAt`. Index (`CustomerId`, `SubmittedAt`).
- **T051 Origin collateral line**: key + `LineNo` NUMC 3; max 100 lines. Schema is the **portal form's** (LAS stores
  it opaquely, `portal-loan-applications.mjs:77-79`, ≤ 50,000 JSON chars; the maker re-keys real T003 lines):
  `ProductType` CHAR 10 (collateral type, required), `SecurityId` CHAR 120 (LAS collateral-master id, required,
  unique per application), `Quantity` DEC 16,3 (> 0, ≤ 10^12, up to 3 decimals) — source
  `backend/portal/api/customer/loan_applications.py` `_lines`. Display only for LAS. Separate LAS bug: each T003
  `LineNum` is pushed twice (`loan-sanction.mjs:198-205`) — fix before migrating.
- **T052 Pushback round**: key + `Round`. `ReturnedAt`, `ReturnedByUser`, `ReturnedByRole` 10, `Remarks` CHAR 1000,
  `PortalReply` 10 (`pushed`/`duplicate`), `ResubmittedAt`.
- **T053 Pushback item**: key + `Round` + `ItemNo`. `FieldKey` CHAR 20 (six values), `Label` CHAR 40, `Remark` CHAR 300.
  Unique (`Round`, `FieldKey`).
- History → T030 `LOAN_APP`.

### 6.5 T054–T056 Refund request (LAS NEW-E-4/5/7; replaces portal `customer_refund`)

- **T054 Refund request**: key `RefundReqId` CHAR 11 (`RF-…`, number range). `CompanyCode`, `AsOf` DATS,
  `BusinessPartner`, `CustomerId`, `CustomerName` 200, `Amount` DEC 23,2 + `Currency` (INR), `Status` CHAR 12
  (`Requested`, `Pending`, `Approving`, `Approved`, `Rejected`, `Declined`), `Source` (`maker`/`customer`), `Note` CHAR
  500, requested/forwarded/declined/rejected/claimed/approved user+at, `Remarks` STRING (≥ 10 chars on reject),
  `LastError` CHAR 300, `Done` ABAP_BOOLEAN, `ResultRefunded` DEC 23,2, `ResultMessage` CHAR 255, `Emailed`,
  `EmailTo` CHAR 241, `ApprovedAt` TIMESTAMPL, `RefundDate` DATS.
- **T055 Refund line**: key + `LineNo`. `ReceiptCompanyCode`, `ReceiptSrNo` (T007 key), `ReceiptDate`, `SanctionNo`,
  `DisbursementNo`, `UtrNo` 22, `ReceiptAmount`, `KeptForDues`, `RefundAmount` (all DEC 23,2 rupees), `Done`
  ABAP_BOOLEAN (replaces `doneReceipts`). Unique open claim per receipt across open requests (enforce).
- **T056 Refund FI document**: key + `Seq`. `FiDocumentNo` CHAR 10, `FiscalYear` NUMC 4.
- Edge cases from the LAS survey: the finish step **trusts the client's `ok` flag** — the behaviour must verify the SAP
  refund posting before setting `Approved`; two checkers can claim the same refund — the `claim` action must be
  ETag-guarded; approved rows must be kept (PDFs are rebuilt from them).

---

## 7. Monitoring tables (LAS NEW-G; detail in `appendix-las/monitoring.md` §1, §10)

| Table | Holds | Key | Main fields |
|---|---|---|---|
| T060 | Shortfall event | `CompanyCode` + `EventId` CHAR 30 | LoanKey, SrNo, SanctionNo, CustomerNo, CustomerName, OpenedOn/At, OpenedRunId, Status (CHAR 20), Initial/LastNotifiedAt, LastNotifiedOn, NotifiedShortfall, Shortfall, Outstanding, OutstandingPrincipal, CurrentValue, EligibleValue (DEC 23,2), ValuationDate, MonitoringDate, LastRunId, PledgingStatus, Failure STRING, ResolvedAt/On, Resolution, RecipientEmail, RecipientSource, RecipientCheckedAt, EmailIssue. Index (CompanyCode, SrNo, ResolvedAt) — one open event per loan. |
| T061 | Event line | EventId + LineNo | Security, Name, Isin 12, Quantity, Price, PriceTime, PriceDate, LtvPercent, LtvSource, Value, Eligible |
| T062 | Event notice | EventId + NoticeId CHAR 8 | Type, Recipient, AttemptAt, MonitoringDate, RunId, Shortfall, Status, MessageId, Reason, Error, PortalResult |
| T063 | Event history | EventId + Seq | RunId, Date, At, Complete, money fields (nullable), Change, ValuationDate, Failure, Note |
| T064 | Event drawdown | EventId + Seq | SrNo, Deal, Status |
| T065 | Collateral run | RunId | DateKey, Trigger, RunByUser, StartedAt, FinishedAt, Status, EmailsEnabled, counts |
| T066 | Run result / error | RunId + Seq | ItemKind (`RESULT`/`ERROR`), LoanKey, SrNo, SanctionNo, CustomerNo, Outcome, EventId, Outstanding, EligibleValue, Shortfall, NoticeType, NoticeStatus, Error/Text |
| T067 | EOD day | DateKey | Status, RunId, CapturedAt, Reason, Errors STRING |
| T068 | EOD facility snapshot | DateKey + FacilityKey | FacilityId, SanctionNo, CompanyCode, SrNo, CustomerNo, CustomerName, ApplicationId, SanctionAmount, Outstanding, UpdatedMaxLoan, CurrentLtv, Complete, Reason |
| T069 | Snapshot line | DateKey + FacilityKey + Seq | ClassId, Isin, Quantity, Price, Ltv, MaxLoan, PriceDate, ValuedAt |
| T070 | Limit alert | AlertId | Kind (`EOD`/`SAME_DAY`), FacilityKey …, ConsecutiveDays, WindowStart/End, RaisedOn/At, RunId, RaisedByUser, Status, BreachKey, ValueSource. Indexes (FacilityKey, WindowStart), (Kind, FacilityKey, RaisedOn), (Status) |
| T071 | Alert window day | AlertId + Seq | Date, SanctionAmount, Outstanding, UpdatedMaxLoan, CurrentLtv |
| T072 | Alert attempt | AlertId + AttemptId | At, Date, RunId, Recipient, Status, MessageId, Reason, Error, PortalResult |
| T073 | Limit run | RunId | Date, Trigger, RunByUser, StartedAt, FinishedAt, Captured, Status |
| T074 | Limit run item | RunId + ItemKind + Seq | FacilityKey, FacilityId, amounts, Due, Reason, AlertId, Raised, Error, Status, Recipient |

Monitor audit (NEW-G-8) → T030 `MONITOR`. Run lock (NEW-G-17) → enqueue object `EZ_FS_LAS_RUN` (§10), not a table.
Config (NEW-G-18) → T039. The 60 s live cache is removed. Write the attempt row **before** sending (status `Sending`)
so a crash between send and save is detectable. Retention ● Q16 (limit runs silently capped at 200 today).

---

## 8. User preference tables (LAS NEW-H)

- **T076 Table layout**: key `Username` CHAR 12 + `TableId` CHAR 300 (● confirm 300 fits a key; else hash to 64 and
  keep the raw id in a field). `Selected` CHAR 40, `ChangedAt`.
- **T077 Table layout item**: key + `ItemNo` NUMC 3 (≤ 100). `Name` CHAR 40, `Description` CHAR 60, `IsDefault`,
  `LayoutJson` STRING, `ClientChangedOn` CHAR 30. Name unique per (Username, TableId) — enforce in behaviour.
- **T078 User preference**: key `Username` CHAR 12 + `PrefKey` CHAR 40. `PrefValue` CHAR 255, `ChangedAt`.
  `Username = '*'` holds the standard layout (`std.density`, `std.unit`, `std.pageSize` 1–500) — replaces NEW-H-3.
  Theme and report rail: ● Q17 drop (use OS preference / default open) or store here.
- All `localStorage` keys in LAS (`TableLayouts.jsx`, `ReportsPage.jsx`, `App.jsx`) are removed.

---

## 9. Invoices — retired (decision: Om, 2026-11-25)

The invoice feature is not part of this application, so **no invoice tables are created** (T080–T085 are dropped).
Remove from the portal: `api/customer/invoices.py`, `invoice_versions.py`, the `customer_home` invoice summary/events,
the bell's invoice readers (`notifications_feed.py` `_invoice_reader`, `_invoice_return_reader`, `invoice_items`),
the dead frontend tree (`InvoiceList`, `ReplaceInvoiceModal`, `InvoiceCompare`, `useInvoiceUploads`,
`useInvoiceVersions`, `api/invoices.js`, `invoiceFields`, `invoiceDetailViews`, `invoicePdf`, `invoiceStatus`), the
Home "invoices need correction" card, and the Support copy about replacing invoices. The live `/invoices` page that
shows **LAS-issued** invoices (T010 via `/vendors/me/loans/invoices`) stays. Communications of type `invoice` (T033)
stay: they are LAS notices, not the retired feature. The MySQL invoice tables are archived, not migrated.

---

## 10. Lock objects, number ranges, domains

### 10.1 Domains

| Domain | Values |
|---|---|
| `ZDO_LAS_PSTAT` (T009 `PortalStatus`) | 00 Draft · 01 Maker Review · 02 Approved · 03 Rejected · 04 Returned · 05 Checker Review · 06 Resubmitted · 07 Agreement Sent · 08 Agreement Signed · 09 Active · 10 Change Request (Maker) · 11 Change Request (Checker). (12 is not created; Closed was cancelled by the user.) |
| `ZDO_LAS_RETSTAT` (T024) | 01 Pending send (legacy) · 02 With customer · 03 Resubmitted · 04 Failed (legacy) · 05 With an internal role · 06 Withdrawn |
| `ZDO_LAS_DOCSTATE` (T017) | U D S H A R X (§3.2) |
| `ZDO_LAS_CRSTAT` (T044/T046) | REQUESTED FORWARDED RETURNED REJECTED APPLIED CANCELLED |
| `ZDO_LAS_OBJTYPE` (T030) | §4.1 |
| `ZDO_LAS_KEYTYPE` (T032) | §4.3 |

### 10.2 `PortalStatus` transitions (enforced in behaviour)

`00→01` submit · `01→05` maker approves · `01→04` / `05→04` return to customer · `05→01` checker returns to maker ·
`05→02` checker approves · `01→03` / `05→03` reject · `04→06` resubmit · `06→` the queue of the role that returned it (01 or 05; TBC, Q25 — the portal today puts every resubmit
in the maker queue) · `04→01` / `04→05` LAS withdraws an open return (T024 `Status 06`) · `02→07` agreement issued (LAS Central event) · `07→08` signed · `08→09` activated
(the portal moves straight from first signature to active today: allow `07→09` too) · `09→10` customer asks for a
change (post-activation) · `01→10` / `05→11` application-level correction (pre-approval, portal T10/T11) ·
`10→11` maker forwards · `10→01` / `11→05` cancel or decline (restore queue) · `10/11→04` reviewer returns to customer
· `10/11→09` applied or rejected (post-activation). Every other transition → 409 with the from/to codes.
● Q3: 06 is a pass-through state today (the portal never stores "resubmitted" separately). Keep 06 or go `04→01`?

Old portal strings → `PortalStatus` (migration and the read-side shim): `registered`→00, `Pending`/`pending`/''→01,
`01`/`sent for approval`→05, `returned`→04, `Rejected`/`Pending Correction`/`Returned to Vendor`→03,
`approved`/`02`→02, `agreement_sent`→07, `agreement_signed`→08, `active`→09, `change_req_maker`→10 (if pre-approval:
also record origin queue 01), `change_req_checker`→11.

### 10.3 Number ranges

| Object | Used for | Format |
|---|---|---|
| `ZFS_LAS20` | T009 RequestID | `CR` + 8 digits ● Q8 |
| `ZFS_LAS21` | T044 change request | `UR` + 9 digits |
| `ZFS_LAS22` | T046 document change | `DC` + 9 digits |
| `ZFS_LAS23` | T049 closure request | `CL-` + 8 digits |
| `ZFS_LAS24` | T054 refund request | `RF-` + 8 digits (LAS generates today; keep format) |
| Existing | ZFS_LAS01/02/03/05/12/13 | unchanged |

### 10.4 Lock objects (enqueue)

`EZ_FS_LAS_CUST` (RequestID) — submit, return, change-request create; `EZ_FS_LAS_VERIF` (Channel, Address) — OTP send;
`EZ_FS_LAS_RUN` (RunType) — monitor runs (replaces `.lock` files; a dead process does not leave a stale row);
`EZ_FS_LAS_REFUND` (RefundReqId) — claim/approve.

---

## 11. DMS

| Use | Category | Doc types |
|---|---|---|
| Customer documents (T017, incl. draft/held) | C67 (existing) | D01–D06 |
| Sanction / agreement documents (T015) | C65 (existing) | D03 dossier, D04 offered, D05 signed |
| Communication attachments (T034) | **new, e.g. C68** ● Q18 | one type, e.g. D01 "Communication PDF" |

Rules: base64 with padding; ≤ 5 MB per file; DMS `Description` ≤ 40; deletion = DMS deletion flag, never physical.

---

## 12. Services

One OData V4 service per bounded area, all authorised for the technical user (`FS_DEV`) only (both apps call SAP directly since 17.3 #8; text below predates it); the portal never calls
SAP (only LAS does). ETag on every entity. Actions as listed per table (state changes are actions, not PATCH of the
status field).

| Service | Entities |
|---|---|
| `ZFS_SD_LASWEB` (extend) | T009 + actions; T041; T044/T045; T046 |
| `ZFS_SD_LASRETURN` (new) | T024/T025 (composition), T086, `LasOpenReturnField` |
| `ZAPI_FS_LAS_WEB_T017_O4` (extend) | T017 |
| `ZFS_SD_LASCOMM` (new) | T033/T034 (composition), T035 |
| `ZFS_SD_LASCORE` (new) | T030 (create/read only), T031, T032, T036–T040 |
| `ZFS_SD_LASAGR` (new) | T047, T048 |
| `ZFS_SD_LASREQ` (new) | T049, T050–T053, T054–T056 |
| `ZFS_SD_LASMON` (new) | T060–T074 |
| `ZFS_SD_LASPREF` (new) | T076–T078 |

Filterability required: T009 `Email`, `Pan`, `BusinessPartner`, `PortalStatus`; T033 `CustomerId`, `SentAt`,
`CommType`, `ApplicationRef`; T030 `ObjType`+`ObjKey`; T031 `Channel`+`Address`+`SentAt`; T017 `RequestID`+`State`.
`$top/$skip` everywhere (lists of 500 today). Long strings: confirm the service accepts 1 MB `STRING` values.

---

## 13. Cross-cutting edge cases

1. **Lock-out.** Every call uses `FS_DEV`; one wrong password storm locks both apps. Callers must never retry 401 (LAS
   already stops after one 401).
2. **Relay dependency.** LAS reaches DS4 through `sap-relay.exe` on a VPN machine unless `SAP_TRANSPORT=server`.
   Every customer click now depends on it.
3. **Latency/load.** The portal polls every 10 s per tab (the bell's "light" poll runs the full communication list).
   With no cache, LAS must coalesce identical concurrent reads (single-flight) and the portal should poll a cheap
   "since" endpoint (`$filter=SentAt gt …`).
4. **Idempotency.** `Idempotency-Key` header on: sign-up, submit, resubmit, upload, change request, refund/closure/
   drawdown/loan application create (portal sends none today; double clicks create two LAS requests). Stored in T032.
5. **Same-LUW writes.** Status change + T030 row + child rows (T041, T024) in one LUW. LAS "SAP POST then local store
   write" sequences (portal store after SAP POST, not reconciled) disappear because both are now SAP writes — make them
   one deep create/action where possible.
6. **Timezones.** All `TIMESTAMPL` UTC. The portal shows IST; LAS mixes. SAP `ZinitOn`/`ZapprOn` timezone ● Q19.
7. **Case.** Status strings, emails and PAN normalised before write (upper PAN, lower email).
8. **Size.** JSON fields ≤ 1 MB (caller error `PAYLOAD_TOO_LARGE`); communication body ≤ 200,000 chars; attachments
   5 MB / 15 MB.
9. **PII (unmasked per owner decision).** T009 (PAN, Aadhaar, bank, demat), T023, T031 `Address`, T033 `SentTo`, T045 values, T030
   `ActorUser`/JSON. Auth restriction and retention ● Q20.
10. **Replays.** Inbound events deduped by T032 `EVENT_IN`; communications by `SourceKey` (LAS must stop using
    `Date.now()` in keys).
11. **Unlocked read-modify-write in LAS stores** (refund, details, sent-to-checker): each becomes a row with ETag; the
    implementation must not reintroduce whole-collection rewrites.
12. **Multiple workers.** The portal's per-process counters (captcha, throttle, OTP attempts, support dedupe) were
    wrong under >1 worker; T032 fixes it only if every check is a single atomic SAP operation.
13. **Outage.** If SAP/LAS is down the portal is down; the browser keeps unsent edits (no server-side fallback store).

---

## 14. Data migration (one-off, run by the owner)

| From | To | Notes |
|---|---|---|
| MySQL `vendor` | T009 | **`Source`**: every migrated row becomes `MIGRATED` regardless of `vendor.source` (user ruling: all customers moved from the portal database are PORTAL origin and pushbacks go to the portal; `MIGRATED` is only a label that derives to PORTAL, with no migration-specific return logic). **`PortalPwdHash` is carried over** (the existing SHA-256 hex) so existing customers can still sign in; upgrade the hash to a KDF on next login. T009 rows LAS created **before `Source` existed** get `Source = MAKER` by a one-off backfill (the portal never wrote to SAP, so no pre-existing row is portal-origin); without the backfill they would default to `SELF_SERVICE` and be treated as PORTAL. New RequestID per row; keep `LegacyVendorId`; map status (§10.2); lower-case email; resolve duplicate emails (keep newest non-rejected; others get `EmailSlot = RequestID`). |
| `audit_log` `key_individuals_saved` (latest per vendor) | T023 | |
| `audit_log` `legal_entity_type_saved` / `demat_details_saved` | T009 | latest values |
| `audit_log` (all) | T030 | `entity_id` → new ids; email in `after_value.by` is PII |
| `vendor_submission` | T041 | |
| `vendor_rejection` / `_item` | T024 / T025 (`EntityType CUSTOMER`, `ReturnedToRole CUSTOMER`, `Status 03`) | **Only resubmitted (closed) rounds are migrated as history. Rounds still open in MySQL are not recreated** (user ruling: dev phase, test data may be lost); a customer in `PortalStatus 04` with no open round is handled by the owner of the load. |
| `vendor_update_request` | T044 / T045 (`Kind PROFILE`) | status names → domain |
| `vendor.correction_fields` | T044 (`Kind CORRECTION`) | |
| `onboarding_document` (content not empty) | DMS + T017 (`State D`/`S`) | sha256 recomputed if missing |
| `document_transfer` | nothing | already in DMS/T017 |
| `document_change_request` | T046 + staged file → DMS/T017 | |
| `customer_notification` / `_attachment` | T033 / DMS + T034 | `comm-<n>` ids change: migrate T035 ids via a mapping |
| `customer_notification_read` | T035 | |
| `customer_refund` | check against T054 (LAS `refund-requests.json` migrated first); add missing approved rows | |
| `phone_verification` | none (short-lived) | |
| `email_groups`, `notification_events*` | T036–T038 | from the enterprise DB |
| `rejection_reason` | none | **not migrated** (user ruling): return reasons are free text |
| LAS `data/*.json` | T047–T078 per §6–8 | see each appendix |
| LAS `data/portal-documents/` | DMS + T017 `State H` | |
| `invoices*` | archive only (feature retired) | Om, 2026-11-25 |

Order: catalogues (T036–T040) → T009 → T023 → T017/DMS → returns/snapshots/change requests → communications → LAS
stores. Freeze writes during cut-over.

---

## 15. Open questions (● blocks object creation)

1. ~~Caching~~ — decided (user): SAP cache table with expiry, T088 (§17.3). Was: Om said "save it on SAP". Follow-up sent: does he want a SAP cache table (key, value, expiry) for the workspace snapshot, pick lists, PAN check, readiness and Central agreements — or only single-flight? Decision 10 (§1) stays "no stored cache" until he answers.
2. ~~Invoices~~ — resolved: retired (Om).
3. Keep `PortalStatus 06 Resubmitted` as a stored state, or go `04→01` directly?
4. ~~T009 lengths~~ — resolved: widen in SAP (Om).
5. Is `CompRegno` the CIN?
6. RM: store the RM's user id (CHAR 10) or the name (widen)?
7. ● Conditional e-mail uniqueness via `EmailSlot` — acceptable, or enforce uniqueness only in behaviour?
8. ● Number ranges and prefixes (closure requests move to `CL-`, agreed with LAS; confirm the rest).
9. Does T004 still have `Status`?
10. Retention for the inbound event ledger (90 days proposed).
11. Retention for read marks and communications (none today).
12. ● E-mail groups / event recipients: Om answered "a customer master table that stores both applications' data" — read as T009 being the single master (already so). Follow-up sent to confirm, and to ask who maintains the groups (LAS admin screen or SM30).
13. ~~Export of the production `rejection_reason` rows~~ — moot: reasons are free text, nothing is exported.
14. Should customers be able to cancel a document change request?
15. ~~Collateral item schema~~ — resolved (portal form: ProductType, SecurityId, Quantity).
16. Monitoring retention (runs, days, alerts).
17. Keep LAS theme/report-rail preferences or drop them?
18. ● New DMS category for communications.
19. Timezone of existing SAP closure timestamps.
20. ~~Masking~~ — resolved: no masking (Om). Still open: read-access restriction (technical user only, recommended) and retention.
21. Free table numbers: is T030–T086 free on DS4?
22. ● **Where is "only flagged fields may change" enforced?** In relay mode LAS's SAP handlers run in the browser
    (`src/local-api/router.js`), so a LAS-side check is client-side and bypassable. Real enforcement needs RAP behaviour
    on every target entity (T001, T004, T007, T009, T014, T019, T021, T054 …) to consult `LasOpenReturnField` on modify.
    Options: (a) RAP validations on each entity (strong, more ABAP work); (b) LAS server-side only, accepting the relay
    gap until `SAP_TRANSPORT=server`; (c) both. **Proposed by LASCO-Re-Architecture: (c)** — SAP enforces by RAP validation,
    LAS and the portal surface the error, the LAS-side check stays as advisory UX. Awaiting the owner's confirmation.
23. ~~Locked fields~~ — decided (user): fields the returned-to role cannot edit are hidden from the reviewer's marking screen and cannot be flagged.
24. ~~`PortalStatus 12 Closed`~~ — cancelled (user): not created.
25. Resubmit goes back to the role that returned the case (`ReturnedFromRole`) rather than always to the maker; the same
    `RequestID` is used across rounds (already true). (`date_of_birth` reason row: moot, reasons are free text.)
29. TBC (LASCO): `ZDE_LAS_STATUS 05 Returned` for T001/T004; status maps of the other entities. **Closed by user rulings:** `MIGRATED` is PORTAL origin (all migrated rows, whatever `vendor.source` was); **and** for a portal customer the checker returns to the MAKER only and only the maker returns to the CUSTOMER (T087 CUSTOMER `TargetByChecker = MAKER`; 5.3d table updated). The backfill of pre-existing LAS-created T009 rows to `MAKER` is **user-confirmed**. Carrying `PortalPwdHash` over as is, with the KDF upgrade at next login, is **user-confirmed**.
26. ~~`Version INT4` on T024~~ — resolved: not needed, the portal sends `If-Match`.
27. ● Prerequisite for the owner: create a **second SAP technical user for LAS's portal writer path** (not a portal-held user; the portal has no SAP client and gets no SAP credentials). Corrects an earlier wording that said the portal needed its own user. Needed for the T025 write-owner split.
28. ~~Migration owner and cutover~~ — decided (user): the agent that runs the migration owns the load; the user verifies by signing in on the portal as some migrated customers. Returns still open in MySQL may be lost (dev phase, test data); open rounds are **not** recreated in T024/T025. The portal keeps its own `restrict_to_open_return` check as defence in depth.

---

## 16. Acceptance checklist (DS4/100)

1. Every table activates; every service binding publishes; `$metadata` shows the ETag on each entity.
2. T009: create → submit → each allowed `PortalStatus` transition succeeds; one forbidden transition returns 409;
   submit increments `SubmissionRound`, writes T041 and T030 in one LUW.
3. Duplicate live e-mail refused; same e-mail after rejection accepted.
4. Two clients PATCH the same T009 row: second gets 412.
5. T017: upload → `D` → `S` → `A`; duplicate sha refused; replace sets `X` + DMS deletion flag.
6. T031: 6th attempt refused; send within 60 s refused; consumed verification cannot be reused.
7. T032: second insert of the same `CAPTCHA_NONCE` / `OTP_PROOF` / `EVENT_IN` fails with a duplicate error.
8. T033: second insert with the same (`CustomerId`, `SourceKey`) returns the first row; attachments land in DMS.
9. T044: approve with stale `OldValue` → 409; checker = maker → refused; demat fields approvable.
10. 100 KB and 1 MB STRING values round-trip on T009 `DraftJson` and T041.
11. Purge job removes expired T031/T032 rows and flags `State U` T017 rows older than 1 h.
12. A wrong-password call is not retried by either app (lock-out guard).

---

## 17. Go/no-go round (2026-11-26) — agent verdicts and changes

| Agent | Stage 1 tables | Stage 2 OData | Stage 3 migration |
|---|---|---|---|
| LASCO-Re-Architecture | concur (fixes 17.1) | concur for new services + additive fields only | **block** until LAS code reads/writes SAP |
| LASCO-UI-Worker | concur | concur after the role fix and `GetOfferedFields` (17.1) | **block** LAS data until LAS reads/writes SAP |
| LASCC-Frontend Worker | concur (additions 17.3) | concur | **block** until 17.3 mappings settled |

**Gate:** no create on DS4 without the user's explicit go-ahead (the 2026-11-24 lift covered only named LAS objects).

### 17.1 Adopted changes
- **No `ZDE_LAS_STATUS 05`.** LAS already uses 04 as "returned" (UI "Correction Required") on T001/T004. T087: SANCTION, DRAWDOWN return → 04, resubmit → 01. Other maps: T007 `Zstatus` 01 pending/02 approved (+rejected, reversed); T014 01 Pending; T019/T021/T054 TBC.
- **Live services: additive changes only** (no key or rename changes): ZFS_SD_LASSANCTION (T001/T003), T015, T004, T018, ZFS_SD_LASWEB (T009), T017, T023, T005, T007, T008, T010, T013, T014, T019/T020, T021/T022, TRM services.
- **T009 `RequestID` via ZFS_LAS20** ships only together with a LAS change (LAS supplies its own id today).
- **T001/T004 `Remark` length**: read from `$metadata` before any widening; LAS cuts to 255.
- **T016** is not live. Fix `loan-sanction.mjs:198-205` (duplicate LineNum push) before migrating T003.
- **Caller role is never taken from a plain `Role` parameter.** SAP cannot derive it: every LAS user reaches SAP as `FS_DEV`. Options: (a) named SAP user per LAS user; (b) **recommended by LASCO-Re-Architecture:** a role assertion signed by the LAS server (HMAC over user, role, EntityType, EntityKey, exp; secret shared only by LAS server and SAP), verified by the guard, which takes user and role from it (also covers `ReturnedByUser`/`ChangedByUser`); (c) advisory only (current interim). Portal-writer path is server-only: always CUSTOMER. ● User decision.
- **New function `GetOfferedFields(EntityType, EntityKey, TargetRole)`** returns FieldKey, FieldLabel, FieldGroup, SortOrder; return-create uses the same code path.
- `ValueShown` is supplied by LAS (what the editor saw). LAS raises its remark cap to 1000 for `OverallRemark`.
- **T009 additions**: `RegistrationNumber` CHAR 50 (separate from CIN), `UdyamRegNo` 20→30, `PwdChangedAt` TIMESTAMPL; LAS route lets the portal set `PortalPwdHash` for its own RequestID only.
- **Migration rules**: lower-case e-mails first; T025 `Remark` = `reason_label` + " - " + remark (if any), cut to 255; `bulk_batch_id` dropped; `rejected_by` → `ReturnedByUser`; migrated T041 rows have empty key individuals/legal entity type (flag `Incomplete`); `loan_application` → none (confirm empty); all sessions invalid after cutover (customers sign in again); captcha nonces → T032.
- **Stage 3 order**: LAS code cut over to SAP → one-shot migration → JSON stores deleted. Never migrate `closure-simulation*.json` or `portal-outbox.json`.
- **Acceptance test**: the portal path cannot write T025 `FieldKey`/`Remark`.

### 17.2 Owners still needed
1. ~~LAS portal-writer path~~ — void: Customer Central calls SAP directly (17.3 #8); LASCC-Backend-Worker owns the portal side.
2. T004 column names for the DRAWDOWN T040 seed (LASCO-Re-Architecture / metadata read).

### 17.3 Decisions (user, 2026-11-26)
1. **SAP writes approved** on DS4 client 100 for every object in this plan.
2. **Package/transport** as in use: `ZFS_LAS_2026` (LAS tables/services), `ZFS_SLC_APP` (closure family), transport `DS4K906954`.
3. **Numbering**: T024 onwards is free on DS4.
4. **RM**: target is the LAS Central user id; interim `Rm` (CHAR 10) holds the RM's first name; mapped later.
5. **Invoices**: Azure blob links and invoice data are **discarded** (no DMS move, no tracking table).
6. **Caching**: SAP cache table **T088 `LasCache`** with expiry (below). E-mail groups (T036–T038) are maintained in SM30; no LAS screen.
7. **Role verification**: single technical user for now (option (c), advisory). The signed role assertion stays a later hardening item.
8. **Architecture change — Customer Central calls SAP directly.** The portal backend (LASCC-Backend-Worker) reads and writes its
   own SAP tables/services itself, with the same single technical user. **Only events are exchanged between LAS Central and
   Customer Central** (T030 event history + outbound event calls); no data proxying through LAS. This supersedes "only LAS
   talks to SAP", the LAS portal-writer path and the `/api/customer-portal/*` proxy routes (17.2 item 1 is void). Data the other
   app owns is read from SAP, never copied.
9. **After migration**: no files, SQLite, MySQL, blob or other external stores. Once tested, all of them are marked for deletion.

**Event contract (only link between the apps, from 17.3 #8; raised by LASCO-Re-Architecture):**
- Deterministic `SourceKey` = `EntityType|EntityKey|RoundNo|Transition`, with no timestamps. LAS `portal-events.mjs` builds it with `Date.now()` today (lines 97, 113, 164, 240), so a retried emit duplicates the event. Fixing that is a LAS task.
- Consumers dedupe on `SourceKey`. T030 gets a unique secondary index on it, and an insert of an existing key is a no-op.
- LAS emits return-created, approved, rejected and withdrawn, keyed by EntityType/EntityKey/RoundNo. LAS consumes customer submitted/resubmitted, closure request, drawdown request and refund request.
- The void LAS routes (`/api/customer-portal/*`, the portal-writer path) and the interim encoded remarks (`src/utils/returnRemarks.js`) are removed in the same code cutover, not before.
- **Advisory under option (c):** with one `FS_DEV` user, SAP cannot tell portal writes from LAS writes on T025. The rule "portal writes only `Fixed`/`Confirmed*`" is therefore advisory, and so is the §17.1 acceptance test, until per-caller identity exists.

**T088 `ZFS_LAS_WEB_T088` / `LasCache`** — key (`CacheKey`).

| Field | Type | Notes |
|---|---|---|
| `CacheKey` | CHAR 120 K | e.g. `WS:<RequestID>`, `PAN:<pan>`, `AGR:<customer>` |
| `CacheScope` | CHAR 30 | WORKSPACE, PICKLIST, PAN, READINESS, AGREEMENT, ROUTE |
| `Payload` | STRING | JSON |
| `CreatedAt`, `ExpiresAt` | TIMESTAMPL | a read with `ExpiresAt` < now is a miss |
| `LocalLastChanged` | TIMESTAMPL | ETag |

Writers upsert; a nightly job (or the reader on miss) deletes expired rows. Holds no source-of-truth data.



### 17.4 Portal backend answers (LASCC-Backend-Worker inventory, 2026-11-26)
- **Event transport:** SAP is the bus. Events are rows in T030 with `SourceKey` (see the 17.3 contract), plus `TargetApp` (LAS | PORTAL).
  - Each consumer polls `T030 $filter=TargetApp eq '<me>' and SeqNo gt <cursor>`.
  - New **T089 `LasEventCursor`** (`Consumer` CHAR 20 K, `LastSeqNo` INT8, `LocalLastChanged`) stores each consumer's position.
  - There is no HTTP between the apps. The HMAC `/integrations/las/events` receiver and `las_central` (X-Integration-Key) go away at cutover.
- **Delivery rules** (from LASCO-Re-Architecture):
  - **At-least-once:** the consumer updates T089 `LastSeqNo` only after it has handled the batch. Handling is idempotent per `SourceKey`.
  - **Overlap re-read (option a):** a `SeqNo` taken from a number range before commit can commit out of order. Each poll therefore re-reads `SeqNo gt LastSeqNo - 50` and drops repeats by `SourceKey`, so a late-committed lower `SeqNo` is not lost.
  - **Query:** `TargetApp eq '<me>' and SeqNo gt :cursor`, `$orderby=SeqNo`, `$top` paging. T030 has a secondary index on (`TargetApp`, `SeqNo`) and a unique index on `SourceKey`.
- **Agreements:** the portal writes T047 (signing evidence) and the T031 AGREEMENT OTP directly, then emits `portal.agreement.signed`. T047/T048 come via `ZFS_SD_LASAGR`.
- **T009:**
  - The draft writes the fields directly on T009; `DraftJson` is not used by the portal.
  - `cin` maps to `CompRegno`, closing Q5.
  - `SapVendor` is dropped; `BusinessPartner` replaces it.
  - `msme_status` and `vendor_type` text maps to codes in one shared mapping module, used by the loader and the client. Unknown legacy types default to 02 Organization and are logged.
  - `PortalPwdHash` is readable by `FS_DEV` through the by-email function.
  - The portal lower-cases the e-mail on every lookup.
- **T044:** add `OriginStatus` CHAR 2, so a cancel restores queue 01 or 05.
- **Returns:** `correct` is a plain PATCH of T009/T017 fields; `ZCL_LAS_RETURN_GUARD` checks it against the open round and sets T025 `Fixed`. Confirming a field unchanged is an action on T025.
- **T017 DMS** (final shape published with Stage 2):
  - Upload: action `UploadContent(FileName, MimeType, ContentBase64)` returns `DocNumber`.
  - Download: function `GetContent(DocNumber)` returns `ContentBase64`, `MimeType` and `FileName`.
  - Maximum size 5,242,880 bytes.
- **Error codes** (beyond §5.3d), tentative until Stage 2:

  | Code | HTTP | Raised for |
  |---|---|---|
  | `DUPLICATE_KEY` | 409 | T032 / Idempotency-Key replay |
  | `EMAIL_TAKEN` | 409 | e-mail already registered |
  | `OTP_INVALID` | 422 | wrong OTP |
  | `OTP_EXPIRED` | 410 | expired OTP |
  | `OTP_LOCKED` | 429 | too many OTP attempts |
  | `FILE_TOO_LARGE` | 413 | upload over the size limit |
  | `UNSUPPORTED_TYPE` | 415 | file type not accepted |
  | `CR_OPEN` | 409 | a change request is already open |
  | `STALE_VERSION` | 409 | stale ETag (412 from SAP) |

- **Bell polling:** a cheap `T033 SentAt gt` query, with the counter in T088.
- **Static JSON** (`document_requirements.json`, `verification_endpoints.json`) is code-shipped config and stays in the repo.

## 18. Stage 1 executed on DS4/100 (2026-11-26)

All objects are in package `ZFS_LAS_2026` on transport `DS4K906954` and are **active**.

**New tables (49):** T024, T025, T030–T041, T044–T056, T060–T074, T076–T078, T086–T089, all named `ZFS_LAS_WEB_Txxx`.

**Changed tables (additive; dependent RAP objects re-activated with no errors):**

| Table | Change |
|---|---|
| T009 | **New:** `portal_status`, `source`, `portal_pwd_hash` (128), `pwd_changed_at`, `title`, `contact_name`, `district`, `date_of_birth`, `registration_number` (50), `submission_round`, `registered_at`, `submitted_at`, `returned_at`, `email_verified_at`, `phone_verified_at`, `is_draft`, `legacy_vendor_id`, `email_slot`, `draft_json` |
| T009 | **Widened:** `udyam_reg_no` 30, `client_address` 255, `state_name` 100, `city` 100, `bank_name` 200, `branch` 200 |
| T009 | **Not added:** `SapVendor` (dropped, §17.4) |
| T017 | `state`, `round_no`, `original_name`, `sha256`, `uploaded_at`, `uploaded_by_user`, `source`, `replaced_by`, `supersedes_doc_number`. `holder` and `doc_type_id` already existed. |
| T001 | `sent_to_checker_by`, `sent_to_checker_at`, `portal_customer_id`. `remark` and `sanc_stage` already existed. |
| T004 | `portal_customer_id`, `portal_stage`, `portal_round`, `portal_submitted_at`, `drawdown_product_key`. `status` exists, which closes Q9. |
| T021 | `zcust_req_id` CHAR 11 |
| T022 | none: `local_last_changed_at` already exists |

**Deviations from the plan text (for Stage 2 authors):**
- **Types:** built-in ABAP types and snake_case names, as on T001–T023. There are no `ZDO_*` domains; status value lists are enforced in behaviour validations.
- **Renamed fields (reserved or ambiguous words):**

  | Plan name | Table name |
  |---|---|
  | `At` | `event_at` |
  | `Round` | `round_no` |
  | `Seq` (T030 per-object) | `obj_seq` |
  | `Label` | `field_label` |
  | `Value` (T061) | `line_value` |
  | `Error` | `error_text` |
  | `Trigger` | `run_trigger` |
  | `Date` | `run_date` / `window_date` / `attempt_date` |
  | `StatusOnResubmitToMaker` / `…ToChecker` | `status_on_resub_maker` / `…checker` |

- **T030:** adds `seq_no` (INT8, global event-bus order), `source_key` (160) and `target_app` (10).
- **T033:** `summary` and `sent_to` are STRING, to keep the row width safe.
- **Other additions:** T034 gets `purpose`; T041 gets `incomplete`; T065 counts are separate `cnt_*` columns; T063 gets `has_money` (orphan rows have no money).
- **T076/T077:** the key is `table_id_hash` CHAR 64; the raw `table_id` (300) is a normal field.
- **T052/T053** (loan-origin pushback) were created as planned. They overlap with the generic T024/T025 (EntityType `LOAN_APP`); LAS to confirm whether they are still needed.

**Indexes, number ranges and lock objects (created 2026-11-26 by the one-off generator class `ZCL_FS_LAS_NODB_GEN`, run via ADT classrun):**

- **Secondary indexes, 24, all active:**

  | Table | Indexes |
  |---|---|
  | T030 | Z01 **unique** `source_key`, Z02 (`target_app`, `seq_no`), Z03 (`obj_type`, `obj_key`, `obj_seq`) |
  | T009 | Z01 (`email`, `email_slot`), **not unique yet**; Z02 `pan`; Z03 `portal_status`; Z04 `legacy_vendor_id`; Z05 `business_partner` |
  | T017 | Z01 (`request_id`, `sha256`), Z02 slot |
  | T025 | Z01 **unique** (entity, round, `field_key`) |
  | T031 | Z01 (`channel`, `address`, `sent_at`) |
  | T033 | Z01 **unique** (`customer_id`, `source_key`), Z02 (`customer_id`, `sent_at`) |
  | T044, T047, T049, T050, T054, T060, T086 | Z01 |
  | T070 | Z01–Z03 |

  - Indexes travel with their tables (every table is on task DS4K906955 as R3TR TABL).
  - **Rules that follow:** `source_key` is required on every T030 row (non-bus history rows use the event UUID). T009 Z01 becomes unique once the migration fills `email_slot` (`ACTIVE`, or the RequestID for rejected rows).
- **Number ranges `ZFS_LAS20`–`ZFS_LAS25`, interval 01 each:**

  | Object | Domain | Range | Used for |
  |---|---|---|---|
  | `ZFS_LAS20` | NUMC8 | 1–99,999,999 | CR |
  | `ZFS_LAS21` | NUMC09 | | UR |
  | `ZFS_LAS22` | NUMC09 | | DC |
  | `ZFS_LAS23` | NUMC8 | | CL- |
  | `ZFS_LAS24` | NUMC8 | | RF- |
  | `ZFS_LAS25` | NUMC16 | | T030 `seq_no` |

  All six are recorded on task DS4K906955. Prefixes are added in code.
- **Lock objects, 4, all active:**

  | Lock object | Table | Lock arguments |
  |---|---|---|
  | `EZ_FS_LAS_CUST` | T009 | `request_id` |
  | `EZ_FS_LAS_REFUND` | T054 | `refund_req_id` |
  | `EZ_FS_LAS_OTP` | T090 | (`lock_type`, `lock_key`) |
  | `EZ_FS_LAS_MRUN` | T090 | (`lock_type`, `lock_key`) |

  - **Renames:** these replace the plan's `EZ_FS_LAS_VERIF` and `EZ_FS_LAS_RUN`.
  - **New table T090** `LasLockAnchor` (`lock_type` CHAR 20, `lock_key` CHAR 100) exists because T032's key (151 characters) exceeds SAP's 150-character lock-argument limit.
  - **OTP send:** lock (`OTP`, sha256(channel:address)).
  - **Monitor run:** lock (`RUN`, `<run type>`).
- **Open issues:**
  1. The four lock objects are **not on the transport**. The CTS function modules (`TR_APPEND_TO_COMM_OBJS_KEYS`, `RS_CORR_INSERT`) raise CX_SY_DYN_CALL_ILLEGAL_TYPE when called from ADT classrun. Add them to DS4K906954 in SE11/SE03.
  2. The abandoned first attempts `EZ_FS_LAS_VERIF` / `EZ_FS_LAS_RUN` (built on T032, never activated) **are listed on task DS4K906955** and still have TADIR entries and DD25L version `L`.
     - Delete them in SE11.
     - Remove them from the task before releasing it.
  3. `ZCL_FS_LAS_NODB_GEN` is a one-off utility; delete it once the transport is checked.
- **DCL** access controls are Stage 2, with the CDS views.

## 19. Stage 2 executed on DS4/100 (2026-11-26): OData V4 services

**How the objects were built:**
- Generated by `ZCL_FS_LAS_ODATA_GEN` (XCO; package ZFS_LAS_2026; transport DS4K906954).
- Bindings by `ZCL_FS_LAS_SRVB_GEN`.
- Smoke test `ZCL_FS_LAS_ODATA_TEST` uses the local OData V4 client proxy.

**Per table** (50 tables): one root view entity `ZFS_R_<Entity>` and one managed behaviour definition (same name).
- Create/update/delete, except T030 `LasEvent` and T086 `LasFieldChange`, which are create-only.
- Lock master; key fields read-only on update; table mapping `corresponding`.
- Where the table has `local_last_changed_at`: ETag master, filled automatically by SAP.
- **Property names = table column names (snake_case)**, e.g. `cache_key`, `local_last_changed_at`.
- No business actions yet (submit, return, resubmit, guard). The ZCL_LAS_RETURN_GUARD logic is a follow-up (Stage 2b).

**Services** (OData V4 Web API, version 0001, all published). URL pattern:
`/sap/opu/odata4/sap/<binding>/srvd_a2x/sap/<service definition>/0001/`

| Binding | Service definition | Entity sets |
|---|---|---|
| `zfs_sb_lasreturn_o4` | `zfs_sd_lasreturn` | LasReturn, LasReturnItem, LasFieldChange, LasReturnEntity, LasReturnField |
| `zfs_sb_lascore_o4` | `zfs_sd_lascore` | LasEvent, LasVerification, LasEphemeralKey, LasEmailGroup, LasEmailGroupMember, LasEventRecipient, LasConfig, LasCache, LasEventCursor |
| `zfs_sb_lascomm_o4` | `zfs_sd_lascomm` | LasCommunication, LasCommAttachment, LasCommRead |
| `zfs_sb_lasonb_o4` | `zfs_sd_lasonb` | LasSubmission, LasChangeRequest, LasChangeRequestValue, LasDocChangeRequest (a new service instead of extending ZFS_SD_LASWEB, which leaves the live service untouched) |
| `zfs_sb_lasagr_o4` | `zfs_sd_lasagr` | LasAgreementSigning, LasAgreementRenewal |
| `zfs_sb_lasreq_o4` | `zfs_sd_lasreq` | LasClosureRequest, LasLoanOrigin, LasLoanOriginLine, LasPushbackRound, LasPushbackItem, LasRefundRequest, LasRefundLine, LasRefundFiDoc |
| `zfs_sb_lasmon_o4` | `zfs_sd_lasmon` | 15 monitoring entities (LasShortfall*, LasColl*, LasEod*, LasLimit*) |
| `zfs_sb_laspref_o4` | `zfs_sd_laspref` | LasTableLayout, LasTableLayoutItem, LasUserPref |

**Smoke test result (2026-11-26):**

| Test on LasCache | Result |
|---|---|
| Create | OK; ETag set by SAP |
| Read by key | OK |
| PATCH without If-Match | **refused** (ETag enforced) |
| PATCH with If-Match | OK; new ETag |
| Delete | OK |

`$top=1` reads on one entity set of every service: all OK.

**Not done yet:**
1. Extending the existing T009 (`ZFS_R_LASWEBTP`/`ZFS_C_LASWEBTP`) and T017 services with the new Stage 1 columns.
2. Business actions, plus the return guard and its validations.
3. DCL access control.
4. T017 DMS UploadContent/GetContent.
5. Deleting the one-off generator/test classes after review.

### 19.x T009/T017 service extension (executed 2026-11-26)
- **T009** (`ZFS_R_LASWEBTP`, `ZFS_C_LASWEBTP`, mapping in the behaviour): added `PortalStatus, Source, PortalPwdHash, PwdChangedAt, Title, ContactName, District, DateOfBirth, RegistrationNumber, SubmissionRound, RegisteredAt, SubmittedAt, ReturnedAt, EmailVerifiedAt, PhoneVerifiedAt, IsDraft, LegacyVendorId, EmailSlot, DraftJson`. Additive only; existing field names unchanged. Service `ZFS_SD_LASWEB` (entity `LasWebTP`) picks them up through the projection. Changes sit on transport **DS4K907209** (the object was already locked there by FS_DEV), not DS4K906954.
- **T017** (`ZR_FS_LAS_WEB_T017`, behaviour mapping): added `State, RoundNo, OriginalName, Sha256, UploadedAt, UploadedByUser, Source, ReplacedBy, SupersedesDocNumber`. T017 had **no OData service**, so `ZFS_SD_LASDOC` (entity `LasCustomerDocument`) and V4 binding `ZFS_SB_LASDOC_O4` were created and published (DS4K906954).
- **Test (ZCL_FS_LAS_ODATA_TEST):** T009 read with the new fields OK; T017 create/read/delete with the new fields OK, values persisted in the table. Note `State` is CHAR 1 (a longer value is cut to its first character), and the entity property names are CamelCase (`OriginalName`, `RoundNo`), so clients must send those names.

### Stage 3 executed (partial, 2026-11-26)
- Loaded through one-off classes `ZCL_FS_LAS_MIG_01` (T036 4, T037 5, T038 21 rows), `ZCL_FS_LAS_MIG_02` (T009 backfill: 29 existing rows set to `Source = MAKER`), `ZCL_FS_LAS_MIG_03` (T009: 103 portal vendors loaded as `MIGRATED`, RequestID `CR00000001`..`CR00000103` from `ZFS_LAS20` in ascending `vendor_id` order). The classes are to be deleted later.
- Not yet loaded: T023, T041, T024/T025, T044/T045, T033/T035, T054, T030 (SAP became unreachable mid-run). T039/T040 seeds, DMS documents and LAS JSON stores are pending.
- Update (same day): also loaded T023 (3 rows added; the table held 2 LAS rows already, 5 in total), T024 17, T025 27, T041 35, T044 15, T045 22, T054 5, T033 119, T035 100 through `ZCL_FS_LAS_MIG_04`. T034 (79 attachment metadata rows) and T030 (1349 audit rows) are still to load; T034/T030 hold 0 rows. `ZCL_FS_LAS_MIG_04` has been used for these loads and is to be deleted later.
- Update 2: T034 loaded (79 rows). T030 partly loaded (58 of 1349 rows, the first 58 non-invoice audit rows by id); the rest is pending. The portal MySQL is live: it now holds more notifications (141), attachments (95) and audit rows (1389) than the snapshot loaded (119 / 79 / 1349), so those later rows are not migrated.

### Ruling 2026-11-27: one pushback table set
All pushback and return data of every process (customer onboarding, loan origin, drawdown, closure, refund, change requests) lives in one table set, T024 (`LasReturn`) and T025 (`LasReturnItem`), told apart by `EntityType` + `EntityKey`. Loan origin uses `EntityType LOAN_APP`, `EntityKey <company_code>/<sr_no>`. T052 (`LasPushbackRound`) and T053 (`LasPushbackItem`) are not used and are marked for deletion; T050 keeps `PushbackStatus` and `PushbackRound` only as a summary.
