# Schema report: loan-origin (prefix NEW-D)

Repo: `C:/Users/FSL153 Rakshit/Projects/Loans-Against-Securities` (read-only). Paths below are relative to `server/` unless they start with `src/`, `config/` or `docs/`.

Scope files: `workspace/portal-loan-origin-store.mjs`, `integrations/portal-loan-applications.mjs`, `integrations/portal-loan-pushback.mjs`, `services/portal-loan-pushback-rules.mjs`, `integrations/sent-to-checker-store.mjs`, `services/sent-to-checker.mjs`, and the T001 fields in `integrations/sap/loan-sanction.mjs`.

---

## 0. Stores in scope and where they live today

| Store | Today | Written by | Read by |
|---|---|---|---|
| S1 Portal loan origin | `data/portal-loan-origin.json` (`PORTAL_LOAN_ORIGIN_STORE` overrides), `{version:1, origins:{"<companyCode>-<SrNo>": origin}}` | `recordOrigin` (`workspace/portal-loan-origin-store.mjs:58`) | `readOrigins` (`:26`) |
| S2 Sent-to-checker | `data/sent-to-checker.json` (`SENT_TO_CHECKER_STORE` overrides), `{"<companyCode>/<SrNo>": {by, at}}` | `writeSentId` (`integrations/sent-to-checker-store.mjs:53`) via `markSentToChecker` | `readSentIds` (`:48`) via `sentToCheckerIds` |
| S3 SAP T001 row (the application) | `ZFS_LAS_WEB_T001`, service `lasSanction` (`config/sap-services.json:42-54`) | `createLasSanction`, `patchLasSanction` (`integrations/sap/loan-sanction.mjs:194,269`) | `readRow` (`integrations/portal-loan-applications.mjs:95`) |
| S4 SAP T003 lines | `ZFS_LAS_WEB_T003` (child of S3), adjacent, only the parts the portal reads | `loan-sanction.mjs:194-221` | `collateralLineOf` (`:421`) |

Both JSON stores are files under `data/`, which is gitignored (`.gitignore`). AGENTS.md says all data storage must be on SAP, so both S1 and S2 are non-compliant today and are what this schema must absorb.

Process-local state (not a store, but it guards writes): `inFlight` Sets at `portal-loan-applications.mjs:155`, `portal-loan-pushback.mjs:106`, `loan-sanction.mjs:457`.

---

## 1. S1: Portal loan origin (origin record, one per SAP application)

Key: `originKey(companyCode, srNo)` = `"<companyCode>-<SrNo>"`, trimmed (`portal-loan-origin-store.mjs:22`). Map key only; the value carries no id. Pushback helpers convert `/` <-> `-` (`portal-loan-pushback.mjs:59-60`).

### 1.1 Origin fields

| Field | JS type | Max / rule | Required | Default | Written at |
|---|---|---|---|---|---|
| `portalId` | string, `^\d{1,10}$` | 10 digits | yes (portal path) | none | `checkedApplication` `portal-loan-applications.mjs:56-57`; origin `:190` |
| `submittedAt` | ISO string | `new Date().toISOString()` | yes | now | `:191` |
| `purpose` | string | 1000 chars (trimmed) | no | `""` | `words("purpose",...)` `:75`; `:192` |
| `collateral` | array of objects, shape not validated | <=100 items and JSON <= 50000 chars (`:79`) | no | `[]` | `:77-79`; `:193` |
| `remarks` | string | 2000 chars (trimmed) | no | `""` | `:76`; `:194` |
| `requestedAmount` | number (JSON float) | >0, <=1e13, <=2 decimals (`:58-61`) | yes | none | `:195` |
| `tenureMonths` | integer or null | 1..360 (`:64-66`) | no | null | `:196` |
| `pushback` | object (see 1.3) | | no | absent | `portal-loan-pushback.mjs:151-163` |
| `resubmittedAt` | ISO string | | only after resubmit | absent | `portal-loan-pushback.mjs:209` |
| `purpose`, `collateral`, `remarks`, `requestedAmount`, `tenureMonths` | overwritten on resubmit | same validation | | | `portal-loan-pushback.mjs:204-208` |

Fields written by the other portal path (`integrations/portal-las-forms.mjs:211-222`, not in the store's documented shape at `portal-loan-origin-store.mjs:9-10`): `form` ("las-proposal"), `startDate` (text, unvalidated), `penalInterest` (`b.penalCharges`, unvalidated), `collateral: []`, `remarks: ""`, `tenureMonths: null`, `requestedAmount: Number(b.requested) || null`. These extra keys are not read by `appOf` (except `lines`, see below).

`lines` is read at `portal-loan-applications.mjs:137` (`origin.lines ?? []`). No writer in the scope sets `origin.lines`; it is always `[]` today. Flag as dead or unverified.

Read-only shaping (`appOf`, `portal-loan-applications.mjs:114-152`): `requestedAmount` falls back to `row.RequestedAmount`, `sanctionedAmount` = `row.RequestedAmount` (T001). The customer's ask and SAP's limit are therefore both kept (duplication, see 8).

### 1.2 Uniqueness, lookups, secondary indexes

- Primary key: `"<companyCode>-<SrNo>"` (unique by SAP number range `ZFS_LAS01`).
- Lookups:
  - `ownApplications(portalId)` scans ALL origins and filters `portalId` in memory (`portal-loan-applications.mjs:104-105`). Index needed: `portalId`.
  - `listPortalLoanApplications` also scans all origins for existence (`:213`).
  - `portalLoanOrigins()` returns the whole map for LAS's own screens (`:236-237`, called from `portal.controller.mjs:187`).
  - `originKeyOf` / `readOrigins()[key]` point lookup (`portal-loan-pushback.mjs:115,183,234`).
- Sort: `submittedAt` desc, then key desc (`portal-loan-applications.mjs:110`). Index needed: `(portalId, submittedAt)`.
- "Open" check: one open application per portal id (Status 01 or 04). Done by reading SAP rows via `ownApplications` (`portal-loan-applications.mjs:168`, `portal-las-forms.mjs:187`), not by the origin store. Index on `portalId` plus SAP Status join.

### 1.3 Nested: `origin.pushback` (child table candidate)

Built at `portal-loan-pushback.mjs:151-161` (pushback), `:202-216` (resubmit).

| Field | Type | Limit | Source |
|---|---|---|---|
| `status` | enum: `"Returned to Customer"` / `"Resubmitted by Customer"` | | `services/portal-loan-pushback-rules.mjs:23` |
| `round` | int, starts at 1, +1 per pushback | | `:128` |
| `returnedAt` | ISO string | | `:129` |
| `returnedBy` | username (LAS user) | | `:155` |
| `returnedByRole` | enum: maker, checker, admin (per `permissions.proposalAdvance`, `services/permissions.mjs:29`) | | `:156` |
| `remarks` | string | min 10, max 1000 chars (`PUSHBACK_MIN/MAX`, rules `:18-19`) | `checkedPushback` `:67-69` |
| `items` | array of `{field_key, label, remark?}` | max 6 (one per `PUSHBACK_FIELDS`, `:71`), no duplicates (`:76`) | `checkedPushback` `:70-81` |
| `items[].field_key` | enum: requestedAmount, tenureMonths, startDate, purpose, collateral, remarks | rules `:10-17` | |
| `items[].label` | string, fixed per key | | rules |
| `items[].remark` | string | max 300 (`PUSHBACK_ITEM_MAX`, rules `:20`) | `:79` |
| `portalReply` | enum: "pushed" / "duplicate" / "" (only the first two are stored) | | `:138` |
| `history[]` | array, appended on each pushback | no cap | `:160`, resubmit `:214` |
| `history[].at`, `by`, `role`, `action`, `round`, `remarks`, `items`, `portalReply` | see `:160` | action "Returned to customer" | |
| history entry on resubmit | `{at, by:"customer portal", action:"Corrected and resubmitted by customer", round}` | | `:214` |
| `resubmittedAt` | on the pushback object | | `:213` |
| `returnedAt`/`remarks`/`items` | shown to the portal only while `Returned to Customer` (`portal-loan-applications.mjs:150`) | | |

Pushback notice (not stored in LAS, sent to the portal): `pushbackNotice` (`portal-loan-pushback.mjs:87-104`). `source_key = portalSourceKey("sanction:<key>:returned-to-customer:r<round>")`. Summary sliced to 1000 (`:89`), `pushback.round`, `items`, `sent_at` = `at`, `sent_by` = username.

### 1.4 Status / enums / transitions (pushback and resubmit only, this scope)

- SAP T001 Status drives the pushback gate: pushback allowed only when Status is `01` or `04` (`portal-loan-pushback.mjs:124`), and the row must not be decided (02, 03).
- `01` Pending: create; resubmit sets back to 01 (`:194`).
- `04` Reversed: pushback sets it (`:146`).
- Origin pushback state machine:
  - none -> `Returned to Customer` (pushback, `:117-118` refuses if already returned)
  - `Returned to Customer` -> `Resubmitted by Customer` (resubmit, `:185` requires Returned)
  - `Resubmitted by Customer` -> `Returned to Customer` again (pushback allowed, round +1; `previous` spread at `:129,:211`)
- While `Returned to Customer`, LAS's maker/checker moves are refused: `assertNotWithCustomer` for `proposalAdvance|proposalReject|proposalReverse|proposalResubmit` (`:225-236`; `command.controller.mjs:201`).
- `statusText` on the portal: "Returned to Customer" while held (`portal-loan-applications.mjs:120-125`).

### 1.5 Lifecycle

- Create: `createPortalLoanApplication` (`:160-209`): SAP row first (`createLasSanction`), then origin via `recordOrigin` (`:199`). If origin write fails, it logs `PORTAL_LOAN_ORIGIN_NOT_SAVED` and the application exists in SAP without origin (`:200-203`). Not retried, not reconciled.
- Update: only by pushback (`pushback`) and resubmit (`resubmit`), both via whole-file `recordOrigin` (read-modify-write of the whole map).
- Delete: none. Origins are never removed. If the maker deletes the SAP row (pre-approval), the origin stays and is hidden by `ownApplications` because `readRow` returns null (`:109`). Orphans accumulate. No TTL. Retention unspecified.
- Replay / idempotency:
  - Pushback: portal's `source_key` fixed per round, so a repeated push returns `duplicate` (`:21`, `:138`). The `round` is computed from the origin before SAP, so a failed record leaves round N-1 and the retry produces the same round N (`:128`).
  - Resubmit: not idempotent in the origin record. `history` gets a second entry on repeat; a repeat is refused only once the first has run `recordOrigin` (`:185`).
  - Create: not idempotent. Each call creates a new SAP row. Only the `inFlight` guard (`:155,162`) and the "open" check (`:168-169`) protect it.
- Concurrency:
  - `recordOrigin` takes a lock file `<file>.lock` (`:36-55`), `wx` create, retried up to 50 x 100 ms, stale after 60 s (`:50`), then 503. Lock is per process-local file path, not across servers.
  - Read-modify-write is done under that lock, but `readOrigins` is called OUTSIDE the lock in the pushback and resubmit paths (`portal-loan-pushback.mjs:115,183`). A concurrent write (e.g. create and pushback) can be lost: the later `recordOrigin` rebuilds the map from a read that may be inside the lock, so the loss only happens if the two calls overlap on the same map. Assess: `recordOrigin` reads inside the lock (`:62`), so no lost update from `recordOrigin` itself. The stale read is only the `origin` passed in (`portal-loan-pushback.mjs:163`, `next` at `:202`), which can overwrite a concurrent change to the same key.
  - Pushback `inFlight` is per key and in-process (`:119-120`). Resubmit has NO in-flight guard (`:181-221`): two concurrent resubmits both pass the `Returned` check, both PATCH SAP, both record.
  - Pushback vs resubmit race: pushback checks `origin.pushback.status === returned` (`:117`) before SAP; a resubmit that completes in between is not seen.
  - Three non-transactional steps in pushback: portal push (`:133`), SAP PATCH (`:146`), origin record (`:163`), then sent-mark clear (`:170`, failure only logged). Each failure leaves a retryable state by design (`:21-26`).
- Temp file write: write to `<file>.<pid>.<ms>.tmp`, fsync, rename with retry on EPERM/EBUSY/EACCES, 5 attempts, 100 ms x attempt (`:58-86`).
- Corrupt file: `readOrigins` throws 500 and leaves the file (`:31`).

### 1.6 Volume and size

- No volume hint in code. Each origin is about 300 bytes plus collateral (up to 50 KB JSON, `:79`), purpose 1 KB, remarks 2 KB, pushback history unbounded. Whole-file rewrite on every write: O(all origins) per write.
- `portalId` / key counts unknown. Unverified.

### 1.7 Proposed SAP target for S1

Not on T001 (T001 has no field for portalId, purpose, remarks, collateral, requested-by-customer, pushback). Propose new tables:

- **NEW-D-1 Portal origin (header)**: key `CompanyCode` (4), `SrNo` (8) (both = T001 key, FK). Fields: `PortalId` (10, numeric string), `SubmittedAt` (timestamp), `Purpose` (1000 -> long text or CHAR 1000), `Remarks` (2000), `RequestedAmountCust` (amount, same currency as T001), `TenureMonths` (int, 1..360), `Form` (char 20, "las-proposal" or blank), `StartDateCust` (date, optional), `PenalInterestCust` (decimal, from portal form; unverified type), `PushbackStatus` (char 30, enum), `PushbackRound` (int), `ResubmittedAt`. Index: `PortalId, SubmittedAt`.
- **NEW-D-2 Portal origin collateral lines (child of NEW-D-1)**: key CompanyCode, SrNo, `LineNo`. Fields as the portal's collateral object (shape unverified; need the portal's schema). Limit 100 lines.
- **NEW-D-3 Pushback round (child of NEW-D-1)**: key CompanyCode, SrNo, `Round`. Fields: `ReturnedAt`, `ReturnedBy`, `ReturnedByRole` (char 10), `Remarks` (1000), `PortalReply` (char 10: pushed/duplicate), `ResubmittedAt`.
- **NEW-D-4 Pushback item (child of NEW-D-3)**: key CompanyCode, SrNo, Round, `ItemNo`. Fields `FieldKey` (char 20, enum of six), `Label` (char 40), `Remark` (300). Unique (round, FieldKey) per the no-duplicates rule (`:76`).
- **NEW-D-5 Pushback history (child of NEW-D-3)**: key CompanyCode, SrNo, `Seq`. Fields `At`, `By`, `Role`, `Action` (char 60), `Round`, `Remarks` (1000), `PortalReply`. Items are denormalised here in the source (`:160`); in SAP they can be a reference to NEW-D-4 or a copy (decision).
- Relationship: origin key is the T001 key. A T001 row may have no origin (maker-created apps, `portal-loan-applications.mjs:113`) and an origin may exist without a row (SAP deleted, `:109`). Decide FK behaviour.

---

## 2. S2: Sent-to-checker record

Key: `id` = `"<companyCode>/<SrNo>"` (slash). Regex in the controller: `^[A-Za-z0-9]{1,10}\/[A-Za-z0-9]{1,20}$` (`server/controllers/sent-to-checker.controller.mjs:17`). The origin store uses `-`. Callers convert: `markSentToChecker(id)` gets `/` from the workspace (`controllers/command.controller.mjs:141` payload `id`), pushback passes `key.replace("-","/")` (`portal-loan-pushback.mjs:170`).

### 2.1 Fields

| Field | JS type | Max / rule | Required | Written at |
|---|---|---|---|---|
| map key `id` | string `companyCode/SrNo` | 10 + 20 chars | yes | `services/sent-to-checker.mjs:35` -> store `write(String(id))` |
| `by` | string (username) | none enforced; `String(by \|\| "")` (`services/sent-to-checker.mjs:35`) | yes (may be "") | `integrations/sent-to-checker-store.mjs:55` |
| `at` | ISO string | server time | yes | `:55` |
| `sent` (request, not stored) | boolean | required (`sent-to-checker.controller.mjs:25`) | | |

No status field. Presence in the map = sent and not yet decided.

### 2.2 Lookups

- `readSentIds` returns `Object.keys` only (`:48-49`). `sap-workspace.mjs:420` uses ids only (`sentToCheckerIds`). `by` and `at` are never read back by the workspace. Full record is never read; the browser calls `GET /api/sent-to-checker` (`src/local-api/router.js:23-24`).
- Lookup by id only (membership). Index: primary key.

### 2.3 Lifecycle

- Create/overwrite: `proposalAdvance` with `approve !== true` (maker sends) (`controllers/command.controller.mjs:127-128,141`), via `POST /api/sent-to-checker` for the browser path (`router.js:25`). Re-sending overwrites `by/at` (`store:55`).
- Delete: `proposalAdvance` with `approve === true`, `proposalReject`, `proposalReverse` (checker decides) (`command.controller.mjs:129`), and pushback `clearSent` (`portal-loan-pushback.mjs:51,170`).
- Gap: `proposalDelete` (maker deletes a pre-approval application) does NOT clear the entry (not in `recordSendOf`). Stale ids persist and are filtered only by the workspace join (unverified: check `sap-workspace.mjs` use of `sent`).
- Retention: none. Entries live until a decision. Ids of deleted SAP rows never expire.
- Replay: `writeSentId(id, by, true)` twice is harmless (overwrite). `false` on an absent id is harmless (`delete`).

### 2.4 Concurrency

- `writeSentId` does read-all, mutate, write-all with NO lock (`sent-to-checker-store.mjs:53-58`). Two maker sends at the same time can lose one (both read the same map, last rename wins). Temp file name uses pid + ms, so two writes in the same ms on the same pid would collide. Unverified in practice.
- `writeSent` retries rename 5 times with no sleep (`:33-44`). On a held file it fails fast, unlike the origin store's 100 ms backoff. Inconsistent.
- `readSent` throws 500 on corrupt JSON (`:18-19`), but `sentToCheckerIds` catches every error and returns `[]` (`services/sent-to-checker.mjs:25-33`). A corrupt file therefore makes the checker's queue look empty, silently. Writes still refuse (writeSent reads first and throws).
- Non-object JSON (array, string) reads as `{}` (`:16-17`) and a later write would replace it.

### 2.5 Volume and size

- One JSON file of `{id: {by, at}}`. Size grows with open sends only. No hint on counts. Unverified.

### 2.6 Proposed SAP target for S2

- **NEW-D-6 Sent to checker**: key `CompanyCode` (4), `SrNo` (8), i.e. the T001 key, or `ApplicationId` (char 30, "companyCode/SrNo") as the single key if SAP must match the workspace id. Fields: `SentBy` (username, char 12 — SAP user length; LAS username length unverified), `SentAt` (timestamp). No status (presence = open). Consider a `SentFlag` char 1 if the table must support a soft-delete for the checker's decision and keep history. Delete on decision (or flag), and also delete on proposalDelete (gap, 2.3).
- Alternatively, collapse into T001 as a new field (`SentToCheckerBy`, `SentToCheckerAt`) on the T001 row. That removes the separate table and the lost-update race, since SAP's row ETag (If-Match) covers it. Decision needed; this is a T001 field, see 3.

---

## 3. S3: T001 fields touched by this scope (`integrations/sap/loan-sanction.mjs`)

Entity `LasSanction` (`loan-sanction.mjs:48`), key `CompanyCode`, `SrNo` (read-only; number range `ZFS_LAS01`). Header comment (`:5-18`) lists the full set. Field types: Edm types inferred from usage.

| SAP field | JS type | Length / precision | Required | Default on create | Written at | Notes |
|---|---|---|---|---|---|---|
| CompanyCode | string | 4 | yes (key) | `portalCompanyCode()` = "9990" (`portal-loan-applications.mjs:37`, `src/utils/companyCode.js:6`), or `PORTAL_LOAN_COMPANY_CODE` | `:119` | key, set on create only |
| SrNo | string | 8 | read-only | SAP | `:229` | key |
| Status | string | 2 (ZDE_LAS_STATUS) | yes | `01` | `:120` (`lasSanctionStatus`, `:57-67`) | enum 01/02/03/04 (`src/utils/lasStatus.js:7`) |
| ProposalDate | date (YYYY-MM-DD) | Edm.Date | no | today (`portal-loan-applications.mjs:171`) | `:125` | |
| CustomerCode | string (BP) | 10, ALPHA | yes | BP from `findSapCustomerForApplication` | `:127` | `alphaIn` |
| CustomerName | string | 255 | no | `partnerOf` (`:84-92`) | `:128` (slice 255) | |
| CustomerType | string | 20 | no | "Individual"/"Organization" or "" | `:129` (slice 20) | |
| PenalInterest | decimal | Decimal(10,7) | no | 18 (`src/utils/penalInterest.js:8`) | `:130` | |
| LoanType | string | 3 | no | "" (portal never sets it) | `:131` | `portal-loan-applications.mjs:146` reads it |
| RequestedAmount | decimal (amount, bound to Currency) | precision unknown | yes | customer's requested | `:132` | Also the sanctioned limit: maker/checker change it; portal reads it as `sanctionedAmount` (`:129`). Duplicated with origin requestedAmount. |
| StartDate | date | Edm.Date | no | customer's startDate | `:133` (only when set) | |
| EndDate | date | Edm.Date | no | `addMonths(startDate, tenureMonths)` | `:134` (only when set) | derived; tenureMonths itself is NOT stored in T001 |
| CollateralType | string | 3 | no | "" | `:135` | always blank |
| Security | string | 13 | no | "" | `:136` | always blank (lines are T003) |
| Quantity | decimal | | no | 0 | `:137` | header always 0 |
| Currency | string | 3 | yes (amounts need it, `:18`) | `p.currency` or INR | `:138` | portal allows INR only (`portal-loan-applications.mjs:63`) |
| CollateralValue | decimal (amount) | | no | 0 | `:139` | header total |
| LtvPct | decimal | Decimal(10,7) | no | 0 | `:140` | header blended LTV |
| MaxLoanAmount | decimal (amount) | | no | 0 | `:141` | header total |
| SanctionNo | string | 13 | no | "" | `:142` | set by checker's approval |
| ProposalDate | see above | | | | | |
| `<RemarksProperty>` | string | slice 255 (`:124`) | no | "" | `:124` | Config says `"Remark"` (`config/sap-services.json:51`). Pushback writes it (`portal-loan-pushback.mjs:146`) and clears it on resubmit (`:195`). Loan-sanction header comment `:89-90` says SAP has no such field: CONTRADICTS config. Verify field exists in $metadata. |
| `<StageProperty>` | string | unknown | no | not on create (`:122`) | `:80` | Config `"SancStage"` (`config/sap-services.json:53`). Portal flow does not write it; checker/agreement flow does. |
| CheckerApprovedBy (STAGE_FIELDS) | string | slice 12 (`:81`) | no | | `:81` | agreement flow; read in `sanction-agreement.mjs` |
| CheckerApprovedOn | date | | no | | `:81` | |
| AgreementSignedOn | date | | no | | `:81` | |
| PledgedOn | date | | no | | `:81` | |
| CreatedBy / CreatedDate / CreatedTime / ChangedBy / ChangedDate / ChangedTime | SAP-set, read-only | | | | `:543,591` (read) | ChangedDate null means never changed (`:508-510`) |
| LocalLastChangedAt | timestamp (ETag source) | | | | | `@odata.etag` in GET body, used for If-Match (`:236-245`) |

Writes into T001 from this scope:
- Create: `buildLasSanctionPayload` with `create:true` (`:117-144`), via `createLasSanctionHeader` (`:223-233`). Date fields only when set.
- Pushback: PATCH `{Status:"04", <Remark>: remarks.slice(0,255)}` (`portal-loan-pushback.mjs:146`).
- Resubmit: PATCH `{Status:"01", <Remark>:"", RequestedAmount, StartDate?, EndDate?}` (`:193-199`).
- Both via `patchLasSanction` (`loan-sanction.mjs:269-277`): GET ETag then PATCH with If-Match. One retry is NOT done on 412 here (unlike `recordSecurityDeal`, `:304-313`). A 412 surfaces as an error.

Reads (T001 fields used by this scope): `Status`, `RequestedAmount`, `Currency`, `StartDate`, `EndDate`, `SanctionNo` (only when approved), `LoanType`, `PenalInterest`, `<Remark>`, `ChangedDate`, `ChangedTime`, `_Collateral` (`portal-loan-applications.mjs:97,130-148`).

Lookups on T001 (for SAP secondary indexes): by `CustomerCode` (portal list needs origin join, not a T001 lookup), by `Status` (open check reads all of the customer's origin rows, `:168`). There is no T001 query in this scope by portal id; the portal id lives only in the origin store (see S1).

Child T003 (adjacent, read by this scope): `LineNum` (key with CompanyCode+SrNo; number range `ZFS_LAS12`), `Security` (class), `Quantity`, `CollateralValue`, `LtvPct`, `MaxLoanAmount`, `Currency` fixed INR, `SanctionNo`, `PurCoCode`, `PurPrdType`, `PurTransaction`. Full table is not in scope, listed for FK only.

### 3.1 Proposed SAP target for S3

- Existing **ZFS_LAS_WEB_T001**: all listed fields exist. Add (if not yet in SAP): `Remark` (char 255, per config; verify) and `SancStage` (verify). `CheckerApprovedBy/On`, `AgreementSignedOn`, `PledgedOn` are used by the agreement flow (`loan-sanction.mjs:76`); confirm they exist. Add `SentToCheckerBy` / `SentToCheckerAt` here if S2 is merged into T001 (see 2.6).
- Add `PortalId` (char 10) to T001 or use NEW-D-1. T001 has no link to the portal customer; currently only S1 has it.
- Add `TenureMonths` (int) only if the tenure must survive without the origin. Today EndDate is the only persisted form.

---

## 4. Edge cases and unverified points

1. **Bug, `loan-sanction.mjs:199-206`**: `createLasSanction` pushes each line's LineNum twice (`lineNos.push(...)` at :201, and again at :203, inside a stray block). `lineNos` ends up 2x the lines in the order `[L1, L1, L2, L2, ...]`. Consumer `server/controllers/pledging.controller.mjs:119-124` indexes `lineNos[i]` for line i, so line 2+ get the wrong LineNum for TPI pledging. Fix: keep one push. Applies to TPI pledging, not this scope's own flow, but it is in the scope file.
2. **Stale RemarksProperty comment**: `loan-sanction.mjs:5-18` and `:85-91` say T001 has no remarks field; `config/sap-services.json:51` sets `"Remark"`. Behaviour depends on which is true in SAP. Verify against $metadata before finalising the schema.
3. **Remarks truncated in SAP**: pushback remarks up to 1000 (`rules:19`), SAP gets `slice(0,255)` (`portal-loan-pushback.mjs:146`). The full text is in origin history only.
4. **Pushback summary** sliced at 1000 (`:89`), body not sliced.
5. **origin write failures after SAP create** (`portal-loan-applications.mjs:199-203`, `portal-las-forms.mjs:237-240`): the app exists in SAP with no origin, so it shows to the maker but not the portal's list. No reconciliation job. Retry is not possible (the row is created already).
6. **Lost pushback record after portal confirm** (`:163-168`): LAS throws 500 and the portal has the notice; retry gets `duplicate`, which is intended. But a retry after SAP changed Status to 04 is allowed only because Status 04 is in the allowed set (`:124`).
7. **Resubmit has no in-flight guard** (`:181-221`). Also `history` may grow on repeat clicks.
8. **Decided application check uses the SAP row** only. An origin with pushback but a row already 02/03 is refused (`:124-125`, `:188`). OK but not atomic with the portal's state.
9. **Stale `readOrigins()` in the pushback/resubmit paths** (`:115,183`): the `origin` value used to write back is read before SAP calls (up to ~15 s for the portal push, `:53`). A concurrent origin change (e.g., a second pushback round or a resubmit) during that window is overwritten by `recordOrigin(key, {...origin, pushback})` (`:163`).
10. **Corrupt origin file**: `readOrigins` throws and nothing is written (`:31`). Good, but the portal list then fails for every customer (`portal-loan-applications.mjs:213` calls it unguarded).
11. **`portalLoanOrigins` key mapping**: `key.replace("-", "/")` (`:237`) replaces only the first `-`. OK because companyCode has no dash (unverified for other company codes).
12. **`originKeyOf` regex** (`portal-loan-pushback.mjs:61`): `[A-Za-z0-9]{1,10}-[A-Za-z0-9]{1,20}`, allows SrNo up to 20 (T001 SrNo is 8 digits). Not a bug, looser than SAP.
13. **Portal collateral shape not validated** (`:77-79`): only count and total JSON length. Per-item schema unknown. Needed before a child table (NEW-D-2) can be typed.
14. **Date validation**: `startDate` checked by regex and round-trip (`:51,67-68`). `tenureMonths` only checked for integer range (`:65`). `requestedAmount` 2-decimal check (`:61`) uses float arithmetic: `Math.round(x*100)` (accepts small float error, `1e-6`).
15. **Amount precision**: `requestedAmount` up to 1e13 (about 13 digits + 2 decimals). SAP decimal precision for RequestedAmount/CollateralValue/MaxLoanAmount is not in code. Unverified: must match the DDIC type.
16. **Currency**: origin lets `currency` vary (`:62-63`), but only INR is accepted, so T001 Currency is always INR from the portal. Unverified whether LAS maker flow uses others (out of scope).
17. **`portal-las-forms.mjs` origin shape** (`:211-222`) differs from the store's documented shape: extra `form`, `startDate`, `penalInterest`. `penalInterest` is `b.penalCharges` without validation. Pick one shape for NEW-D-1.
18. **`origin.lines`** read at `portal-loan-applications.mjs:137`, never written in scope. Likely dead or written elsewhere. Unverified.
19. **Sent-to-checker, deleted rows**: `proposalDelete` does not clear the send (2.3). Stale ids remain forever unless the workspace join filters them. Unverified in `sap-workspace.mjs`.
20. **Sent-to-checker, no lock** (2.4): lost update under concurrent maker sends.
21. **Sent-to-checker, silent empty queue** on read error (2.4, `services/sent-to-checker.mjs:29-31`).
22. **Pushback to a non-portal app** is refused (`:116`). Fine.
23. **Process-local guards** (`inFlight` sets): they do not hold across multiple LAS server instances. Affects all three guards (create, pushback, save). Unverified whether LAS runs single-instance.
24. **Lock file in `data/`**: `<file>.lock` stays on crash; the stale-lock rule waits 60 s (`:50`). No SAP equivalent needed if moved to SAP table locking.
25. **Cross-store consistency**: create = SAP then origin (not atomic); pushback = portal, SAP, origin, clear-sent (not atomic); resubmit = SAP then origin (not atomic). Each step is designed to be retried; SAP has no transaction over the RAP service (`docs` not checked).
26. **Unverified**: `findSapCustomerForApplication` (`portal-customer.mjs`) and `portalSourceKey` (`approval-mail.mjs`), `runPortalLoanWrite` (`sap/client.mjs`), `pushNotification` (`portal.mjs`), and the portal's own store for the notice are outside this scope and were not read. The portal side keeps its own notification and outbox data.
27. **Test coverage**: `tests/portal-loan-pushback.test.mjs` and `tests/portal-loan-intake.test.mjs` use the store via `PORTAL_LOAN_ORIGIN_STORE` (not read in detail).

---

## 5. Summary of proposed NEW-D tables

| Table | Holds | Key | Source store |
|---|---|---|---|
| NEW-D-1 | Portal origin header | CompanyCode, SrNo (FK T001) | S1 |
| NEW-D-2 | Portal origin collateral lines | + LineNo | S1 `collateral` |
| NEW-D-3 | Pushback round | + Round | S1 `pushback` |
| NEW-D-4 | Pushback item | + Round, ItemNo | S1 `pushback.items` |
| NEW-D-5 | Pushback history | + Seq | S1 `pushback.history` |
| NEW-D-6 | Sent to checker | CompanyCode, SrNo (or ApplicationId) | S2 |

Existing: T001 (S3) takes Status, dates, amounts, Currency, `Remark`, `SancStage` and agreement dates; T003 (S4) for collateral lines.

Open decisions for the caller:
- Merge NEW-D-6 into T001 as two fields (removes the separate table and its race) or keep a table.
- Whether the Remark and SancStage fields exist in SAP (config says yes, code comments say no).
- The portal's collateral item schema (needed for NEW-D-2).
