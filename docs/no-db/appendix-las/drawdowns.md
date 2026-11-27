# Schema report: portal drawdowns (scope "drawdowns", new-table prefix NEW-C)

Repo: `C:/Users/FSL153 Rakshit/Projects/Loans-Against-Securities` (read-only). Paths are relative to `server/` unless they start with `src/`, `config/` or `docs/`.

## 0. Scope summary

The store is a JSON file, `data/portal-drawdowns.json` (`workspace/portal-drawdown-store.mjs:22`, env override `PORTAL_DRAWDOWN_STORE`). It holds one record per portal-raised drawdown, keyed `<CompanyCode>-<SrNo>`. The SAP row it belongs to is `ZFS_LAS_WEB_T004` / LasDrawdown. The store is the only place SAP has no field for: that a request came from the portal, the maker's stage, the round, and the history with remarks. This violates AGENTS.md ("nothing in data/*.json", "all storage on SAP"), so the whole store must move to SAP.

Data is not present locally: `data/` has no `portal-drawdowns.json` (listing of `data/` shows only closure, collateral, limit, portal-agreements, portal-loan-origin, portal-outbox, refund-requests). So no real volumes or real records were observed.

Key finding: **each store record is 1:1 with one T004 row** (key = T004 primary key `CompanyCode` + `SrNo`). The natural SAP target is therefore new columns on ZFS_LAS_WEB_T004 plus one child table for history, not a separate header table.

## 1. Fields read/written (store record)

Shape comment: `workspace/portal-drawdown-store.mjs:7-9`. Writers: `integrations/portal-drawdowns.mjs` (create 338-348, resubmit 396-398, maker action 440-442, 468, 490-503).

| Field | JS type | Values / max | Required | Default | Written at |
|---|---|---|---|---|---|
| (store key) `<companyCode>-<srNo>` | string | companyCode trimmed (4 in T004), srNo trimmed (8) | yes | none | `portal-drawdown-store.mjs:24`, `portal-drawdowns.mjs:336` |
| `portalId` | string | `^\d{1,10}$` (`portalIdOf`, `portal-drawdowns.mjs:104-108`) | yes | none | `portal-drawdowns.mjs:339` |
| `partner` | string | SAP BP number, unpadded (10) | yes | none | `portal-drawdowns.mjs:340` (`unpadded(partner)`) |
| `sanctionId` | string | proposal id with "/" → "-" (`sanctionIdOf`, line 113) | yes | none | `portal-drawdowns.mjs:341` |
| `sanctionNo` | string | unpadded Sanction No (T004 SanctionNo is 13) | yes | none | `portal-drawdowns.mjs:342` |
| `stage` | enum string | `maker`, `checker`, `returned` (`PORTAL_STAGES`, `utils/portalDrawdowns.js:7`); **plus `rejected`** written at `portal-drawdowns.mjs:442` (not in `PORTAL_STAGES`, not in the shape comment at store lines 10-11) | yes | `maker` on create | 343, 442, 478, 490, 401 |
| `round` | int | starts 1, +1 per customer resubmit | yes | 1 | 345, 396, 398 |
| `submittedAt` | ISO datetime string | `new Date().toISOString()` | yes | none | 345 |
| `terms` | object (see 1a) | | yes | | 338-348 (`terms: b`), 398, 468 |
| `history` | array of entries (see 4) | | yes | `[]` | 347, 397, 441, 468 |

### 1a. `terms` (= the `lasBody` result, `portal-drawdowns.mjs:232-250`)

| Term | JS type | Constraint seen | Default | Maps to T004 | Notes |
|---|---|---|---|---|---|
| `proposalId` | string | proposal id | | none | not stored in T004 (derivable from SanctionNo) |
| `drawdownProduct` | string | product key `TERM_LOAN`, `CREDIT_LINE_REGULAR`… (`productTypes.js` keys; required, `validate` line 255) | `""` | T004 `ProductType` (3) holds only the code 23A/23E/23F (`productTypes.js:72`, `loans.mjs:118`). The **key itself is not in T004**; recoverable via `productOfDrawdownType` | key > 3 chars, cannot fit ProductType |
| `startDate` | date `YYYY-MM-DD` (string) | ≥ sanction start, ≤ sanction end (`loans.mjs:84-90`) | none | `StartDate` (Edm.Date) | |
| `endDate` | date | computed: sanction start + 36 months, capped at sanction end (`portalDrawdownEndDate`, `utils/portalDrawdowns.js:40-50`); customer value ignored (`lasBody`) | none | `EndDate` | |
| `amount` | raw body value (not normalised) | `number(b.amount, 1)` min 1 (`loans.mjs:218`); not rounded in the store | none | `DrawdownAmount` (Decimal) + `Currency` (3, default INR) | store keeps the raw value; the true amount is `request.amount` in the workspace |
| `interestCategory` | string key `"1"` Fixed / `"2"` Variable (`loans.mjs:46`) | required | `"1"` (`DEFAULTS`, line 91) | `InterestCategory` (1 char, digits) | |
| `rate` | number or null | portal never sends it; new request takes sanction rate or product rate (`makerTermsOf`, 133-137); maker sets 0.01–50 at forward (`portal-drawdowns.mjs:457`) | null until maker | `InterestRate` (Decimal 10,7); `buildLasDrawdownPayload` sends `t.rate ?? 0` (`drawdown.mjs:88`) | store null vs T004 0 = same meaning, two encodings |
| `frequency` | key `"01"` only | Monthly forced (`loans.mjs:93`) | `"01"` | `InterestFrequency` (10 in metadata, value 2 chars) | |
| `interestCalc` | key `"3"` ACT/365, `"4"` ACT/366, `"6"` ACT/ACTY (`loans.mjs:50`) | portal sets `"3"`; maker may change at forward | `"3"` | `InterestCalculationMethod` (1 char) | |
| `monthEnd` | key `"01"` Yes / `"02"` No (`loans.mjs:51`) | required | `"02"` | `MonthEnd` (2 chars) | |
| `repaymentType` | key `"01"` Installment, `"02"` Bullet, `"03"` EMI (`"04"` User Defined is removed from the portal's choices, `portal-drawdowns.mjs:99`) | required; `""` default | `""` | `PrincipleRepaymentType` (String 2, config `RepaymentTypeProperty`) | |
| `repaymentFreq` | key `"01"`-`"04"` or `""` | optional | `""` | `PrincipleRepaymentFreq` (String 2, config `RepaymentFreqProperty`) | |
| `fees` / `fee` | — | **not in store.** Fee is kept in T005 (fee-register), see `portal-drawdowns.mjs:445-476`, `makerPortalDrawdownAction` | | T005 (out of scope) | `entry.fee` in history only |

Terms written by the maker at forward go into `next.terms` (`rate`, `interestCalc`), lines 468, and the history entry carries `terms: { rate, interestCalc, before: { rate, interestCalc } }` (line 466).

## 2. Keys, uniqueness, lookups, secondary indexes

- **Primary key**: `<CompanyCode>-<SrNo>` (`portalDrawdownKey`, line 24). Equals T004 PK (CompanyCode 4, SrNo 8, Computed by SAP). Workspace id is `<CompanyCode>/<SrNo>` (`keyOfRequestId`, line 25 replaces the first "/" with "-").
- **Lookups** (all whole-file scans, no index):
  - by key: `readPortalDrawdowns()[key]`: guard (`integrations/portal-drawdown-guard.mjs:16`), resubmit (`portal-drawdowns.mjs:380`), maker action (428), list (312) and origins (413).
  - by `sanctionId` (`openPortalRequest`, lines 119-125): any record on the same sanction whose workspace request is neither Approved nor Rejected. Used for the "already in progress" 409 at lines 329 and blockReason at 159. This is a real secondary index need (sanctionId → open requests).
  - by `portalId`: resubmit ownership check (`rec.portalId !== portalId`, line 381). Not a listing key: the list (308-318) is driven by the workspace requests of the customer's sanctions.
  - `sanctionOf` (`earlierOf`, 141; `returned` sum, 154) reads workspace requests, not the store, then looks up `store[keyOfRequestId(r.id)]?.stage === returned`.
- **Uniqueness**: one record per key. Writes are `drawdowns[key] = next` (`portal-drawdown-store.mjs:67`), so a second write for the same key overwrites silently. No duplicate check on create beyond `openPortalRequest` (a read, not under the lock).
- **Callers of the store functions (grep)**:
  - `readPortalDrawdowns`: `portal-drawdown-store.mjs:29`, `portal-drawdowns.mjs` 298, 312, 380, 428; `portal-drawdown-guard.mjs:16`.
  - `updatePortalDrawdown`: `portal-drawdowns.mjs` 350, 401, 478, 490, 494, 503.
  - `portalDrawdownOrigins` → `controllers/customer-portal-drawdowns.controller.mjs:79` (GET `/api/portal/drawdown-origins`, LAS session).
  - `portalDrawdownRefusal` → `controllers/command.controller.mjs:185` (`requestDecide`, `drawdownResubmit`, `drawdownEdit`); browser mirror `src/local-api/browser/portal-drawdown-guard.js:12`.
  - Front ends: `src/api/endpoints.js`, `src/pages/loans/PortalDrawdown.jsx`, `src/pages/loans/LoanDrawdownsMaker.jsx`, `src/pages/loans/DrawdownApproval.jsx` (read the list and origins; stage labels in `src/utils/portalDrawdowns.js:12-18`).
  - Tests: `tests/portal-drawdowns.test.mjs`, `tests/portal-drawdowns-ui.test.mjs`, `tests/maker-edits-2026-11-17.test.mjs`.

## 3. Status / enum values and transitions

### 3a. Store `stage`

- `maker` (created, `portal-drawdowns.mjs:343`; also set by resubmit, 398)
- `checker` (maker forwards, 442)
- `returned` (maker returns to customer, 442; cleared by resubmit back to `maker`)
- `rejected` (maker rejects, 442). Not declared in `PORTAL_STAGES`, not in store header comment; the UI label exists (`PORTAL_STAGE_LABELS.rejected`, `utils/portalDrawdowns.js:12-18`). Schema enum must include it.
- Never set on approval: approved is read from SAP status (`ddOf`, line 185).

### 3b. SAP `Status` (T004, property `Status` per `config/sap-services.json` defaults.StatusProperty "Status"; `ZDE_LAS_STATUS` shared with LasSanction)

- `01` Pending (CREATE_STATUS; `drawdown.mjs:96`, `loan-sanction.mjs:51`)
- `02` Approved (checker Approve, `drawdown.mjs:119`)
- `03` Rejected (checker Reject, `drawdown.mjs:119`; also the maker's reject path via decideDrawdownRow, `portal-drawdowns.mjs:502`)
- `04` Returned for Correction / "reversed" (`RETURNED_STATUS`, `loan-sanction.mjs:54`; customer-requests.mjs:109). Set by the portal's return (`portal-drawdowns.mjs:492`, decision "Pushback").
- Display: `STATUS_TEXT` (`portal-drawdowns.mjs:72`); workspace request status `Pending | Approved | Rejected | Reversed` (`customer-requests.mjs:130`), where `Reversed` in the workspace = SAP 04.

**Doc drift to flag**: `integrations/sap/drawdown.mjs:18` says "04 returned is never set on a drawdown". The portal return sets 04 on T004 (via Pushback, `drawdown.mjs:119` and 130-141), so the comment is stale. Verify that the T004 Status domain accepts 04 (it is the shared ZDE_LAS_STATUS, so likely yes; not verified in SAP).

### 3c. Transitions

| From | Action (who) | To (store stage / SAP Status) | Where |
|---|---|---|---|
| (none) | create (customer, POST) | maker / 01 | `createPortalDrawdown` 321-359 |
| maker | forward (maker) | checker / 01 (+ rate and method PATCH; fee to T005) | 444-486 |
| maker | return (maker, remark required) | returned / 04 | 488-501; store first (490), SAP second (492), store restored on failure (494) |
| maker | reject (maker, reason required) | rejected / 03 | 502-504; SAP first, then store (503, store failure only logged) |
| returned | resubmit (customer, PUT) | maker / 01, round+1 | 376-409 |
| checker | Approve (requestDecide) | stage unchanged (checker) / 02 | guard `portal-drawdown-guard.mjs` + `portalDrawdownHold` (`utils/portalDrawdowns.js:20-38`); the maker's own check is `portal-drawdowns.mjs:430` |
| checker | Reject (requestDecide) | stage unchanged / 03 | as above |
| checker | Pushback (workspace `Reversed`) | derived `maker` / 01 (`ddOf` line 189) | `ddOf` |

Guard rules (`utils/portalDrawdowns.js:20-38`): `requestDecide` refused while stage is maker or returned; `drawdownResubmit` refused unless returned; `drawdownEdit` refused while returned.

## 4. Arrays / nested → child tables

`history` (store `history`, entries appended at 347, 397, 441, 468 path, 466 terms):

| Field | Type | Values / max | Notes |
|---|---|---|---|
| `at` | ISO datetime | | |
| `by` | string | `portal:<portalId>` (create/resubmit) or maker username (`user.username`, 441) | the username has no length limit in the store |
| `action` | enum | `submit`, `resubmit`, `forward`, `return`, `reject` | |
| `remark` | string | return remark required (line 432), reject reason required (line 433), **no length cap in LAS**; SAP Remark is capped at 255 (`drawdown.mjs:126`) | unbounded in store |
| `round` | int | | |
| `terms` (forward only) | `{ rate, interestCalc (label), before: { rate, interestCalc } }` | | line 466, only when rate/method changed |
| `fee` (forward only) | the fee object from `feesOf` (`fee-register`, not read here) | | line 475 |

Proposed child table: NEW-C-1 (see section 7), one row per entry, key CompanyCode + SrNo + Seq (NUMC 4).

No other arrays. The fee (T005) and schedule (T018, `lasRepaySch`) are separate SAP tables already; the portal never writes a User Defined schedule (`portal-drawdowns.mjs:99`) so T018 is not touched by this store.

## 5. Lifecycle, retention, idempotency, concurrency

- **Create** (`portal-drawdowns.mjs:321-359`): SAP POST first (`prepareCommand` → `createDrawdownRow`, `drawdown.mjs:307-355`, POST at 325), then `command()` (audit), then `updatePortalDrawdown` (350). If the store write fails it is only logged (352-353). Result: a T004 row with no record. `ddOf` then reports stage `checker` (`!rec`, line 189), and the **guard does not hold it** (`portalDrawdownHold(undefined, …)` returns "", `portal-drawdown-guard.mjs:16`). So a portal request whose record was not saved can be approved by the checker without the maker's forward. This is the main safety gap.
- **Resubmit** (376-409): PATCH the same row with ETag (`patchDrawdownRow`, 362-373, one retry on 412), then store update (401). If the store write fails, the in-memory `saved = resubmitted(rec)` is returned but **not persisted**: the store still says `returned` while SAP is Pending (403-404).
- **Maker forward** (444-486): PATCH rate/method (465) → fee POST to T005 (473) → store (478). Fee saved but not forwarded if the store fails (483, logged, rethrown). Rate changed in SAP but stage not moved if the store fails.
- **Maker return** (490-501): store first, SAP second; restored on SAP failure (494). If the restore fails the store says `returned` while SAP is still Pending (logged only).
- **Maker reject** (502-504): SAP first, store second. A store failure leaves the store at `maker` while SAP is 03 (logged only).
- **Deletion / retention / TTL**: none. No code path deletes a record. Records persist after approve or reject. History grows with rounds. Retention is undecided: flag for the business.
- **Idempotency / replay**:
  - `once(portalId)` (277-286): an in-process Set, one request per portal id at a time (409 otherwise). Not cross-process; a second app instance would bypass it.
  - Duplicate create guard: `openPortalRequest` (329) reads the store and workspace without the lock, so a race across processes can create two rows.
  - `inFlight` in `drawdown.mjs:298-322`: keyed by `username|JSON(body)`, in-process only; POST is never retried (502 → 503 "check LasDrawdown", 326-330), so a repost cannot double-number in the normal path.
- **Concurrency / locking** (`portal-drawdown-store.mjs:39-91`):
  - Whole-file read-modify-write under `<file>.lock` (created with `wx`). Waits 100 ms, up to 50 attempts (~5 s), then 503. A lock older than 60 s is removed as stale (53).
  - Write: temp file `<file>.<pid>.<ts>.tmp`, fsync, rename over the file, rename retried 5 times on EPERM/EBUSY/EACCES (76-87).
  - Reads (`readPortalDrawdowns`, 29-36) are not locked: they see the last renamed version.
  - The guard reads the store without the lock (`portal-drawdown-guard.mjs:16`): a check-then-act window exists between the guard and SAP's `requestDecide`.
  - Checker vs maker race: maker forward/return/reject and checker decide can interleave; the stage check inside the lock (479, `cur.stage !== maker`) protects only the store, not the SAP write done before it.
  - Equivalent in SAP: ETag `If-Match` on the T004 PATCH (`patchDrawdownRow` 368; `decideDrawdownRow` 140; `saveDrawdownRow` 194). SAP already gives optimistic concurrency on the row, so a stage column can use the same ETag (compare-and-swap) instead of a file lock.

## 6. Volume, size, files

- No volume data observed (`data/portal-drawdowns.json` absent locally). Expect one record per portal request, ~ a few per customer per sanction. Estimated record size: a few hundred bytes to ~1–2 KB with history (estimate, unverified).
- The whole file is re-read and re-written on every write (`JSON.stringify(…, null, 2)`, 71). Cost grows linearly with total requests; this is the scaling reason for moving to SAP.
- No files or blobs in the store. The Drawdown Memo is generated from `documentId = key` (`ddOf` line 221) and is out of scope; its storage (if any) was not checked.
- Size limits enforced: portalId `\d{1,10}` (106); amount min 1 (`loans.mjs:218`); remark: none in the store; SAP Remark 255 (`drawdown.mjs:126`).

## 7. Proposed SAP target

### 7a. Preferred: extend existing ZFS_LAS_WEB_T004 (LasDrawdown), key CompanyCode + SrNo

Store record is 1:1 with the T004 row, so these columns belong on the row:

| New column (proposal) | Type / length | Source |
|---|---|---|
| `PortalId` | CHAR 10 (or NUMC 10) | `portalId` |
| `PortalStage` | CHAR 10: `maker` / `checker` / `returned` / `rejected` | `stage` |
| `PortalRound` | NUMC 3 | `round` |
| `PortalSubmittedAt` | DEC/TIMESTAMP | `submittedAt` |
| `DrawdownProductKey` | CHAR 10 (`TERM_LOAN`, …) | `terms.drawdownProduct` (or derive from ProductType via `productOfDrawdownType`) |

Already in T004 and to reuse (no change): `ProductType`, `BusinessPartner`, `SanctionNo`, `StartDate`, `EndDate`, `DrawdownAmount`, `Currency`, `InterestCategory`, `InterestRate`, `InterestCalculationMethod`, `InterestFrequency`, `MonthEnd`, `PrincipleRepaymentType`, `PrincipleRepaymentFreq`, `Status`, `Remark`.

Derived, not stored: `sanctionId` (from `CompanyCode` + `SanctionNo`), `partner` (= BusinessPartner, unpadded), `sanctionNo` (= SanctionNo unpadded), key (= PK).

Caveat: `TransactionNo`, `Remark` (255) are shared; the portal's return remark is also the reject reason (`decideDrawdownRow` writes Remark for non-approve). The history table keeps each remark, so `Remark` can stay as the latest one.

### 7b. Child table NEW-C-1 (history)

Key: CompanyCode (4), SrNo (8), Seq (NUMC 4). Fields: `At` (timestamp), `By` (CHAR 40 username or `portal:<id>`), `Action` (CHAR 12: submit / resubmit / forward / return / reject), `Remark` (CHAR 255 or a LONG/STRING field if long remarks are wanted; decide with LAS), `Round` (NUMC 3), optionally `RateBefore`, `RateAfter` (DEC 10,7), `CalcBefore`, `CalcAfter` (CHAR 1), `FeeRef` (T005 key, if a link is wanted). Log fields per SAP standard (SetLogStamps, as T018 does).

No separate header table is needed. Do not use NEW-C-2 unless a separate lock or idempotency record is wanted; the ETag on T004 covers stage transitions.

### 7c. Things that do not go to T004

- `terms.repaymentFreq`, `terms.repaymentType`: already in T004 as properties (confirm the ABAP side is active, see `docs/abap/ZFS_SD_LASDRAWDOWN-repayment-schedule.md`).
- Fee: T005 (fee-register), out of scope.
- Schedule: T018 via `lasRepaySch`, not written by the portal.

### 7d. Numbers

Table numbers already used in the repo: T001 (sanction), T003, T004 (drawdown), T005 (fee), T008 (TRM flows, referenced in `docs/analytics-showcase.html` and `docs/LOAN-CLOSURE.md`), T010 (invoice register), T015/T016 (documents), T017 (referenced 3x, meaning not checked), T018 (repayment schedule), T019 (sale request header), T020, T021, T022 (sale lines / closure / runs, must not be used), T023 (key individuals, "confirm the number is free" per the grep result). New table, if any: **NEW-C-1** (history), per the prefix rule; no new table number beyond that is proposed here.

## 8. Edge cases and unverified points

1. **Store `stage` "rejected"** is written (`portal-drawdowns.mjs:442`) but is outside the declared stages (`utils/portalDrawdowns.js:7`, store header 10-11). Include it in the new enum.
2. **Record missing after SAP POST** → the request bypasses the maker hold (see section 5). Fix in the target: write the stage in the same SAP transaction as the POST, or make the create-then-stage step restartable.
3. **Stale comment**: `drawdown.mjs:18` ("04 returned is never set on a drawdown") conflicts with the portal return (`portal-drawdowns.mjs:492` → 04).
4. **Return without a status property**: `decideDrawdownRow` for Pushback with no StatusProperty returns early (`drawdown.mjs:130`), so the store moves to `returned` with SAP still Pending. The current config has `Status`, so this is latent only.
5. **`terms.rate` null vs T004 0**: `buildLasDrawdownPayload` sends 0 (`drawdown.mjs:88`) but the store keeps null. Pick one encoding in SAP (0 = not yet set?).
6. **`terms.amount` raw**: not normalised in the store (`portal-drawdowns.mjs:241`); SAP gets the normalised value. Use the workspace amount for the T004 column.
7. **Key format**: `portalDrawdownKey` uses the T004 CompanyCode as returned by SAP (`portal-drawdowns.mjs:336`) and `ddOf` uses the proposal's CompanyCode (`ddOf` 183). If they ever differ, lookups miss. Not observed.
8. **`once()` and `inFlight` are per process**: not safe for more than one app server.
9. **Lock file on OneDrive/AV**: the file lives in `data/` and the store comments mention OneDrive (store line 12-13). Moving to SAP removes this.
10. **Customer-facing messages** embed workspace text (e.g., 437: "is Approved in SAP"), not store data.
11. **Retention**: undecided; no deletion path exists.
12. **Unverified**: T004 Status domain accepting 04; PrincipleRepaymentFreq and PrincipleRepaymentType active in SAP (per the ABAP doc's status "proposed 2026-11-06, not compiled"); exact lengths of T004 columns beyond the metadata summary in `drawdown.mjs:6-12`; the `date()` validation helper in `loans.mjs` (not read).
13. **Frontend-only write paths**: none found for the store; `src/local-api/browser/portal-drawdown-guard.js` only forwards to the backend.
