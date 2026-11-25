# Schema report: Loan Closure stores (scope "closure", new-table prefix NEW-B)

Repo root: `C:/Users/FSL153 Rakshit/Projects/Loans-Against-Securities`. Paths below are relative to `server/` unless they start with `src/`, `config/`, `docs/`, `data/`, `tests/`, `.env`.
Read-only analysis. No repo files were edited.

## 0. Stores in scope and where they live

| # | Store | Where it lives today | Violates AGENTS.md (SAP only)? |
|---|---|---|---|
| S1 | Customer Loan Closure request store | `data/portal-closure-requests.json` (default; `PORTAL_CLOSURE_STORE` overrides), `workspace/portal-closure-store.mjs:25`. File does NOT exist in this checkout. | Yes: JSON file in `data/` |
| S2 | SAP closure row (T021) + security lines (T022) | SAP service `lasClosure` (`config/sap-services.json:276-282`, table text "ZFS_LAS_WEB_T021 + ZFS_LAS_WEB_T022"). Read/written by `integrations/sap/loan-closure.mjs`. | No (already SAP) |
| S3 | Dev simulation of S2 + TPI unpledge | `data/closure-simulation.json` at REPO ROOT (`integrations/sap/closure-sim.mjs:23` resolves `../../../data/` from `server/integrations/sap/`). Git-ignored (`.gitignore:3`). Exists, 3618 bytes, dated Nov 18, holds 4 rows (company 9990, closures 0000000001 Completed, 02/03/04 Pending). | Yes: JSON file in `data/`. Dev only (`CLOSURE_SIMULATION`). |

Note: the scope said `data/closure-simulation.json` relative to `server/`. It is actually repo-root `data/`. Also `.env:68` sets `CLOSURE_SIMULATION=steps` and `.env:69` `VITE_CLOSURE_SIMULATION=off`, so in this checkout the closure ROWS are SAP's own (S2), and only the outside steps are simulated (`docs/LOAN-CLOSURE.md:131`). S3 is therefore only used when CLOSURE_SIMULATION is `on` or `force`, or when a steps-mode run simulates TPI/sale/email/DMS (`closure-processor.mjs:194-214`, unpledge file state).

Related but not a store: `services/portal-closure-ref.mjs` (pure link logic, no storage). Its link lives inside S2 (T021 `ZinitRemarks`), not in S1.

---

## 1. S1: Customer closure request store (`workspace/portal-closure-store.mjs`, `integrations/portal-closures.mjs`)

### 1.1 File shape (documented at `workspace/portal-closure-store.mjs:7-10`)

File wrapper: `{ requests: [...], version: 1 }`. `writeStore` (`workspace/collateral-monitoring-store.mjs:43-63`) spreads the data and adds `version` (STORE_VERSION=1, line 25). Reads tolerate a missing file (`:28` returns `{requests: []}`), and a corrupt file throws DomainError 500 (`:33`), never a reset.

Request record, as written by `createPortalClosure` (`integrations/portal-closures.mjs:251-262`) and `makerPortalClosureAction` (`:344-348`):

| Field | JS type | Max length / validation | Required | Default | Written at |
|---|---|---|---|---|---|
| `id` | string | `CR-` + 8 chars from `randomUUID().slice(0,8).toUpperCase()` (`:252`); pattern used by the link regex `CR-[A-Z0-9]{8}` (`services/portal-closure-ref.mjs:8`). No uniqueness check. | yes | none | 252 |
| `proposalId` | string | from `p.id` (facility id, e.g. "1000/123"; the id is a pair `Zbukrs/Zsrno` per the SAP mapping, `closure.mjs:56`) | yes | none | 253 |
| `companyCode` | string | `text(p.companyCode)`, length unknown (SAP Zbukrs CHAR4 per `loan-closure.mjs` key comment, `:10` "key Zbukrs (4)") | yes | "" | 254 |
| `sanctionNo` | string | `unpadded(p.sanctionNo)`, no leading zeros; length unknown | yes | "" | 255 |
| `partner` | string | `unpadded(partner)`; partner from `findSapCustomerForApplication` (`:256`) | yes | "" | 256 |
| `portalId` | string | `portalIdOf(body.portalId)` (`:231`); validated in `integrations/portal-drawdowns.mjs` helper (not read) | yes | none | 257 |
| `note` | string | `noteOf`: strip control chars, collapse whitespace, slice to `MAX_NOTE`=200 (`:227`, `:59`). Non-string rejected `:234`. | no | "" | 258 |
| `status` | enum string | `"Requested"` \| `"Declined"` (`CLOSURE_REQUEST_STATUS`, `workspace/portal-closure-store.mjs:24`) | yes | "Requested" | 259, 344 |
| `requestedAt` | ISO-8601 string | `new Date().toISOString()` (`:250`) | yes | none | 260 |
| `history` | array of child rows | see 1.4 | yes | `[ {at, by:"customer portal", action:"Requested by customer", note?} ]` | 261 |
| `declinedBy` | string | `user.username` (`:345`), SAP-style user, not length-capped in code | only if declined | - | 345 |
| `declinedAt` | ISO-8601 string | `new Date().toISOString()` (`:343`,`:346`) | only if declined | - | 346 |
| `remarks` | string | decline reason: `remark.slice(0,500)` (`:347`); input required non-empty (`:338`) | only if declined | - | 347 |

Customer-facing `requestOf` (`:128-148`) and the maker view `makerPortalClosures` (`:271-308`) do not add stored fields; they derive from S1 + S2. In `makerPortalClosures` `partner` falls back to the workspace proposal (`:289`).

Also written on decline: `r.history.push({at, by, action:"Declined", note: remarks})` (`:348`). The fields `customerSafe` / `DomainError` are runtime only.

### 1.2 Keys, uniqueness, lookups and filters (SAP key candidates)

- Primary key: `id` (CR-XXXXXXXX). Looked up by `find(x => x.id === text(b.id))` (`:340`). No uniqueness enforced.
- Foreign link to facility: `proposalId` (`:223`, `:216`, `:203`, `:205`, `:221`, `:253`). Used for: customer scope (`ids.has(r.proposalId)` at `:216`), open-request lookup (`waitingRequestOf`, `workspace/portal-closure-store.mjs:39-40`; `openRequestOf` `:202-206`), and decline.
- Customer scope: `partner` (SAP business partner, `unpadded`), via `findSapCustomerForApplication` (`:45`, `:71`). The request itself is also scoped by `ownFacilities` (`:77`): proposals where `unpadded(p.partner) === partner` AND `sanctionNo` set.
- Secondary filters (all in-memory, no index): status = Requested (`:40`); "waiting" = Requested AND no linked closure (`:40`, `:280`); customer rows = proposalId in ownFacilities (`:216`); newest first by `requestedAt` (`:223`, `:307`).
- Linked closure lookup (S1 to S2): `closureOfRequest(r, closures)` (`services/portal-closure-ref.mjs:18-21`) = closures with same `proposalId` AND `requestIdOfClosure(c) === r.id` (parsed from SAP `initRemarks`, `:15`), min `closureNo`. This is the ONLY link between S1 and S2. Cross-store join by string match on `ZinitRemarks`.
- Recommended SAP keys: `REQUEST_ID` (CHAR10, or CHAR8 + prefix), secondary index on `(PROPOSAL_ID, STATUS)` for the waiting lookup, index on `PORTAL_ID` for customer lists, and index on `PARTNER`.

### 1.3 Status / enum values and allowed transitions

Request status (S1), `CLOSURE_REQUEST_STATUS` (`workspace/portal-closure-store.mjs:24`):
- `Requested` -> `Declined` (maker decline, `portal-closures.mjs:344`, only while `Requested` and no linked closure, `:342`)
- `Requested` -> (stays `Requested`) when maker runs closureInitiate with the mark. The request is "closed" by the existence of a linked closure, not by a status change (see `statusOf` `:99-115` and `closureOfRequest`).
- `Declined` is terminal in code. No path back to `Requested`. Unverified: no code reads a declined request for re-open.

Customer-facing status (derived, `CUSTOMER_STATUS` `:60`, `statusOf` `:99-115`):
- "Pending with Maker" (no closure, or SAP closure status `04` returned)
- "Pending with Checker" (SAP `01` pending)
- "Approved" (SAP `02` running or `05` completed)
- "Rejected" (request Declined, or SAP `03` rejected)

SAP closure status codes (S2, `services/closure.mjs:18-25`), used by S1 derivation:
- `01` Pending (CLOSURE_CODE.pending) -> CLOSURE_STATUS.pending
- `02` Approved (CLOSURE_CODE.approved) -> CLOSURE_STATUS.running
- `03` Rejected
- `04` Returned (pushback to maker)
- `05` Completed
- Decision mapping `DECISION_CODE` (`closure.mjs:35`): Approve->02, Reject->03, Pushback->04.
- Unverified: the transition `05` is set by `closure-processor.mjs` (not read in full). Transitions 04 -> 01 (maker re-initiates a pushed-back closure) not verified in code.

Step status codes (S2 step fields): `STEP_CODE` pending 01 / running 02 / done 03 / failed 04 (`closure.mjs:26`, `:27` STEP_OF).

### 1.4 Arrays / nested structures -> child tables

`history` (S1), elements `{ at, by, action, note? }`:
- `at` ISO string; `by` = "customer portal" or the LAS username (`:261`, `:348`); `action` one of: "Requested by customer", "Declined" (raw values; the customer sees `CUSTOMER_ACTION` mapping `:118`); `note` up to 200 for request note, up to 500 for decline remark (`:261`, `:348`, and `:347`).
- Proposed child table NEW-B-2: `REQUEST_ID` (FK), `SEQ` (NUMC 4), `AT` (timestamp), `BY` (CHAR12), `ACTION` (CHAR30), `NOTE` (CHAR500). Keep history append-only.

Lines (S2, T022) are the only other nested structure, covered in section 2.4.

### 1.5 Lifecycle, retention, idempotency, concurrency

- Create: `createPortalClosure` (`:230-267`). Checks in order: facilityId regex `^[\w-]{1,40}$` (`:233`), note type (`:234`), partner set up (`:236`, `customerOf` `:70-74`), facility owned and `stage === 80` (active, `:239-241`), no open request, no open closure (`:243`), SAP dues check via `readCheck` (`:244-246`), re-read store and re-check open request (`:248-249`), then `unshift` and `saveClosureRequests` (`:263-264`).
- Update: decline only (`makerPortalClosureAction` `:334-352`). No other edits to S1 fields.
- Delete: none in code. Retention: none. Records are kept forever (no TTL, no archive).
- Idempotency: none. A retried POST by the portal creates a second request (new `CR-` id) unless blocked by the open-request check (`:243`, `:249`). The duplicate check is by facility, so a retry after success gets 409 "already in progress" (fine), but a retry after a network failure before save may create a new request on a second attempt. Not verified against the portal client.
- Concurrency:
  - Create: the second store read at `:248` runs after the SAP await at `:244`, and the save at `:264` follows with no await in between, so two creates in the same process cannot both pass. This is in-process only: no file lock, no cross-process guard. Multi-process (two backend instances) would be a last-write-wins race. Unverified whether the backend ever runs more than one process.
  - Decline: `makerPortalClosureAction` reads the store at `:339`, then `await deps.loadWorkspace()` at `:342`, then mutates `r` and saves `data` at `:349`. A `createPortalClosure` that saves in that window is overwritten (LOST UPDATE). Two concurrent declines of the same request can both pass the status check, and the last save wins. Also a maker Initiate (SAP POST, `loan-closure.mjs:123`) can happen between the check at `:342` and the save, so a request can be declined while a closure exists. Recommend a row-level update (`UPDATE ... WHERE STATUS = 'Requested'`) or an ETag on the request row.
  - Mitigation in SAP path: the maker's Initiate writes `ZinitRemarks` carrying the request id (`ClosureSection.jsx:100`, `markedRemark`), which is an SAP write, so the link is durable even if S1 is lost.
- Failure mode: `readClosures` failing returns `[]` silently (`workspace/sap-workspace.mjs:414-421`, `SAP_CLOSURE_READ_FAILED`). Then `s.closures = []`, so every request has no `closureOfRequest` match and reads as "Pending with Maker" (`statusOf` `:102`) even when the maker has already initiated. `waitingRequestOf` (`:39-40`) then also returns true, so `closureOptions` (`:183`) reports the facility eligible (no in-flight request) and `createPortalClosure` (`:243`, `:249`) accepts a second request while SAP holds a closure. Maker `makerPortalClosureAction` (`:342`) would also accept a decline for a request whose closure exists in SAP. HIGH severity edge case.
- Store corruption: a corrupt JSON file makes every portal read 500 (`:33`). No backup/rotate in code. `docs/LOAN-CLOSURE.md:200` says "back it up like the other portal stores".

### 1.6 Volume, files, size limits

- Volume: unknown. Expected small (one request per active facility per closure). The whole file is read and rewritten on every create/decline/list (`readClosureRequests`, `writeStore` with fsync). A JSON file scales linearly with all requests, so the list cannot be paged.
- Files/blobs: none stored in S1. Closure documents (letter, certificate) are DMS refs in S2 (`ZdmsRef`, `ZdmsCert`, `closure.mjs:67-68`); the S1 store has no attachments.
- Size caps in code: `note` 200 (`:59`, `:227`), `remarks` 500 (`:347`), history note as above, `id` fixed 11 chars.

### 1.7 Proposed SAP target for S1

Propose NEW tables (none of the existing T0xx stores hold a customer request before a closure exists; T021 is created only at Initiate, so it cannot hold the request):

- NEW-B-1 `ZFS_LAS_CLOSREQ` (request header), one row per customer request:
  - `REQUEST_ID` CHAR10 KEY (format CR-XXXXXXXX fits in 11 chars: use CHAR11, or drop the `CR-` prefix and keep the 8 chars)
  - `PROPOSAL_ID` CHAR? (facility key; mirrors `Zbukrs/Zsrno`), `COMPANY_CODE` CHAR4, `SANCTION_NO` CHAR (length from T-sanction table, unverified), `PARTNER` CHAR10 (business partner, unverified length), `PORTAL_ID` CHAR (length unverified)
  - `NOTE` CHAR200, `STATUS` CHAR10 (`Requested` / `Declined`) or a 2-char code, `REQUESTED_AT` timestamp, `DECLINED_BY` CHAR12, `DECLINED_AT` timestamp, `REMARKS` CHAR500
  - Secondary index: (PROPOSAL_ID, STATUS) for the waiting lookup; index on PARTNER for the customer list.
- NEW-B-2 `ZFS_LAS_CLOSREQH` (request history child, see 1.4): KEY `REQUEST_ID`, `SEQ` NUMC4, `AT`, `BY` CHAR12, `ACTION` CHAR30, `NOTE` CHAR500.
- Link to S2 (optional improvement, existing table): add `ZCUST_REQ_ID` CHAR11 to ZFS_LAS_WEB_T021 next to `ZinitRemarks`. This replaces parsing the request id out of free text (`portal-closure-ref.mjs:8`) and makes `closureOfRequest` a key lookup. Keep `ZinitRemarks` for the human text.
- Do not use T020-T022 numbers for new tables (the rule). The closure tables are T021/T022 already, so the new request tables are NEW-B-1 and NEW-B-2 as above.

---

## 2. S2: SAP closure row (T021) and security lines (T022) via `integrations/sap/loan-closure.mjs`

Service `lasClosure` (config/sap-services.json:276-282). Entity sets `LasClosure` (T021, key `Zbukrs` + `ZclosureNo`) and `LasClosureLine` (T022, key `Zbukrs` + `ZclosureNo` + `ZlineNo`). Contract header comment `loan-closure.mjs:8-21`.

### 2.1 T021 header fields (ZFS_LAS_WEB_T021)

Types marked "inferred" are not declared in code; they are inferred from usage. Lengths from code where stated.

| Field | Read/written by | Type (JS / SAP inferred) | Max / validation | Required | Default | Where |
|---|---|---|---|---|---|---|
| `Zbukrs` | write POST `:102`; key `:38`; read `closure.mjs:55` | string / CHAR4 | 4 (key comment `:10`) | yes | - | `loan-closure.mjs:102` |
| `ZclosureNo` | key; numbered by SAP on create (`closure-sim.mjs:77-79`) | string / CHAR10 zero-padded | 10 | yes (SAP-assigned) | SAP | `:129` (returned), `:137` |
| `Zsrno` | write `:103` from `p.sapSrNo`; read `closure.mjs:56` (proposalId = Zbukrs/Zsrno) | string / inferred CHAR (SAP Request Id) | not in code | yes | "" | `:103` |
| `ZsanctionNo` | write `:104`; read `closure.mjs:57` (unpadded) | string / inferred CHAR | not in code | yes | "" | `:104` |
| `Zcustomer` | write `:105` (`p.partner`); not read by closureFromSap | string / inferred CHAR (BP) | not in code | yes | "" | `:105` |
| `Zstatus` | write `:106` (01); PATCH `:161`; read `closure.mjs:58` (STATUS_OF) | string / CHAR2 (01..05) | enum per `closure.mjs:18` | yes | "01" | `:106`, `:161` |
| `ZinitRemarks` | write `:107` (`b.reference`, slice 200); read `closure.mjs:64` (initRemarks), `portal-closure-ref.mjs:15` | string / CHAR200 | 200 (`:107`, and `markedRemark` `portal-closure-ref.mjs:12` cap 200) | no | "" | `:107` |
| `ZinitBy` | write `:108` (sapUser, max 12); read `closure.mjs:59` (lowercase) | string / CHAR12 | 12 (`:36`) | yes | - | `:108` |
| `ZinitOn` | write `:109` (`today()`, YYYY-MM-DD, `validation.mjs:22`); read `closure.mjs:43` (stamp) | date / Edm.Date / DATS | 10 chars | yes | today | `:109` |
| `CreatedBy` / `CreatedDate` / `CreatedTime` | write `:110-112` (Edm.Date, time HH:MM:SS from `utcStamp` `:35`) | CHAR12 / DATS / TIMS | 12 / 8 / 8 | yes | - | `:110-112` |
| `ZapprBy` | PATCH on Approve only `:163`; read `closure.mjs:61` | CHAR12 | 12 | only on approve | - | `:163` |
| `ZapprOn` | PATCH on Approve only `:163` (`today()`) | DATS | 10 | only on approve | - | `:163` |
| `ZapprRemarks` | PATCH `:162` (`b.reference` slice 200) when non-empty; read `closure.mjs:62` as `remarks` | CHAR200 | 200 | no | - | `:162` |
| `ChangedBy` / `ChangedDate` / `ChangedTime` | PATCH `:164-166` (decision), `:194` (updateClosure), changed on every write | CHAR12 / DATS / TIMS | 12 / 8 / 8 | yes on write | - | `:164-166`, `:194` |
| `Z<Step>Status` | read `closure.mjs:46` (`STEP_OF`); written by processor via updateClosure | CHAR2 (01..04) | enum `closure.mjs:26-27` | no | "01" (pending) | `closure.mjs:46` |
| `Z<Step>Note` | read `closure.mjs:48`; written via updateClosure | CHAR (inferred) | unknown | no | "" | `closure.mjs:48` |
| `Z<Step>At` | read `closure.mjs:47` (`.slice(0,10)`) | DATS / CHAR10 | 10 | no | "" | `closure.mjs:47` |
| Steps: `ZpledgeStatus/Note/At`, `ZsaleStatus/Note/At`, `ZletterStatus/Note/At`, `ZcibilStatus/Note/At` | from `STEP_FIELDS` (`closure.mjs:30`): pledge->pledge, collateral->sale, documents->letter, cibil->cibil | see above | see above | no | 01 | `closure.mjs:30-32` |
| `ZmailedOn` | read `closure.mjs:66` as `mailedAt` (email idempotency) | DATS / CHAR10 | 10 | no | "" | `closure.mjs:66` |
| `ZdmsRef` | read `closure.mjs:67` as `letterDocNo` (DMS doc number) | CHAR (inferred) | unknown | no | "" | `closure.mjs:67` |
| `ZdmsCert` | read `closure.mjs:68` as `certificateDocNo` | CHAR (inferred) | unknown | no | "" | `closure.mjs:68` |
| `ZclosedOn` | in simulation rows only (`data/closure-simulation.json` keys); NOT read by closureFromSap | DATS (inferred) | 10 | no | - | S3 key list |

Notes:
- `closureFromSap` (`services/closure.mjs:42-82`) maps `Zstatus` via `STATUS_OF` and falls back to `pending` for unknown codes (`:58`). An unknown code silently becomes pending.
- `Zsrno` / `Zcustomer` / `ZsanctionNo` lengths are not declared in code. Cross-check against the T003/T021 DDIC before SAP sizing (see section 8).
- `ZinitRemarks` truncation: `slice(0,200)` at `:107` and `markedRemark` at `portal-closure-ref.mjs:12`. A customer note can be cut mid-word at 200 (`markedRemark` cuts the whole string, so the `CR-` id can never be cut, because it comes first; `CR-` + 8 + ": " = 12 chars, fine).

### 2.2 T021 keys, uniqueness, lookups and filters

- Key: `(Zbukrs, ZclosureNo)` (`:38`, `closurePath`). `ZclosureNo` is assigned by SAP as highest + 1 per company code (sim `closure-sim.mjs:77-79`, documented `loan-closure.mjs:10`).
- Lookups in code:
  - Single row: `closurePath` GET/PATCH (`:138`, `:150`).
  - Full list with lines: `$expand=_Lines` (`:42`). No `$filter`, so the whole table is read on every workspace load (`sap-workspace.mjs:414`).
  - Dues by company code: `$filter=Zbukrs eq '<code>'` on the allocation service, not T021 (`:61`).
  - Link to S1: string match `proposalId` + `initRemarks` (see 1.2).
  - Open closure per facility: `isOpenClosure` on `closures` (`services/closure.mjs` via `portal-closures.mjs:243`).
- Recommended SAP index: `(PROPOSAL_ID = Zbukrs+Zsrno, STATUS)`; secondary index on `ZCUST_REQ_ID` if the new link column is added (1.7).

### 2.3 T021 status, enums, transitions

- `Zstatus` codes (`services/closure.mjs:18-25`): 01 pending, 02 approved (LAS name "running"), 03 rejected, 04 returned, 05 completed.
- Transitions written by code:
  - Create at 01 (`loan-closure.mjs:106`).
  - 01 -> 02 / 03 / 04 by checker Approve / Reject / Pushback, guarded by `Zstatus` must still be 01 (`:151-152`), with `If-Match` ETag (`:168`, 412 handled `:170`).
  - Completed 05 is set by the closure processor (not read in full, unverified).
- Step codes 01 pending, 02 running, 03 done, 04 failed (`closure.mjs:26`).

### 2.4 T022 security lines (ZFS_LAS_WEB_T022, `_Lines` of T021)

Created in the deep POST (`loan-closure.mjs:113-121`), patched via `updateClosureLine` (`:202-206`), read in `closureFromSap` (`closure.mjs:70-81`).

| Field | Source | Type (inferred unless noted) | Max / rule | Default |
|---|---|---|---|---|
| `Zbukrs` (key) | from parent `:38` | CHAR4 | 4 | - |
| `ZclosureNo` (key) | from parent | CHAR10 | 10 | - |
| `ZlineNo` (key) | `String(i+1).padStart(8,"0")` (`:114`) | CHAR8 (zero-padded) | 8 | sequence from 1 |
| `ZcollLinenum` | `text(l.lineNo).padStart(8,"0").slice(-8)` (`:115`); read `closure.mjs:73` as `collLineNo` | CHAR8 | 8 | "" |
| `Zsecurity` | `l.securityClass` (`:116`); read `closure.mjs:74` | CHAR (security class, unverified length) | unknown | "" |
| `Zisin` | `l.isin` (`:117`); read `closure.mjs:75` | CHAR12 (inferred ISIN) | 12 typical, unverified | "" |
| `Zcurrency` | `p.currency \|\| "INR"` (`:118`) | CUKY5 | 5 | "INR" |
| `Zquantity` | `l.quantity` (`:119`); read `closure.mjs:76` as Number | QUAN/DEC (inferred) | not in code | null |
| `ZpurPrice` | `l.unitValue` when not null (`:120`) | DEC (inferred) | not in code | omitted |
| `ZtpiStatus` | read `closure.mjs:77` as `tpiStatus` (not written by Initiate) | CHAR2 (inferred) | unknown | "" |
| `ZsaleTransaction` | PATCH via `updateClosureLine` (processor); read `closure.mjs:78` | CHAR (deal id, inferred) | unknown | "" |
| `ZsaleStatus` | read `closure.mjs:79` via STEP_OF (01..04) | CHAR2 | enum `closure.mjs:26` | "01" |
| `ZerrorMsg` | read `closure.mjs:80` as `note` | CHAR (inferred, long text) | unknown | "" |

Line rules: `ZlineNo` is 1..N in order of `held` lines (`:99`, only lines with `transaction`, `:99`). `ZcollLinenum` is the facility's T003 collateral line number (`closure.mjs:73` comment). `updateClosureLine` uses `If-Match: "*"` (`:204`), so there is NO optimistic lock on lines (lost-update risk, see 2.5).

### 2.5 Lifecycle, retention, idempotency, concurrency (S2)

- Create: `initiateClosure` (`:96-133`): `checkInitiate` (`:97-98`), deep POST with lines (`:101-123`), POST response returns `ZclosureNo`. Not retried blindly: on 502/504 the caller is told "may or may not have been saved" (`:124-128`), and the read-back check (`readClosures` for an open closure, `:244-246` of portal-closures) guards a second Initiate.
- Decide: `decideClosure` (`:147-174`): readRow, status must be 01 (`:151`), PATCH with the row ETag (`:168`), 412 -> 409 (`:170`).
- Steps: `updateClosure` (`:186-199`): readRow then PATCH with ETag (`:195`), 412 -> 409 (`:197`). `updateClosureLine` (`:202-206`): PATCH with `If-Match: *` (no lock).
- Read: `readClosures` (`:41-44`), used by `sap-workspace.mjs:414` (catch -> []), `closure-processor.mjs:246`.
- Delete: none. Retention: not in this code. SAP retention policy unknown.
- Concurrency:
  - Header: optimistic (ETag). Good.
  - Lines: last-write-wins (`If-Match: *`, `:204`). Concurrent processors on the same line overwrite each other.
  - S2 vs S1 race: see 1.5 (decline vs Initiate).
  - Initiate race: two makers can POST two closures for one facility. `checkInitiate` uses the workspace list (may be stale), and SAP has no uniqueness on `(Zbukrs, Zsrno)`. Duplicate closures possible if the workspace is stale. Recommend a unique index on open closures per `Zsrno` or a check-and-insert in the RAP behaviour class.
- Failure modes: SAP error text is passed through `odataErrorMessage` (`:131`, `:141`, `:172`), so the message can contain SAP internals shown to the user.

### 2.6 Volume and blobs

- T021: one row per facility closure, lifetime (a closure may fail and be re-initiated; `closureNo` keeps growing). Volume unknown.
- T022: one row per held collateral line of the closure.
- Blobs: none in T021/T022. The letter and certificate are DMS document numbers (`ZdmsRef`, `ZdmsCert`), i.e. files in the DMS (AGENTS.md: DMS must be used; track via SAP tables). Size limits of DMS objects unknown (not in scope).
- Email idempotency: `ZmailedOn` (`closure.mjs:66`) prevents a second customer mail after a retry.

### 2.7 Proposed SAP target for S2

- Existing tables, no new table: ZFS_LAS_WEB_T021 (header) and ZFS_LAS_WEB_T022 (lines), already in `config/sap-services.json:277-278`.
- New columns proposed (see 1.7): `ZCUST_REQ_ID` CHAR11 on T021 (the customer request link), so `closureOfRequest` becomes a key lookup and the `ZinitRemarks` parse is not needed.
- Suggested fixes to the existing shape:
  - T021 `Zstatus` CHAR2 with a DDIC domain for 01..05 (unknown codes fall through to pending, `closure.mjs:58`).
  - T021 `Zsrno` / `ZsanctionNo` / `Zcustomer` lengths to be fixed in the DDIC (not declared in code).
  - T022 `ZlineNo` / `ZcollLinenum` CHAR8 are already fixed by code.
  - Add an ETag / change counter on T022 so `updateClosureLine` can use `If-Match` instead of `*`.

---

## 3. S3: Dev simulation (`integrations/sap/closure-sim.mjs`, file `data/closure-simulation.json`)

- Purpose: stand-in for `lasClosure` when `CLOSURE_SIMULATION` is `on` (no real service) or `force` (`closure-sim.mjs:1-17`, `registry.mjs:29,57`, `client.mjs:37,89,102`). Also TPI unpledge stand-in (`:108-125`).
- File: `FILE` = `CLOSURE_SIM_FILE` env or `<repo>/data/closure-simulation.json` (`:23`). Git-ignored (`.gitignore:3`).
- Shape (from the current file): `{ closures: [...], unpledge: { [srNo]: epochMs }, version: 1 }`. Each closure row has the T021 field names (`ZinitRemarks`, `ZinitBy`, `ZinitOn`, `CreatedBy`/`CreatedDate`/`CreatedTime`, `ZclosureNo`, `__v` (ETag counter, not SAP), `_Lines`, `ZapprBy`, `ZapprOn`, `ChangedBy`/`ChangedDate`/`ChangedTime`, `Z<step>Status/Note/At`, `ZmailedOn`, `ZdmsRef`, `ZdmsCert`, `ZclosedOn`). Each line: `ZlineNo`, `ZcollLinenum`, `Zsecurity`, `Zisin`, `Zcurrency`, `Zquantity`, `ZpurPrice`, `Zbukrs`, `ZclosureNo`, `__v`, `ZsaleTransaction`, `ZsaleStatus`, `ZerrorMsg`. `ZtpiStatus` is not present in the sim lines (so the sim and the real code differ: code reads it at `closure.mjs:77`).
- Keys: `(Zbukrs, ZclosureNo)` (`:85`, `:98`). Numbering: highest + 1 per company code (`:77-79`).
- Lifecycle: POST create (`:74-84`), PATCH row with If-Match ETag (`:88-94`, 412 at `:90`), PATCH line with no lock (`:97-104`). No delete.
- Persistence: `save()` writes the whole state with `writeFileSync` (`:38-41`), NOT atomic (no tmp + rename, no fsync). `load()` swallows a parse error and resets state to empty (`:29-34`), so a torn write silently empties all dev closures. Single-process cache `state` (`:26`).
- Unpledge: `unpledge[srNo] = Date.now()` once (`:112-116`), status flips to Unpledged after `CLOSURE_SIM_UNPLEDGE_SECONDS` (default 20, `:109`, `:120-125`).
- Volume: dev only, 4 rows in the current file.
- Files/blobs: none.
- Proposed SAP target: none for production. If the dev system must keep simulated rows, use a dev-only SAP table (NEW-B-3) with the same shape as T021/T022 plus `UNPLEDGE_SR_NO` and `UNPLEDGE_AT` (timestamp), or drop the simulation once SAP's service is live (`.env:68` shows `steps` already uses real rows). Note: this file violates AGENTS.md (data/*.json), so it should not carry real data. Flag for the team.

---

## 4. Callers (grep results, not just the store file)

S1 (`portal-closure-store.mjs`):
- `integrations/portal-closures.mjs:32` imports `readClosureRequests`, `saveClosureRequests`, `waitingRequestOf`, `CLOSURE_REQUEST_STATUS`; uses at `:177`, `:213`, `:242`, `:249`, `:264` (save), `:274`, `:339`, `:349`.
- `tests/portal-closures.test.mjs:19` (reads store), `:13` sets `PORTAL_CLOSURE_STORE`.
- `docs/LOAN-CLOSURE.md:200` documents the file.

S1 link helpers (`services/portal-closure-ref.mjs`):
- `integrations/approval-mail.mjs:20,710` (closureRefOf for mail ref).
- `integrations/event-notices.mjs:19,177,207`.
- `integrations/portal-events.mjs:40,422` (closureRefOf: a customer's request id as notice ref).
- `src/modals/details/ClosureSection.jsx:13,84-100` (markedRemark in browser: Initiate carries the request id).
- `tests/portal-closures.test.mjs:15`.

Controller and routes:
- `controllers/customer-portal-closures.controller.mjs` (routes registered in `routes/index.mjs:77,209-211,236-237`).
- `src/api/endpoints.js:190`, `src/pages/ClosurePage.jsx:42` (read again on closure change).

S2 (`loan-closure.mjs`):
- `controllers/closure.controller.mjs:3,22,37` (`readFacilityCheck`, `readClosureReady`).
- `integrations/sap/customer.mjs:92,803-808` (`decideClosure`, `initiateClosure`, `readFacilityCheck`) from the command path (`controllers/command.controller.mjs:85`).
- `integrations/closure-processor.mjs:34,234-235,246` (`readClosures`, `updateClosure`, `updateClosureLine`).
- `workspace/sap-workspace.mjs:36,414-421` (`readClosures`, catch -> []). This is the fallback in 1.5.
- `tests/closure-simulation.test.mjs:16`, `tests/loan-closure-sap.test.mjs:10,260-268`.

S3 (`closure-sim.mjs`):
- `integrations/sap/client.mjs:9,37,89,102` (simulate wiring).
- `integrations/sap/registry.mjs:29,57`, `integrations/sap/sap-core.mjs:157`.
- `controllers/frontend-services.controller.mjs:17,26,120-121` (`POST /api/svc/closure-sim`, `routes/index.mjs:99`), gated by `closureSimulationMode`.
- `integrations/closure-processor.mjs:39,194-214,201-202` (`simulatedPledgingList`, `simulatedRequestUnpledge`, `closureStepsOnly`).
- `src/local-api/browser/sap-client.js:39,64-65`.
- `tests/closure-simulation.test.mjs:13-15` (CLOSURE_SIM_FILE to a temp file).

## 5. Portal write-scope note (not a store, but affects S1/S2)

`integrations/sap/client.mjs:136-140` shows the portal's SAP write allow-list (`LOAN_WRITE_PATHS`, `DRAWDOWN_WRITE_PATHS`). No LasClosure path is in the portal allow-list, so the customer's request never writes SAP (consistent with 1.7: the customer request is S1 only). Verified only for the two arrays shown.

## 6. Edge cases and unverified items (summary)

1. SAP closure read failure silently returns `[]` (`sap-workspace.mjs:414-421`). With no closure data, a request reads "Pending with Maker", a facility is eligible for another request (`portal-closures.mjs:183,243,249`), and a maker decline is accepted (`:342`). Duplicate closures possible. HIGH.
2. Lost update in `makerPortalClosureAction`: store read at `:339`, `await` at `:342`, save at `:349` of a stale snapshot. A concurrent create or decline is overwritten. MEDIUM-HIGH.
3. S1 file is in `data/` and not in SAP (AGENTS.md violation). Must move to NEW-B-1/NEW-B-2 (section 1.7).
4. The S1-S2 link is parsed from free text (`portal-closure-ref.mjs:8`, `ZinitRemarks`), 200-char cap; a rename of the remark text breaks it. Recommend `ZCUST_REQ_ID` on T021.
5. `ZtpiStatus` is read (`closure.mjs:77`) but not in the sim rows: sim and code differ.
6. `ZclosedOn` exists in the sim rows only; not read by code. Confirm whether SAP has it.
7. Field lengths for `Zsrno`, `ZsanctionNo`, `Zcustomer`, `Zsecurity`, `Zisin`, `ZdmsRef`, `ZdmsCert`, `Z<Step>Note`, `ZerrorMsg`, `ZtpiStatus`, `ZsaleTransaction`: not declared in code. Need DDIC.
8. `today()` (`services/validation.mjs:22`) is UTC (`toISOString`), but its comment (`:23-24`) says the bank's time zone is used for stamps. Date fields `ZinitOn`/`ZapprOn` (`loan-closure.mjs:109,163`) may be off by a day near midnight IST. Unverified which one the screens expect.
9. `customer-portal-closures` controller uses `forCustomer` (`controllers/customer-portal-drawdowns.controller.mjs:39-47`), which hides SAP errors as a 503 for the customer. Fine.
10. `closureOptions` makes one SAP dues read per active facility (`portal-closures.mjs:179-197`), no batching. Volume risk when many facilities.
11. The S1 request `id` has no uniqueness check (`:252`). 8 hex chars, so a collision is rare but possible.
12. Request decline remark (500) and ZapprRemarks (200) differ in cap: a decline reason is stored in S1 up to 500 chars, but the customer's note reaching SAP is capped at 200 (`markedRemark`). No loss of the decline text (it stays in S1 and is not sent to SAP).

## 7. Proposed NEW tables (summary)

- NEW-B-1 `ZFS_LAS_CLOSREQ`: customer closure request header (section 1.7). Key `REQUEST_ID`. Index (PROPOSAL_ID, STATUS), (PARTNER), (PORTAL_ID).
- NEW-B-2 `ZFS_LAS_CLOSREQH`: request history child, key (REQUEST_ID, SEQ).
- NEW-B-3 (dev only, optional): simulated closure rows and unpledge, only if SAP dev must hold them. Otherwise none.
- Existing table change: add `ZCUST_REQ_ID` to ZFS_LAS_WEB_T021 (link), and an ETag or change counter on ZFS_LAS_WEB_T022.

## 8. What to verify with the SAP team

- DDIC lengths and domains for T021/T022 fields listed in 2.1 and 2.4 (unknown lengths marked).
- Whether `Zsrno` equals the facility's `sapSrNo` and whether `proposalId` = `Zbukrs/Zsrno` is unique (`closure.mjs:56`, `portal-closures.mjs:239`).
- Whether SAP enforces one open closure per facility. If not, the Initiate race in 2.5 stands.
- Timestamp and timezone for `ZinitOn` / `ZapprOn` / `ChangedDate` (UTC vs bank time).
- Retention policy for closed closures and for S1 declined requests.
- Whether a second backend process ever runs (affects the S1 in-process guarantees in 1.5).
