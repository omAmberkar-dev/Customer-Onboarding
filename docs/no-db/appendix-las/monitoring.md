# Schema report: monitoring scope (new-table prefix NEW-G)

Repo: C:/Users/FSL153 Rakshit/Projects/Loans-Against-Securities (read only). Paths below are relative to `server/` unless they start with `src/`, `config/` or `docs/`.

## 0. Scope inventory and what is actually stored

| # | Store / file | Written by | Kind | Notes |
|---|---|---|---|---|
| S1 | `data/collateral-monitoring.json` (`COLLATERAL_MONITOR_STORE`) | `workspace/collateral-monitoring-store.mjs` (`writeStore` 43-65, `readStore` 31-40), `integrations/collateral-monitor.mjs` | JSON document: `{version, events[], runs[], audit[]}` | Ground truth for shortfall events. Pretty-printed JSON, full rewrite on every save |
| S2 | `data/limit-monitoring.json` (`LIMIT_MONITOR_STORE`) | `integrations/limit-monitor.mjs` via the same `readStore`/`writeStore` | JSON document: `{days[], alerts[], runs[], audit[]}` | EOD day snapshots + alerts. The header (limit-monitor.mjs:25) says `audit` exists; nothing in limit-monitor writes it (no `audit()` import), so it stays `[]` |
| S3 | `<store>.lock` (`data/collateral-monitoring.json.lock`, `data/limit-monitoring.json.lock`) | `acquireLock` (store 68-94) | Lock file `{owner, pid, at}` | Cross-process run lock. Not data, but it is file storage under AGENTS.md rules |
| S4 | `<store>.<pid>.<ms>.tmp` | `writeStore` (store 45-52) | Temp file for atomic rename | File storage; disappears with an SAP transaction |
| S5 | `config/collateral-monitoring.json` | read by `readMonitoringConfig` (collateral-monitor.mjs:79-86), `readLimitConfig` (limit-monitor.mjs:83-90) | Operator config (JSON) | Read on every scheduler tick (5 min). Contains a named person's email as `email.contactDetails` (config line 32) |
| S6 | `docs/COLLATERAL-MONITORING.md` | docs only | Design doc with a PROPOSED schema (lines 103-109, ZFS_LAS_WEB_T020/T021/T022) | The proposal conflicts with this task's rule (never use T020-T022). Mapped to NEW-G-n below instead |
| S7 | `data/collateral-monitor.log` | not written by code; docs (lines 71, 77) redirect stdout there via Task Scheduler / cron | Log file | File storage. Must not persist anywhere except logs in SAP/infra decided by owner |
| S8 | In-memory state (not persisted) | `collateral-monitor.mjs` 241 `current`, 366 `busy`, 432-433 `live` (60 s value cache, LIVE_MS 430), `liveReading`, 566-576; `limit-monitor.mjs` 163 `current`; `collateral-monitor.mjs` 92 `pricesOf` no cache | Memory cache | AGENTS.md says no caching outside SAP. `live` (collateral-monitor.mjs:432, 568) is a cache and must move to SAP or be removed |

Store files are not consumed by SAP today. Other stores reuse the generic helpers from S1's module (see section 9).

## 1. Fields read and written, per store

Types: `str` = JS string (text() trims, collateral-monitoring.mjs:45), `num` = JS number, `int` = integer-valued number, `bool`, `date` = `YYYY-MM-DD` string (IST day, from `istDay`), `ts` = ISO-8601 UTC string from `new Date(...).toISOString()`, `money` = rupees as JS number, always derived from paise (`rupees(p)=p/100`, collateral-monitoring.mjs:48). Max lengths: no max length is validated anywhere in these files. Sizes listed below are only what the code generates.

### 1.1 S1 event (collateral; open at collateral-monitoring.mjs:208-230, observe 237-280, recordNotice 296-309)

| Field | Type | Req | Default / source | Where | Max length seen |
|---|---|---|---|---|---|
| `id` | str | Y | `CSF-{companyCode}-{srNo}-{YYYYMMDD}` plus `-2`, `-3` ... when taken | services:209-210 | unbounded; companyCode 4 chars typical (unverified) |
| `loanKey` | str | Y | `${COMPANY}/${srNo}` | services:96, 213 | unbounded |
| `companyCode` | str | Y | proposal `companyCode` as given | services:212 | unverified |
| `srNo` | str | Y | `unpadded(p.sapSrNo)` (no leading zeros) | services:98, 214 | unverified |
| `openedOn` | date | Y | run `date` | services:216 | 10 |
| `openedAt` | ts | Y | run start | services:217 | 24 |
| `openedRunId` | str | Y | run id | services:218 | 21 (`CSR-YYYYMMDD-XXXXXX`) |
| `status` | enum (4) | Y | `Pending`, derived by `statusOf` (services:201-205) | services:38, 219, 278 | 17 ("Monitoring Failed") |
| `initialNotifiedAt` | ts or "" | Y | `""` until an accepted notice | services:220, 302 | 24 |
| `lastNotifiedAt` | ts or "" | Y | `""` | services:221, 303 | 24 |
| `lastNotifiedOn` | date or "" | Y | `""` | services:222, 304 | 10 |
| `notifiedShortfall` | money or null | Y | null | services:223, 305 | num |
| `resolvedAt` | ts or "" | Y | `""` (set by observe, 273) | services:224, 273 | 24 |
| `resolvedOn` | date or "" | Y | `""` | services:225, 274 | 10 |
| `resolution` | str or "" | Y | `""`; one of "Nothing outstanding", "Collateral cover restored", "Valued in full: no shortfall" | services:226, 276 | 33 |
| `recipient` | obj or null | Y | null; set to `{ email, source, checkedAt }` | services:227; collateral-monitor.mjs:170 (`source` is the literal "SAP business partner (default email)", checkedAt is ts) | email unbounded |
| `emailIssue` | str (not in openEvent) | N | set in notify; "" when valid | collateral-monitor.mjs:171, 173 | unbounded |
| `notifications` | array of notice attempts | Y | `[]` | services:228, 300 | (child, 1.3) |
| `history` | array of valuation entries | Y | `[]` | services:229, 256 | (child, 1.4) |
| `customerNo` | str | Y | `unpadded(p.partner)` | services:100, 240 | unverified; SAP BP number, padding dropped |
| `customerName` | str | Y | `text(p.partnerDesc)` | services:101, 241 | unbounded |
| `sanctionNo` | str | Y | `unpadded(p.sanctionNo)` | services:99, 242 | unverified |
| `drawdowns` | array of `{srNo, deal, status}` | Y | from `draws` (services:103) | services:243 | child 1.5 |
| `outstanding` | money or null | Y | exposureOf (customer-finance.mjs, not read) | services:244 | num |
| `outstandingPrincipal` | money or null | Y | same | services:245 | num |
| `currentValue` | money or null | Y | sum of line values (services:191) | services:246 | num |
| `eligibleValue` | money or null | Y | sum of line eligibles (services:191) | services:247 | num |
| `shortfall` | money or null | Y | `max(0, outstanding - eligible)` in paise (services:196) | services:248 | num |
| `valuationDate` | str | Y | smallest line `priceDate` (services:195) | services:249 | "" or date |
| `monitoringDate` | date | Y | run date | services:250 | 10 |
| `lastRunId` | str | Y | run id | services:251 | 21 |
| `pledgingStatus` | str | Y | `view.label` from pledgingOf (src/utils/pledging.js, not read); "TPI not readable" (services:132) | services:252 | unverified enum |
| `failure` | str | Y | "" when complete, else the failure text | services:253 | unbounded |
| `lines` | array | Y | valued lines (1.2) | services:254 | child |

Derived-only field `status` duplicates `statusOf(e)`; can be recomputed (services:201).

### 1.2 S1 event line (`valueLoan`, services:156-190; stored as `event.lines`)

| Field | Type | Req | Source / default | Where |
|---|---|---|---|---|
| `lineNo` | str | Y | TPI lineNo or sanction `lineNo` ("" when none) | services:167 |
| `security` | str | Y | TPI class (`text(l.security)`) | services:157, 168 |
| `name` | str | Y | sanction line name, else master longName, else class | services:169 |
| `isin` | str (upper) | Y | sanction line isin, master isin, or TPI isin | services:162 |
| `quantity` | num or null | Y | TPI `quantity` must be > 0 | services:164 |
| `price` | num or null | Y | FSDB rate.price | services:172 |
| `priceTime` | str | Y | FSDB rate.time ("" when none) | services:173 |
| `priceTimeIst` | str | Y | FSDB rate.timeIst | services:174 |
| `priceDate` | date or "" | Y | FSDB rate.valuationDate | services:175 |
| `ltvPercent` | num or null | Y | sanction line `ltvPercent` (> 0), else master (> 0). Must be <= 100 to value | services:163, 183 |
| `ltvSource` | enum | Y | "Sanction line", "Collateral master", or "" | services:177 |
| `value` | money or null | Y | `round(quantity * price)` (services:186) | services:178, 186 |
| `eligible` | money or null | Y | `round(value * ltv / 100)` (services:187) | services:179, 187 |

Note: `priceTime`, `priceTimeIst`, `priceDate` may hold values from FSDB, whose format is not verified (fsdb-rates.mjs not read).

### 1.3 S1 notice attempt (`notifications[]`; collateral-monitor.mjs:202, 206, 208; recordNotice 296-309)

| Field | Type | Req | Notes |
|---|---|---|---|
| `id` | str(8) | Y | `randomUUID().slice(0,8)` (lowercase hex) (collateral-monitor.mjs:202) |
| `type` | enum | Y | "Initial", "Reminder", "Escalation" (services:39) |
| `recipient` | str | Y | email at attempt time (may be "") |
| `attemptAt` | ts | Y | now() |
| `monitoringDate` | date | Y | run date |
| `runId` | str | Y | |
| `shortfall` | money | Y | shortfall sent |
| `status` | enum | Y | "Accepted by mail server", "Failed", "Not sent" (services:40) |
| `messageId` | str | Y | SMTP message id, "" otherwise (collateral-monitor.mjs:206) |
| `reason` | str | Y | joined reasons for "Not sent" (collateral-monitor.mjs:203) |
| `error` | str | Y | sendMail error message (collateral-monitor.mjs:208) |

Not stored: the portal push result of `tellPortal` (collateral-monitor.mjs:114-156 returns nothing). Limit alerts DO store the portal result; collateral does not.

### 1.4 S1 history entry (`history[]`; observe 256-271; orphan path collateral-monitor.mjs:311)

| Field | Type | Notes |
|---|---|---|
| `runId`, `date`, `at` | str, date, ts | |
| `complete` | bool | |
| `outstanding`, `outstandingPrincipal`, `currentValue`, `eligibleValue`, `shortfall` | money or null | |
| `change` | money or null | shortfall minus the previous complete shortfall (267); null when none |
| `valuationDate` | str | |
| `failure` | str | "" when complete |
| `note` | str, optional | present only when `v.note` is set (270; set by `failed()` when outstanding is 0) |

Shape divergence: the orphan entry at collateral-monitor.mjs:311 has only `{runId, date, at, complete, failure}`, with no money fields. A schema must allow nulls there.

### 1.5 S1 event drawdown (`drawdowns[]`; services:103)

`{ srNo: str (unpadded), deal: str (unpadded TRM deal number), status: str (proposal request status) }`.

### 1.6 S1 run (collateral-monitor.mjs:260, 316-327)

| Field | Type | Notes |
|---|---|---|
| `runId` | str | `CSR-YYYYMMDD-XXXXXX` (6 uppercase hex) |
| `dateKey` | date | IST day |
| `trigger` | str | "manual" (default, 250), "scheduler", "cli" |
| `by` | str | username, "system" for the scheduler, "cli" for the CLI |
| `startedAt`, `finishedAt` | ts or "" | |
| `status` | enum | Running, Completed, Completed with failures, Failed, Interrupted (integration:72) |
| `emailsEnabled` | bool | |
| `counts` | obj | keys: loans, sufficient, shortfall, resolved, failed, errors, accepted, notSent, sendFailed (316-326). Derived, could be recalculated |
| `results` | array | child 1.7 |
| `errors` | array of str | run-level errors ("SAP could not be read: ...", "TPI: ...", "FSDB: ...") (integration 276, 285, 291) |

### 1.7 S1 run result (`runs[].results[]`; processLoan 217-238, catch 302, orphan 313)

`{ loanKey, srNo, sanctionNo, customerNo, customerName, outstanding, eligibleValue, shortfall, outcome, eventId?, error?, notice?: { type, status } }`. `outcome` enum: Sufficient, Shortfall, Resolved, Monitoring Failed, Error. The "Error" row (302) has only `loanKey, srNo, sanctionNo, customerNo, outcome, error`.

### 1.8 S1 audit entry (`audit[]`, from `audit()` in services/ledger.mjs:64-73)

`{ id: "AUD..." (id() generator not checked), at: ts, actor: username, action: str, entity: str (event id or run id), detail: str }`.
Actions written here: `collateralShortfallOpened`, `collateralShortfallResolved`, `collateralShortfallNotice`, `collateralMonitorRun` (collateral-monitor.mjs:221, 228, 236, 277, 328).
Newest first (unshift). Limit store never writes audit.

### 1.9 S2 EOD day (`days[]`; limit-monitor.mjs:190-214)

| Field | Type | Notes |
|---|---|---|
| `date` | date | IST day; the key. Sorted descending (210) |
| `status` | enum | "captured", "noMarket", "failed" (a transient "" at 193 is always overwritten) |
| `runId` | str | |
| `capturedAt` | ts | |
| `snapshots` | map `facilityKey → snapshot` | `facilityKey` = `${COMPANY}/${facilityId}` (limit services:31). Child 1.10 |
| `errors` | array of str | from readFacilities errors (200) |
| `reason` | str | FSDB/read failure text, or "no market" text (202) |

### 1.10 S2 facility snapshot (`eodSnapshot`, services:38-64)

| Field | Type | Notes |
|---|---|---|
| `facilityKey`, `facilityId`, `sanctionNo` | str | `sanctionNo` === `facilityId` (services:50) |
| `companyCode`, `srNo`, `customerNo`, `customerName`, `applicationId` | str | from the facility record (not read) |
| `sanctionAmount` | num or null | |
| `outstanding` | num or null | "Os Amt", SAP dues (live valuation) |
| `updatedMaxLoan` | num or null | sum of line maxLoan (paise-rounded in the screen code) |
| `currentLtv` | num or null | |
| `lines` | array | child 1.11 |
| `complete` | bool | `!reason` |
| `reason` | str | "" when complete |

### 1.11 S2 snapshot line (services:60)

`{ classId, isin, quantity, price, ltv, maxLoan, priceDate (date or ""), valuedAt }`.

### 1.12 S2 alert (EOD and same-day) (limit-monitor.mjs:229-252 EOD; 335-358 same-day)

| Field | Type | EOD | Same-day | Notes |
|---|---|---|---|---|
| `id` | str | `LMA-` + 8 uppercase hex | same | |
| `kind` | enum or absent | absent (undefined) | "sameDay" | Code tests `kind !== "sameDay"` (225, 269), so absent must mean EOD |
| `sameDay` | bool | absent | true | duplicate of kind; drop in SAP |
| `key` | str | `${facilityKey}|${windowStart}` | absent | |
| `facilityKey` | str | yes | yes | |
| `facilityId`, `sanctionNo` | str | yes | yes | sanctionNo from snapshot |
| `companyCode`, `srNo`, `customerNo`, `customerName` | str | yes | yes | |
| `sanctionAmount`, `outstanding`, `currentLtv` | num or null | yes | yes | from last window day / snapshot |
| `consecutiveDays` | int | config value at raise time | absent | "as configured now" (243) |
| `windowStart`, `windowEnd` | date | yes | both = date | |
| `window` | array of `{date, sanctionAmount, outstanding, updatedMaxLoan, currentLtv}` | yes (N days) | 1 entry | child 1.13 |
| `raisedOn` | date | yes | yes | sameDay lookup key with kind + facilityKey |
| `raisedAt` | ts | yes | yes | |
| `runId` | str | `LMR-` | `LMS-` | |
| `by` | str | absent | username | |
| `status` | enum | see section 3 | same | |
| `attempts` | array | child 1.14 | same | newest first |
| `actions` | (not stored) | - | - | links are built in the e-mail only (limit-monitor.mjs:126) |

### 1.13 Alert window day, 1.14 Alert attempt

1.13: `{ date, sanctionAmount, outstanding, updatedMaxLoan, currentLtv }`.

1.14 attempt (limit-monitor.mjs:109-150): `{ id (8 hex), at (ts), date (date), runId, recipient (str), status (enum, see 3), messageId (str), reason (str), error (str), portal (obj or null) }`. `portal` is the result of `pushPortalNotice` (shape not read; may be `{ pushed|duplicate|queued|skipped|error }` or `{ notices: [...] }`, limit-monitor.mjs:145). `portal` is present only on accepted attempts (147). Not-sent and failed attempts carry no `portal` key.

### 1.15 S2 run (limit-monitor.mjs:183, 282)

`{ runId (LMR-), date, trigger, by, startedAt, finishedAt, captured (status of the day or ""), results[], sent[], errors[] }`.
- `results[]` items: `{ facilityKey, facilityId, sanctionAmount, outstanding, updatedMaxLoan, due, reason, alertId?, raised? }` or `{ facilityKey, due: false, error }` (260).
- `sent[]` items: `{ alertId, facilityId, status, recipient, reason }` (275).
- Same-day report runs do NOT create a run record (notifyLimitReport 310-381 returns `out` only).

### 1.16 Config (S5), keys read by code

Collateral (`monitoringConfig`, collateral-monitoring.mjs:57-75): `scheduler.enabled` (bool, default true), `scheduler.runTimeIst` ("HH:MM", default "18:30"), `scheduler.checkEverySeconds` (default 300, min 30), `scheduler.startupDelaySeconds` (120), `scheduler.retryFailedRunMinutes` (30), `scheduler.lockStaleMinutes` (60, min 1), `reminders.intervalDays` (3, min 1), `escalation.minIncreaseAmount` (null or > 0), `escalation.minIncreasePercent` (null or > 0), `email.companyName`, `email.contactDetails`.
Limit (`limitConfig`, limit-monitor.mjs:69-81): `limitMonitoring.enabled` (true), `runTimeIst` ("18:30"), `consecutiveDays` (3, min 1; file has 1, config line 44), `maxEmailAttempts` (3, min 1), `retryMinutes` (30), `checkEverySeconds` (300), `startupDelaySeconds` (150), `lockStaleMinutes` (60).
Keys in the file that no code reads: `scheduler.runTimeStatus`, `reminders.status`, `$comment` fields.

Env switches (not data, but they gate sends): `COLLATERAL_MONITOR` ("off"), `COLLATERAL_MONITOR_EMAILS` ("on"), `COLLATERAL_MONITOR_CONFIG`, `COLLATERAL_MONITOR_STORE`, `LIMIT_MONITOR` ("off"), `LIMIT_MONITOR_EMAILS` ("on"), `LIMIT_MONITOR_STORE`.

## 2. Keys, uniqueness, lookups and filters (SAP key and index candidates)

Keys and identifiers actually generated:
- Event id `CSF-{COMPANY}-{srNo}-{YYYYMMDD}[-n]`, unique within the store (`taken` set, services:208-210). Not globally unique across companies except through the company code.
- Loan key `COMPANY/srNo` (services:96). Used to find the open event: `events.find(e => e.loanKey === key && !e.resolvedAt)` (collateral-monitor.mjs:216; also 286, 309 and customer-collateral.mjs:121).
- Run ids: `CSR-YYYYMMDD-XXXXXX` (collateral-monitor.mjs:260), `LMR-` (limit-monitor.mjs:183), `LMS-` (notifyLimitReport, limit-monitor.mjs:322). Random suffix (6 hex), not guaranteed unique.
- Alert id `LMA-XXXXXXXX` (8 hex), random; not checked for collisions.
- Notice id, attempt id (8 hex, random), not checked for collisions.
- Facility key `COMPANY/facilityId` (limit services:31). `facilityId` equals `sanctionNo`.

Lookups (for indexes):
- Runs by date: `completedRun(data, day)` (collateral-monitor.mjs:76), `scheduleCheck` (341-342), limit `limitScheduleCheck` (387, 389 `runs.find(r => r.date === date)`).
- Completed runs containing a loan's result: customer-collateral.mjs:119 (status in Completed | Completed with failures, `results.some(loanKey)`). Index on (RunId, LoanKey).
- Limit days by date: `days.find(d => d.date === date)` (limit-monitor 190, 387, `alertDue` 101).
- Facility snapshot by (date, facilityKey): `breachRun` (limit services:81-93), `alertDue` (100-110).
- Owed alerts: `alerts.filter(status === "Owed")` (limit 267, 393).
- Same-day alert per (kind, facilityKey, raisedOn): limit-monitor.mjs:332. Index needed.
- EOD breach de-dup: alert by (facilityKey, windowStart) where windowStart in the run's dates (225). Index on (FacilityKey, WindowStart).
- Events by status and by loan, used by the screen (`eventView`, collateral-monitor.mjs:393-410, returns all events).
- Limit view: last 15 days by date desc, alerts, last 20 runs (limit-monitor.mjs:446-454).

Proposed SAP keys:
- Event header: (Zbukrs, EventId). Secondary: (Zbukrs, SrNo, Status) for loan lookup. Open-event lookup uses `ResolvedAt = ''`.
- Child tables keyed by (EventId, Seq) or by natural keys (LineNo, NoticeId, AttemptId).
- Limit days: (DateKey) single key (no company code in the store). Snapshot: (DateKey, FacilityKey). Alert: (AlertId), secondary (FacilityKey, WindowStart) and (Kind, FacilityKey, RaisedOn).

Numbering issues for SAP: `srNo`, `customerNo`, `sanctionNo` are stored UNPADDED (services:98, 100, 99; limit uses `snap.srNo` etc.). SAP typically stores padded numbers (ALPHA conversion). The schema must choose one convention. Mixing them breaks joins with SAP tables T003/T008.

## 3. Status and enum values, allowed transitions

### 3.1 Collateral event status (services:38, statusOf 201-205)
Values: `Pending`, `Notified`, `Monitoring Failed`, `Resolved`. The doc (COLLATERAL-MONITORING.md:36-39) and the proposed codes 01-04 (line 107) do not match the string values; choose one mapping.

Derivation (statusOf, in order):
1. `resolvedAt` set → Resolved.
2. latest history entry incomplete → Monitoring Failed.
3. `initialNotifiedAt` set → Notified.
4. otherwise Pending.

Transitions observed:
- New event: Pending (openEvent 219).
- Pending → Notified: accepted Initial notice (recordNotice 301-302).
- Any open → Monitoring Failed: latest valuation incomplete (observe 230-231; orphan path collateral-monitor.mjs:312).
- Monitoring Failed → Notified or Pending: next complete valuation with shortfall (status recomputed from notice history).
- Open → Resolved: complete valuation with shortfall 0 (observe 272-277). Also set when outstanding is 0 ("Nothing outstanding").
- Resolved is terminal: the open-event lookup excludes resolved events (`!e.resolvedAt`), so a new shortfall opens a new event with a new id (services:208-210).
- Orphan rule: event whose sanction is no longer in SAP's approved list → Monitoring Failed, never Resolved (collateral-monitor.mjs:307-314). Event stays open.
- Edge: `observe` on Resolved events is never called (only open ones are passed in). Good.

### 3.2 Notice type (services:39) and delivery (services:40)
Type: Initial, Reminder, Escalation. Escalation rule: shortfall grew since `notifiedShortfall` by `minIncreaseAmount` or `minIncreasePercent` (services:283-293).
Delivery: "Accepted by mail server", "Failed", "Not sent". Never "Delivered" (documented, not enforced). Transitions: Not sent → (next run) Accepted/Failed. Failed → Accepted/Failed on the next run. Accepted is final.
Repeat suppression: a "Not sent" attempt identical in type, date, status and reason to the latest one is not appended (services:299-300). Idempotency for repeated runs.

### 3.3 Run status (integration:72)
`Running` → `Completed` | `Completed with failures` (when any loan is Monitoring Failed or Error) | `Failed` (SAP unreadable) ; `Interrupted` set on the next run when a stale "Running" record is found (267). Completed/Completed with failures and no errors count as "done" (integration:73-76). A run with any `errors` entry (TPI/FSDB) is not "done" even if Completed (76), so it is retried.

### 3.4 Limit day status (limit-monitor.mjs:192-206)
`captured` (snapshots exist), `noMarket` (no security priced today), `failed` (FSDB or read failure; retried on the next run). A `failed` day is replaced by a fresh record (210); `captured` and `noMarket` are never read again.

### 3.5 Limit alert status (limit-monitor.mjs:62)
`Owed` → `Accepted by mail server` (final) | `Failed, retries used up` (final; set when failed attempts count >= maxEmailAttempts, 274, 372). The failed count is over all attempts, not reset.
Attempt retry rules (attemptDue 154-161; same-day 365-368): a "Failed" attempt is retried after retryMinutes; a "Not sent" attempt is retried on the next IST day (EOD) or on every report run (same-day).

### 3.6 Limit alert kind
absent (EOD) or "sameDay". The EOD run never sends sameDay alerts (269).

### 3.7 Collateral per-loan outcome (run results)
Sufficient (no event, sufficient cover), Shortfall, Resolved, Monitoring Failed, Error (exception in processLoan, 302). Also "Sufficient" for loans with no exposure.

### 3.8 Other enums
- ltvSource: "Sanction line" | "Collateral master" | "" (services:177).
- resolution: "Nothing outstanding" | "Collateral cover restored" | "Valued in full: no shortfall" (services:276).
- pledgingStatus: label from `pledgingOf` (src/utils/pledging.js, not read) plus "TPI not readable" (services:132). Enum unverified.
- run trigger: "manual" (default), "scheduler", "cli" (collateral); limit: "manual" default, "scheduler" (limit-monitor.mjs:420). Limit report runs have no trigger field (by = username).
- run by: username | "system" | "cli".
- alert and notice "reason" are free text; there is no code list.

## 4. Arrays and nested structures to child tables

| Parent | Array | Proposed child | Key |
|---|---|---|---|
| Event | lines[] (services:156-190) | NEW-G-2 | (EventId, LineNo or Seq) |
| Event | notifications[] | NEW-G-3 | (EventId, NoticeId) |
| Event | history[] | NEW-G-4 | (EventId, Seq desc) |
| Event | drawdowns[] | NEW-G-5 | (EventId, Seq) |
| Run | results[] | NEW-G-7 | (RunId, Seq) |
| Run | errors[] (strings) | NEW-G-6b or a text field | (RunId, Seq) |
| Day | snapshots map | NEW-G-10 | (DateKey, FacilityKey) |
| Snapshot | lines[] | NEW-G-11 | (DateKey, FacilityKey, Seq) |
| Alert | window[] | NEW-G-13 | (AlertId, Seq) |
| Alert | attempts[] | NEW-G-14 | (AlertId, AttemptId) |
| Limit run | results[], sent[], errors[] | NEW-G-16 | (RunId, Seq, Kind) |

## 5. Lifecycle, retention, replay, concurrency

### 5.1 Create / update / delete
- Events: create (openEvent), update in place (observe, recordNotice, orphan path). Never deleted (header of S1, collateral-monitoring-store.mjs:17: "the monitor only adds to its lists, and updates an open event's current figures beside its history"). Note that the code does update event headers in place: `Object.assign(e, {...})` (services:239-255) overwrites current figures; history gets the append. Lines are overwritten each run (services:254) with no history.
- Runs: append (unshift, collateral-monitor.mjs:268), status/counts updated in place. Never capped in S1.
- Audit: append only.
- Limit days: create once per date; failed days are replaced (210), so one "failed" record is destroyed by the next run (history loss is intended, but not documented in the store header).
- Limit alerts: create, then attempts appended, status updated.
- Limit runs: capped to the newest 200 (limit-monitor.mjs:282 `.slice(0, 200)`). This silently drops old runs, which contradicts the store header's "nothing here deletes" (collateral-monitoring-store.mjs:17), though that line is about the collateral store.

### 5.2 Retention / TTL
None. No purge, archive or TTL in any store. S1 grows forever; S2 `days` grows forever (the view slices 15, limit-monitor.mjs:446) and `alerts` grows forever. Retention policy is business to confirm (unverified).

### 5.3 Replay and idempotency
- Daily collateral run: `completedRun(day)` skips a day with a completed run unless `force` (collateral-monitor.mjs:264-265).
- Notice idempotency: `noticeDue` returns Initial only when no `initialNotifiedAt`; Reminder by `reminderDays` since `lastNotifiedOn`; escalation by thresholds (services:283-293).
- Duplicate "Not sent" attempts suppressed (services:299-300).
- Portal push key: `collateral-shortfall:${e.id}:${type}:${date}` (collateral-monitor.mjs:119) and `limit-alert:${alert.id}` (limit-monitor.mjs:140). These give the portal's dedupe key; keep them as a derived value.
- Limit EOD: a captured day is never re-read (limit-monitor.mjs:192). Same-day alerts: one per (facilityKey, raisedOn) (332). Re-running the report the same day resends nothing unless the last attempt failed or was "Not sent" (365-368).
- Limit EOD alert dedupe per breach: `held` by (facilityKey, windowStart) (225).
- A run is not repeated for the same day but the same-day report may send on re-run (see 5.5).

### 5.4 Concurrency
- Single process: `current` (collateral-monitor.mjs:241, 257; limit-monitor.mjs:163, 180) blocks a second run with 409.
- Across processes (server + CLI): `<store>.lock` created with `wx` (store 73). Stale after lockStaleMs (default 60 min); taken over by delete and retry once (store 85-89).
- Edge (not fixed): two processes can both see a stale lock; one removes the other's new lock (store 86-88). Low risk, but it is a race.
- Edge: a run slower than lockStaleMs is taken over while still running; then both write the whole file and the last writer wins, losing the other's changes.
- Whole-file rewrite on every save (collateral-monitor.mjs:305 after each loan; limit-monitor.mjs:214, 264, 279, 283). Last-writer-wins. Readers (screen, customer-collateral, liveValuation at collateral-monitor.mjs:498) read without the lock, so they see the last renamed file.
- notifyLimitReport takes the lock AFTER reading facilities (limit-monitor.mjs:319-320). Its `readStore` is inside the try (325), so the lock is released.
- Report run has no `current` marker, so monitoringView does not show it as running (limit-monitor.mjs:445 shows only the EOD `current`).

### 5.5 Notification and send ordering
- Email is sent before the store records it (collateral-monitor.mjs:205-206). A crash after send and before save means the notice is owed again: double email is possible. Mitigation: store is saved after each loan (305), not after each send. The window is one loan. SAP-side should record the attempt and the message id in one transaction before sending where possible.
- Limit EOD: same pattern (limit-monitor.mjs:271-279). `save()` after each alert.
- Same-day report: `writeStore` after each sent alert (374). A crash after send and before this save loses the "accepted" state, and the next report run re-sends (status still Owed, `lastTry` is Accepted would be seen only if saved). Real double-send risk.

### 5.6 Other lifecycle notes
- `readStore` on an unparsable file throws 500 and never overwrites (store 37). Keep the same guarantee in SAP (no silent reset).
- `writeStore` stamps `version: 1` on every document it writes (store 48). Other stores (refund, details requests, closure) get this stamp too.

## 6. Volume and size hints

No counts in code or config. Size drivers:
- S1: every loan has one event per shortfall episode, with lines, notices, and full history (every run appends one entry per open event, line 256). Each run also adds one run record with one result per loan (collateral-monitor.mjs:260, 300) and one audit row per opened/resolved/noticed loan. Volume per year ~ loans × 365 history entries for open events. Scale unknown (unverified).
- S1 is pretty-printed JSON (store 48), so the file is larger than the data; each save rewrites the whole file once per loan (305): O(loans²) bytes per run in the worst case. Unverified in practice.
- S2: per day, one snapshot per facility, each with its lines. days × facilities × lines. Retention none.
- S2 runs capped at 200 (limit-monitor.mjs:282). Alerts and attempts uncapped; attempts grow with each Not-sent retry (EOD: once a day; same-day: every report run, 365-368).
- Request body size for the report run: up to 5 MB (limit-monitoring.controller.mjs:55 `readJsonBody(req, 5 * 1024 * 1024)`).

## 7. Files, blobs and size limits

- No binary blobs stored by the monitor. Emails carry files: `emailCopy(message.html, summary, message.attachments)` (collateral-monitor.mjs:124-128, limit-monitor.mjs:142) pushes the email's HTML and attachments to the portal's Notification Center (approval-mail.mjs, pushPortalNotice, not read). The attachments list and the logo (`cid:las-logo`, shortfall-email.mjs header) are not verified: grep for `attachments` in shortfall-email.mjs and limit-alert-email.mjs found nothing; the attachment source is unverified. Under AGENTS.md, any stored attachment must go to SAP DMS and be tracked in an SAP table.
- Temp file for atomic writes (S4), lock files (S3) and log file (S7) are file storage. Must go.
- Limit report request body up to 5 MB (controller:55).
- Email size limit: not checked (sendMail in mailer.mjs:48+).

## 8. Edge cases and unverified items

Business and data-integrity edge cases:
1. Shared store helper: `writeStore` (store 43-65) and `readStore`/`acquireLock` are used by other stores (see section 9). A schema move for S1 must not break them.
2. Client-supplied figures and emails in the limit report: `postLimitReportRun` builds `readFacilities` from `body.facilities` and `emailOf` from `body.emails` (limit-monitoring.controller.mjs:50-75). Same-day alerts (limit-monitor.mjs:319, 332-374) and their recipients therefore come from the browser, not from SAP. The EOD path reads SAP server side (limit-monitor.mjs:93-97, 173-199). The `asOf` body value (controller:57-60) keys the alert date but the figures and emails are the posted ones. Store must mark the source of each same-day figure and recipient. High-impact item for the owner.
3. Same-day alerts have no `customerNo` check against SAP's email: the email is the posted one, and `externalId` is taken from the posted `externalIds` (controller:65-67), validated only as PORTAL-<digits>.
4. Report run re-sends a "Not sent" alert on every report run (limit-monitor.mjs:365-368), appending attempts each time. Unbounded growth per alert.
5. Limit config `consecutiveDays` is 1 in the file (config:44) while the business rule is 3 (config comment line 37-38, rule header limit services:2-3). Testing value stored as config. Should be an explicit setting, not a default.
6. Collateral doc says the store is append-only and history is never rewritten (doc line 82; store header). Code does rewrite the event header and the event lines (services:239-255). History rows are append-only.
7. Orphan path (collateral-monitor.mjs:307-314) writes a history row without money fields and does not add `status` through statusOf; it sets `status` directly.
8. Event `recipient` written on every notice attempt (collateral-monitor.mjs:170), so the recipient email is stored on the event and on each notice. PII: masked for roles without full access (services:311-319, `eventView`). Mask rules are in the controller (not read).
9. `customerName` and `customerNo` copied into events, runs and alerts (services:101, 241; collateral-monitor.mjs:217; limit snapshots). Denormalized. If SAP's name changes, the store keeps the old name. Decide whether to keep a copy.
10. `drawdowns` copied per event (services:243) and the run's `results` copy loan figures. Denormalized, may drift.
11. Price and LTV are copied per line per event (services:172-187) and per snapshot line (limit services:60). Keep as history with the price date.
12. Money: rupees as JS floats, rounded to paise in the calculation (services:47-48, 186-196). SAP type: decimal with 2 decimals for money; quantity type unverified (T003 quantity).
13. `valuationDate` is the earliest line `priceDate`, not the run date (services:195). A stale price can make the valuation date older than the monitoring date. The schema must keep both.
14. `status` on events is derived but stored (statusOf), and is recomputed on every observe. Either store it or derive it in the SAP view; do not store both.
15. `pledgingStatus` label comes from `src/utils/pledging.js` (not read). Enum unverified.
16. `emailIssue` is set in notify (collateral-monitor.mjs:171, 173) but not declared in `openEvent`. Declare it in the schema.
17. `consecutiveDays` on alerts is the configured value at raise time (limit-monitor.mjs:243), not part of the breach key.
18. Days status `"failed"` records are replaced, so the reason for an earlier failure is lost.
19. Limit EOD alert kind absent: a migration must set Kind = "EOD" on existing rows.
20. Two separate notice stores for one customer: the collateral and limit monitors each write their own history and their own lock. Lock files are per store, so a collateral run and a limit run can overlap. Not a data bug, but affects shared SAP tables.
21. The customer-facing notice text and the recipient are not stored in full; the email body is sent, the portal gets the same HTML via emailCopy. Keep the HTML (or a DMS file reference) if the notice must be reproduced.
22. Unverified: `shortfall-email.mjs` and `limit-alert-email.mjs` (not read in full); `fsdb-rates.mjs` (price and time formats); `customer-finance.mjs` exposureOf (outstanding basis); `pledging.js` (labels); `sap/bp-details.mjs` (email source); `ledger.mjs` id() generator; `mailer.mjs` size limits; `approval-mail.mjs` pushPortalNotice shape; the screen `src/pages/CollateralShortfallPage.jsx` and the limit page (not read). Values in this report that depend on them are marked unverified.

## 9. Callers (grep results; not just the store files)

Monitoring store module (`server/workspace/collateral-monitoring-store.mjs`) functions and users:
- `readStore`, `writeStore`, `acquireLock`, `storeFile`:
  - `integrations/collateral-monitor.mjs` (52, 263, 269, 271, 372, 395, 498 for S1; 258 `acquireLock`).
  - `integrations/limit-monitor.mjs` (45, 186, 189, 214, 264, 283, 325, 374, 376, 442).
  - `integrations/customer-collateral.mjs:29, 148`: reads S1 for the journey's collateral (`monitoredLoan`, `statusOf`).
  - `controllers/refund-requests.controller.mjs:32, 52`: `writeStore` for refund requests (its own file `data/refund-requests.json`, 40).
  - `integrations/portal-details-requests.mjs:25, 55`: `writeStore` for customer details requests (file `data/customer-details-requests.json`, 44).
  - `workspace/portal-closure-store.mjs:22, 36`: `writeStore` for loan closure requests (file `data/portal-closure-requests.json`, 25).
  - Note: `writeStore` writes `version: 1` into those files and uses `rmSync` on failure (store 58-60). Those stores have their own `readX` functions (not read).
- Other portal stores (`portal-agreement-store.mjs`, `portal-drawdown-store.mjs`, `portal-loan-origin-store.mjs`, `portal-outbox-store.mjs`) only mention the module in comments and keep their own store; not read in full.
- `services/collateral-monitoring.mjs` functions used by: collateral-monitor.mjs (imports 36-50), `integrations/collateral-book.mjs:12` (`loansOf`), `controllers/collateral-monitoring.controller.mjs:24` (`EXPOSURE_NOTE`, `eventView`), `controllers/limit-monitoring.controller.mjs:22` (`maskEmail`), `integrations/limit-monitor.mjs:40` (`DELIVERY`, `configGaps`, `validEmail`).
- `services/limit-monitoring.mjs` functions used by: `integrations/limit-monitor.mjs:41` only.
- `integrations/collateral-monitor.mjs` exports used by: controllers (`bookOfParts`, `liveValuation`, `monitoringView`, `runCollateralMonitoring`), `integrations/collateral-valuation.mjs:10` (`liveValuation`), `integrations/limit-monitor.mjs:49` (`liveValuation`, `readMonitoringConfig`), `jobs/collateral-monitor.mjs:16`, `server/index.mjs:17, 54-57` (start function), `routes/sap-routes.mjs:66` (`getLiveValuation`), `controllers/collateral-live.controller.mjs`.
- `integrations/limit-monitor.mjs` exports used by: `controllers/limit-monitoring.controller.mjs:21` (`limitMonitoringView`, `notifyLimitReport`, `runLimitMonitoring`), `server/index.mjs:18, 57`.
- Routes: `routes/index.mjs:109-128`:
  - GET /api/collateral-monitoring (screen view: events, runs)
  - POST /api/collateral-monitoring/live-value
  - POST /api/collateral-monitoring/run
  - GET /api/limit-monitoring/eod
  - POST /api/limit-monitoring/eod/run
  - POST report run (controller `postLimitReportRun`), route not checked.
  - GET /api/collateral-monitoring/live in `routes/sap-routes.mjs:154` (live valuation, memory cache S8).
- Front end: `src/api/endpoints.js:58-64`, `src/local-api/node/fs.js:49` (mentions the atomic-write pattern, probably a local dev stand-in; not read), `src/pages/reports/limitMonitoring/*.js`, `src/pages/LimitMonitoringPage.jsx`, `src/pages/reports/LimitMonitoringReport.jsx`, `src/App.jsx` (not read in full).
- Tests that depend on file layout: `tests/collateral-monitoring.test.mjs`, `tests/limit-monitoring.test.mjs`, `tests/collateral-live-valuation.test.mjs`, and browser specs. Not read in full.
- Permissions: `services/permissions.mjs:91` (`collateralMonitorView`, `collateralMonitorRun`, `collateralMonitorEmails`).
- Config readers: only collateral-monitor.mjs and limit-monitor.mjs read `config/collateral-monitoring.json`.

## 10. Proposed SAP target (new tables only; no T020-T022 numbers)

Existing ZFS_LAS_WEB_T0xx tables are not proposed for these stores: none of them holds monitor events, runs or alerts (the design doc says SAP has no table for it). The monitor's INPUTS are existing SAP reads (T003 sanction lines, T008 dues, business partner email), and they stay as reads. The doc's proposal (COLLATERAL-MONITORING.md:105-109: T020/T021/T022) is superseded here by the NEW-G names because this task forbids T020-T022. Owner to reconcile with the doc.

| Target | Replaces | Key | Columns (JS field to SAP field, type) |
|---|---|---|---|
| NEW-G-1 Shortfall event header | S1 `events[]` (1.1) | Zbukrs + EventId | EventId (CHAR 30, from `id`); Zbukrs (`companyCode`); LoanKey; SrNo; SanctionNo; CustomerNo (padded); CustomerName; OpenedOn, OpenedAt, OpenedRunId; Status (CHAR 20, enum 3.1); InitialNotifiedAt, LastNotifiedAt, LastNotifiedOn; NotifiedShortfall, Shortfall, Outstanding, OutstandingPrincipal, CurrentValue, EligibleValue (DEC 15,2); ValuationDate, MonitoringDate; LastRunId; PledgingStatus; Failure (text); ResolvedAt, ResolvedOn, Resolution; RecipientEmail, RecipientSource, RecipientCheckedAt; EmailIssue. Index: (Zbukrs, SrNo, ResolvedAt) for the open event lookup |
| NEW-G-2 Event line | 1.2 `lines[]` | EventId + LineNo (or Seq) | LineNo, Security (class), Name, Isin, Quantity (DEC), Price (DEC), PriceTime, PriceTimeIst, PriceDate, LtvPercent, LtvSource (enum), Value, Eligible |
| NEW-G-3 Event notice | 1.3 `notifications[]` | EventId + NoticeId | NoticeId (CHAR 8), Type, Recipient, AttemptAt, MonitoringDate, RunId, Shortfall, Status, MessageId, Reason (text), Error (text). Add PortalResult if portal outcome is to be kept (the collateral code does not keep it today) |
| NEW-G-4 Event history | 1.4 `history[]` | EventId + Seq (desc) | RunId, Date, At, Complete, Outstanding, OutstandingPrincipal, CurrentValue, EligibleValue, Shortfall, Change, ValuationDate, Failure, Note. Money fields nullable (orphan rows) |
| NEW-G-5 Event drawdown | 1.5 `drawdowns[]` | EventId + Seq | SrNo, Deal, Status |
| NEW-G-6 Monitor run | S1 `runs[]` (1.6) | RunId | DateKey, Trigger, RunBy, StartedAt, FinishedAt, Status (enum 3.3), EmailsEnabled, counts (LoansCount, Sufficient, Shortfall, Resolved, Failed, Errors, Accepted, NotSent, SendFailed) |
| NEW-G-6b Run error | 1.6 `errors[]` | RunId + Seq | Text |
| NEW-G-7 Run result | 1.7 `results[]` | RunId + Seq | LoanKey, SrNo, SanctionNo, CustomerNo, CustomerName, Outcome, EventId, Outstanding, EligibleValue, Shortfall, NoticeType, NoticeStatus, Error. Index: (LoanKey, RunId) |
| NEW-G-8 Monitor audit | S1 `audit[]` (1.8) | AuditId (CHAR 30) | At, Actor, Action, Entity, Detail. Check first whether services/ledger.mjs already persists to an SAP table; reuse it if so (unverified) |
| NEW-G-9 EOD day | S2 `days[]` (1.9) | DateKey | Status (enum 3.4), RunId, CapturedAt, Reason, Errors (text) |
| NEW-G-10 EOD facility snapshot | 1.10 `snapshots{}` | DateKey + FacilityKey | FacilityId, SanctionNo, CompanyCode, SrNo, CustomerNo, CustomerName, ApplicationId, SanctionAmount, Outstanding, UpdatedMaxLoan, CurrentLtv (DEC), Complete, Reason |
| NEW-G-11 Snapshot line | 1.11 `lines[]` | DateKey + FacilityKey + Seq | ClassId, Isin, Quantity, Price, Ltv, MaxLoan, PriceDate, ValuedAt |
| NEW-G-12 Limit alert | 1.12 `alerts[]` | AlertId | Kind (EOD default, sameDay), FacilityKey, FacilityId, SanctionNo, CompanyCode, SrNo, CustomerNo, CustomerName, SanctionAmount, Outstanding, CurrentLtv, ConsecutiveDays, WindowStart, WindowEnd, RaisedOn, RaisedAt, RunId, RaisedBy (sameDay only), Status (enum 3.5), BreachKey (EOD only), ValueSource (sameDay: posted vs SAP). Index: (FacilityKey, WindowStart), (Kind, FacilityKey, RaisedOn), (Status) |
| NEW-G-13 Alert window day | 1.13 `window[]` | AlertId + Seq | Date, SanctionAmount, Outstanding, UpdatedMaxLoan, CurrentLtv |
| NEW-G-14 Alert attempt | 1.14 `attempts[]` | AlertId + AttemptId | At, Date, RunId, Recipient, Status, MessageId, Reason, Error, PortalResult (text or JSON; only when accepted) |
| NEW-G-15 Limit run | S2 `runs[]` (1.15) | RunId | Date, Trigger, RunBy, StartedAt, FinishedAt, Captured, Status (derived) |
| NEW-G-16 Limit run item | 1.15 `results[]`, `sent[]`, `errors[]` | RunId + ItemKind + Seq | FacilityKey, FacilityId, SanctionAmount, Outstanding, UpdatedMaxLoan, Due, Reason, AlertId, Raised, Error; or AlertId, Status, Recipient, Reason |
| NEW-G-17 Run lock | S3 `<store>.lock` | LockKey (store name) | Owner, Pid, LockedAt. Prefer an SAP enqueue (lock object) over a table row, so a dead process does not leave a stale row |
| NEW-G-18 Monitor config | S5 file | ConfigKey | Key/value (JSON text) for scheduler, reminders, escalation, email footer, limitMonitoring. The e-mail footer's contact row is personal data: owner to confirm |

Not stored in SAP:
- S4 temp files: no target (SAP transactions).
- S7 log file: move to the SAP application log (owner to choose).
- S8 `live` 60 s cache (collateral-monitor.mjs:432-433, 566-576): remove or keep only in SAP; it is a cache, which AGENTS.md forbids outside SAP.

Attachments (email HTML, attachments): none stored by this scope itself. If the notice HTML is kept, store it in SAP DMS with a tracked row (new table, owner to choose NEW-G-19).

## 11. Recommendations for the owner (short)

1. Decide the number convention (padded vs unpadded) before creating NEW-G-1 keys.
2. Resolve the report-run client-supplied figures and recipients (controller:50-75): either read SAP server side or record the source per alert.
3. Replace the whole-file rewrites with per-row SAP updates, and write the attempt row before sending (or use a status "Sending" to detect a crash between send and save).
4. Decide retention for events, runs, days and alerts (none today; limit runs capped at 200 silently).
5. Set `limitMonitoring.consecutiveDays` explicitly (config:44 is 1; business rule 3).
6. Move the 60 s live cache and log and temp files out of the file system (AGENTS.md).
7. Confirm the doc's T020-T022 proposal is replaced by NEW-G names, and update COLLATERAL-MONITORING.md lines 103-109.

Report written from read-only inspection. No repo files were edited. Items marked "unverified" were not read.
