# Schema report: "requests" scope (new-table prefix NEW-E)

Paths below are relative to `C:/Users/FSL153 Rakshit/Projects/Loans-Against-Securities/server` unless shown otherwise. Nothing in the repo was edited.

Stores in scope:
- **A. Customer details update requests**: `data/customer-details-requests.json` (env `CUSTOMER_DETAILS_REQUEST_STORE`). The file is not in the repo yet; it is created on the first request.
- **B. Refund requests**: `data/refund-requests.json` (env `REFUND_REQUEST_STORE`). It holds maker-made, portal-made and approved refunds. The repo copy has one row (status Approved).
- **C. T007 receipt rows**: `integrations/sap/receipt.mjs`, SAP OData entity `LasWebReceipt` (`ZFS_LAS_WEB_T007`).

Common write path for A and B: `writeStore` in `workspace/collateral-monitoring-store.mjs:43-65`. It writes `{...data, version: 1}` (`STORE_VERSION`, line 25) to a tmp file, fsyncs it, then renames it over the target with up to 5 retries on EPERM/EBUSY/EACCES. There is no lock around the read-modify-write in either store.

---

## A. Customer details update requests (`integrations/portal-details-requests.mjs`)

### A1. Fields read or written

Top level of the file (`readRequests`, lines 46-54): `{ requests: [], version: 1 }`. `version` is added by `writeStore`.

Per request object, as created in `createDetailsRequest` (lines 131-141) and mutated by `detailsRequestAction` (lines 179-268):

| field | JS type | constraint or source | required | default | where |
|---|---|---|---|---|---|
| `id` | string `DU-` + 8 hex, uppercase | `randomUUID().slice(0,8).toUpperCase()`; no uniqueness check | yes | none | :132 |
| `portalId` | string | `portalIdOf(body.portalId)` (from `portal-drawdowns.mjs`, not read) | yes | none | :115, :133 |
| `partner` | string | SAP partner (BP) number, `unpadded` (leading zeros stripped) | yes | none | :118, :134 |
| `kind` | enum `demat` \| `bank` | `KINDS = Object.keys(READINESS)`; anything else refused 400 | yes | none | :57-60, :116, :136 |
| `values` | object: only the fields of `kind` that the T009 row is missing | see A2 | yes | `{}` if none | :97-111, :127-128, :136 |
| `status` | enum (A3) | `STATUS.requested` on create | yes | `Requested` | :39, :137 |
| `requestedAt` | ISO-8601 UTC string | `new Date().toISOString()` | yes | now | :130, :138 |
| `requestedBy` | string | the literal `"customer portal"` (not a LAS user) | yes | `customer portal` | :139 |
| `history` | array of `{at, by, action, note?}` (A4) | first entry "Requested by customer" | yes | one entry | :140 |
| `forwardedBy` | string LAS username (lower case) | set on forward, deleted on send_back by checker | when Forwarded | absent | :200, :235 |
| `forwardedAt` | ISO string | set on forward, deleted on send_back | when Forwarded | absent | :201, :236 |
| `declinedBy` | string LAS username | set on decline | when Declined | absent | :216 |
| `declinedAt` | ISO string | set on decline | when Declined | absent | :217 |
| `remark` | string, unbounded | the reason for decline (required, non-empty) | when Declined | absent | :209, :218 |
| `makerRemark` | string, unbounded | the checker's send-back reason, shown to the maker | when sent back to maker | absent | :225, :234 |
| `returnedBy` / `returnedAt` / `remark` | string / ISO / string, unbounded | the maker's send-back to the customer (status Returned); `remark` is the reason, required | when Returned | absent | :241-243 |
| `appliedBy` | string LAS username | the checker's approve | when Applied | absent | :262 |
| `appliedAt` | ISO string | the checker's approve | when Applied | absent | :263 |
| `filled` | array of field keys (strings) actually written to T009 | returned by `completeDetails` | when Applied | absent | :258, :264 |
| `customerName` | string | READ only (`makerRequestOf`, :153). **Nothing in this file writes it**, so it is always `""` in practice (edge, see A8) | n/a | `""` | :153 |

Values the portal never sees: `values`, `makerRemark`, `history`, `forwardedBy`, `declinedBy` and the other LAS usernames. `portalRequestOf` (:65-67) returns only `{id, status, requestedAt, remark}`, and `remark` only for Declined or Returned. The maker's list (`makerRequestOf`, :149-161) returns `values` in full.

### A2. The `values` object (child fields)

Source of truth: `services/customer-readiness-rules.mjs:20-42` (`READINESS`). Each key is also the T009 column (`column`). Cleaning and checks run in `valuesOfBody` (portal-details-requests.mjs:97-111) and again in `completeDetails` (`integrations/customer-readiness.mjs:48-64`, which writes T009 only for fields that are empty).

`kind = demat` (`READINESS.demat`, lines 21-30):

| key | T009 column | clean | check (regex or set) | message | JS type |
|---|---|---|---|---|---|
| `demat_id` | `demat_id` | `dematText` = remove whitespace, uppercase (`vendor-request-rules.mjs:97`) | `^[A-Z0-9]{8,16}$` | "Enter a valid Demat ID: 8–16 letters or digits" | string, max 16 |
| `dp_id` | `dp_id` | `dematText` | `^[A-Z0-9]{8}$` | "...DP ID: 8 letters or digits..." | string, exactly 8 |
| `bo_id` | `bo_id` | `dematText` | `^[A-Z0-9]{16}$` | "...BO ID: 16 letters or digits" | string, exactly 16 |
| `depository` | `depository` | trim, uppercase | in `["CDSL","NSDL"]` (`DEPOSITORIES`, vendor-request-rules.mjs:95) | "Select CDSL or NSDL" | enum |

`kind = bank` (`READINESS.bank`, lines 31-41):

| key | T009 column | clean | check | JS type |
|---|---|---|---|---|
| `account_holder_name` | `AcName` | trim | non-empty (no max) | string, unbounded |
| `bank_name` | `BankName` | trim | non-empty (no max) | string, unbounded |
| `branch_name` | `Branch` | trim | non-empty (no max) | string, unbounded |
| `bank_account_no` | `AcNo` | remove all whitespace | `^\d{6,17}$` | string of digits, 6 to 17 |
| `ifsc_code` | `Ifsc` | remove whitespace, uppercase | `^[A-Z]{4}0[A-Z0-9]{6}$` | string, exactly 11 |

Body rules (`valuesOfBody`, :97-111):
- The body must be an object. Anything else gives 400 "Enter the details to add."
- Only the fields of `kind` are read. A value that is an object (not a string or number) gives 400 with `field`.
- Blank or null values are skipped. At least one value is required.
- Stored `values` keep only the keys the T009 row is missing at request time (:126-129). If none are missing, 409 "Nothing to update".
- `bank_account_no` is an account number. The store keeps it in plain text (see A7).

### A3. Status enum and transitions

`STATUS` (line 39): `Requested`, `Forwarded`, `Returned`, `Applied`, `Declined`.

| from | action (who) | to | notes |
|---|---|---|---|
| (new) | customer POST (portal key) | Requested | blocked (409) if the same portalId+kind already has Requested or Forwarded (:122-123) |
| Requested | `forward` (maker, `customerCreate` permission) | Forwarded | sets forwardedBy/At (:194-205) |
| Requested | `decline` (maker) | Declined | remark required (:209); only maker when Requested (:212) |
| Requested | `send_back` (maker) | Returned | remark required; customer sees the remark; a new POST is then allowed (:238-244) |
| Forwarded | `approve` (checker, `portalCheckerAct`, not the forwarder) | Applied | SAP write first: `deps.completeDetails` (T009) then the status is saved (:253-267) |
| Forwarded | `decline` (checker) | Declined | only checker when Forwarded (:213) |
| Forwarded | `send_back` (checker, not the forwarder) | Requested | makerRemark set; forwardedBy/At deleted (:230-237) |

Terminal: Applied, Declined. Returned is terminal for that request, but a new request is allowed for the same kind.

Action names in code: `forward | approve | decline | send_back` (:181). The route header docs (`customer-portal-details.controller.mjs:12`, `PortalDetailsRequests.jsx:9`, and the controller/route docs) say `apply` instead. The UI (`src/pages/customers/PortalDetailsRequests.jsx:104`) and the API (`src/api/endpoints.js:254`) send `approve`, so the code is right and the docs are stale. Anything sending `apply` gets 400 "Choose forward, approve, decline or send back."

### A4. Arrays and nested structures (child tables)

- `history[]` element: `{ at: ISO, by: string (username or "customer portal"), action: string, note?: string }`. Actions: "Requested by customer", "Forwarded to checker", "Declined", "Sent back to maker", "Returned to customer", "Approved and applied" (with an optional note saying nothing was written, :265). Append-only in code (no removal), unbounded length.
- `filled[]`: array of T009 field keys written at approve. Child rows, one per key.
- `values{}`: child rows, one per field key (A2).

Proposed child tables: a header row, plus a values child (one row per key), plus a history child.

### A5. Lookups, keys, indexes

- Primary key: `id` (`DU-…`). Lookup is a linear `find` (:186-190). No uniqueness check.
- Duplicate-open check: portalId + kind + status in {Requested, Forwarded} (:122). This is a secondary index on (portal, kind, status).
- Latest per kind for the portal read: portalId + kind, sorted by `requestedAt` desc (`latest`, :68-72).
- Maker list: status filter (`all` or one status), sorted by requestedAt desc (`listDetailsRequests`, :166-174). Route: `GET /api/portal/details-requests` (routes/index.mjs:241).
- Partner lookup on SAP: `findSapCustomerForApplication(portalId)` (portal-customer.mjs, not read).

Proposed index keys: (`portal_id`, `kind`, `status`), `requested_at`, `status`.

### A6. Lifecycle, retention, idempotency, concurrency

- Create: only by the portal (`POST /api/customer-portal/details-update-requests`, routes/index.mjs:215, `portalKey: true`). The controller wraps it in `runPortalRead` (customer-portal-details.controller.mjs:35), so the portal key cannot write T009.
- Update: only by the maker or checker (routes/index.mjs:239-242).
- Delete: none. No delete route or code path exists. Retention is therefore unbounded. Applied and Declined rows stay forever.
- Idempotency: the create is not idempotent. There is no client request key. Two identical POSTs can create two rows, unless the first is still Requested or Forwarded (the duplicate check only then catches it).
- Concurrency:
  - Every mutation is read, change in memory, then `writeStore` the whole file (:142-143, :196-203, :210-220, :226-248, :259-266). There is no lock and no version check.
  - Two concurrent actions on different requests can lose one update (last writer wins on the whole file). The same applies to the duplicate-open check in `createDetailsRequest` (:120-122, then :143), where two concurrent POSTs can both pass.
  - `approve` does not claim the request first. It reads a snapshot (:254), calls SAP (:258), then re-reads and saves Applied (:259-266). Two checkers approving at once both call T009. `fillMissingColumns` only fills empty columns, so the second write is benign but the request could be marked Applied twice. A failed save after a successful SAP write leaves the request Forwarded; a retry then writes nothing and records "already held".
  - Compare the refund flow (B), which uses an explicit Approving claim.
- Error path: a store that cannot be parsed throws 500 and is left untouched (:52).

### A7. Volume, size, sensitive data

- No volume hint. Each row is roughly 0.5 to 1 KB of JSON (the sample refund row is 1192 characters, and a details row is smaller). Growth is one row per customer request, plus history.
- Sensitive: `bank_account_no`, `demat_id`, `bo_id`, `dp_id` and bank names are stored in plain text in the JSON file. The header (:15-16) says they are "never logged and never sent back to the portal". The `console.log` at :144 logs only id, portal, kind and field count.
- No files or blobs.

### A8. Proposed SAP target

Existing table: **T009** (`ZFS_LAS_WEB_T009`, LasWebTP; the customer's record). The `values` keys map to these existing T009 columns: `demat_id`, `dp_id`, `bo_id`, `depository`, `AcName`, `BankName`, `Branch`, `AcNo`, `Ifsc` (see `readiness` and `completeDetails` in `integrations/customer-readiness.mjs`). The approve step already writes to T009 under the checker's session, so no new T009 column is needed.

New tables (prefix NEW-E, as requested):
- **NEW-E-1** `details update request` (header): id (DU-, 11 chars, key); portal_id; partner (BP number, ALPHA); kind (demat|bank); status (Requested|Forwarded|Returned|Applied|Declined); requested_at, requested_by; forwarded_by/at; declined_by/at; applied_by/at; remark (decline or return reason, unbounded: suggest 255 or a text field); maker_remark; customer_name (drop it or fill it, see below).
- **NEW-E-2** `details update request value` (child of NEW-E-1): id, field_key, T009 column, value. Bank account numbers and IDs: encrypt, or restrict access. This is a SAP security decision for the user.
- **NEW-E-3** `details update request history` (child): id, seq, at, by, action, note.
- Not needed: a file or DMS store. No files are stored.

Edge: `customerName` is read but never written (`makerRequestOf`, :153). The SAP table should not carry it unless the write is added.

### A9. Edge cases and unverified

- Doc drift: `apply` vs `approve` (A3). Also the controller header at `customer-portal-details.controller.mjs:12` and the UI header.
- `customerName` is always empty (A1).
- `portalIdOf` format and length are in `portal-drawdowns.mjs` (not read).
- The `completeDetails` path and `fillMissingColumns` (`integrations/customer-readiness.mjs:48-64` and below) were read only partly. The `fillMissingColumns` internals were not read.
- Caller check: the only writers are routes/index.mjs:215 (portal POST), :241-242 (maker and checker). The GETs are :214 (readiness, portal) and :241 (session list). Readiness is also used by `customer-readiness.mjs` (not read in full).

---

## B. Refund requests (`controllers/refund-requests.controller.mjs`, `integrations/portal-refunds.mjs`, `integrations/refund-documents.mjs`)

The store is shared by three writers. Maker-made requests come from `refund-requests.controller.mjs`. Portal-made requests come from `portal-refunds.mjs`. The approval outcome comes from `receipt-refund.controller.mjs` through `postRefundFinish`.

### B1. Top level and fields

Top level (`readRequests`, lines 43-51): `{ requests: [], version: 1 }`.

Per request (creation: maker at `postRefundRequest` :122-134; portal at `createPortalRefund` :214-229):

| field | JS type | constraint or source | required | default | where |
|---|---|---|---|---|---|
| `id` | string `RF-` + 8 hex, uppercase | random; no uniqueness check | yes | none | controller:123, portal:215 |
| `companyCode` | string (trimmed) | maker: body; portal: the receipts' company code (single code enforced) | yes | none | controller:94-95, :124; portal:216 |
| `asOf` | string | maker: body `asOf`; portal: the book's `asOf` (or today) | yes | `""` for maker | controller:125; portal:217 (format unverified) |
| `customer` | string, unpadded BP | maker: first line's `receipt.customer`; portal: `unpadded(first.customer)` | yes | none | controller:126; portal:218 |
| `customerName` | string | from first receipt | yes | `""` | controller:127; portal:219 |
| `amount` | number, rupees, 2 dp | sum of lines (controller `Math.round(... *100)/100`; portal the same) | yes | none | controller:121, :128; portal:213, :220 |
| `lines` | array (child, B2) | maker: unbounded count (controller:96-102); portal: max `MAX_LINES` = 50 (portal:41, :165) | yes | none | controller:129; portal:221 |
| `status` | enum (B3) | maker: `Pending`; portal: `Requested` | yes | see B3 | controller:130; portal:222 |
| `source` | string | portal only: `"customer"`. Maker rows have no `source`, and `requestOf` defaults it to `"maker"` (portal:141) | no | absent for maker | portal:223 |
| `portalId` | string | portal only | portal only | absent | portal:224 |
| `note` | string, max 500 (sliced, not refused) | portal only; `text(note).slice(0, MAX_NOTE)` | no | `""` | portal:196, :225; `MAX_NOTE` = 500 (portal:42) |
| `requestedBy` | string | maker: LAS username; portal: the literal `"customer portal"` | yes | none | controller:131; portal:226 |
| `requestedAt` | ISO UTC string | `stamp()` | yes | now | controller:132; portal:227 |
| `history` | array (B4) | first entry "Requested" (maker) or "Requested by customer" (portal) | yes | one entry | controller:133; portal:228 |
| `forwardedBy` / `forwardedAt` | string / ISO | portal Requested → Pending by maker (`makerPortalRefundAction` :275-276) | when forwarded | absent | portal:275-276 |
| `declinedBy` / `declinedAt` | string / ISO | portal: maker declines Requested | when Declined | absent | portal:284-285 |
| `remarks` | string, unbounded | the reason for Declined (portal: non-empty) or Rejected (checker: at least 10 chars after trim, controller:196-197) | when Declined or Rejected | absent | portal:286; controller:207 |
| `rejectedBy` / `rejectedAt` | string / ISO | checker rejects Pending | when Rejected | absent | controller:205-206 |
| `claimedBy` / `claimedAt` | string / ISO | checker claims (Pending → Approving) | while Approving | absent (deleted on finish) | controller:152-153; deleted :185-186 |
| `doneReceipts` | array of receipt id strings | union of stored and client's `done` (finish) | when a SAP approval stopped part-way | absent | controller:165-166 |
| `lastError` | string, unbounded | the client's error on a failed finish | when the approval failed | absent | controller:182 |
| `approvedBy` / `approvedAt` | string / ISO | checker finish `ok` | when Approved | absent | controller:169-170 |
| `result` | object (B5) | client body on finish `ok`, trusted | when Approved | absent | controller:171-178 |
| `forwardedBy` (maker-made) | string | not set for maker-made rows, so the four-eyes check uses `requestedBy` | n/a | absent | controller:148 |

Portal rows never set `customerName` if the first receipt lacks it (`first.customerName || ""`, portal:219).

### B2. `lines[]` (child rows)

Per line (controller:97-101; portal `linesOfBody` :166-172 and `keptReceipt` :179-190):

| field | JS type | unit | constraint | where |
|---|---|---|---|---|
| `receiptId` | string (trimmed) | none | required, unique within the request (controller:109; portal:174) | controller:98; portal:167 |
| `amount` | number | **rupees**, 2 dp | greater than 0 (controller:105; portal:171); at most excess (controller:106-107; portal:203, excess compared in rupees) | controller:99; portal:168-170 |
| `receipt` | object (B2a) | **paise** for amount, dues, remaining (controller:82-84; portal:187-189) | none | controller:100; portal:221 |

B2a. `lines[].receipt` (snapshot of the T007 / prepayment-book row at request time; `receiptOf` controller:74-85; `keptReceipt` portal:179-190):

| field | JS type | source | where |
|---|---|---|---|
| `srNo` | string | receipt SrNo (T007 key part) | controller:75; portal:180 |
| `date` | string | receipt date (ZrecDate) | controller:76; portal:181 |
| `customer` | string, unpadded | BP | controller:77; portal:182 |
| `customerName` | string | | controller:78; portal:183 |
| `sanctionNo` | string | T007 SanctionNo | controller:79; portal:184 |
| `disbursementNo` | string | T007 DisbursementNo | controller:80; portal:185 |
| `utrNo` | string (≤22 chars in T007) | T007 UtrNo | controller:81; portal:186 |
| `amount` | number, **paise** | receipt amount | controller:82; portal:187 |
| `dues` | number, **paise** | amount kept for dues | controller:83; portal:188 |
| `remaining` | number, **paise** | excess left (the refund cap) | controller:84; portal:189 |

The portal reads `remaining`, `amount` and `dues` from the prepayment book (`readPrepaymentBook`, portal:36-38, :60-78), not from T007 directly. The book is computed by `sap/prepayment.mjs` (not read).

### B3. Status enum and transitions

`REFUND_STATUS` (controller:38): `Requested`, `Pending`, `Approving`, `Approved`, `Rejected`, `Declined`.

Maker-made (`POST /api/refund-requests`, routes/index.mjs:138):

| from | action (who) | to | code |
|---|---|---|---|
| (new) | maker (`receiptRefund` permission) | Pending | controller:130 |
| Pending | `claim` (checker `refundApprove`; not requester nor forwarder) | Approving | controller:143-156 |
| Approving (claim older than 10 min, `CLAIM_MS`) | `claim` by anyone else | Approving (new claimer) | controller:149-153 |
| Approving | `finish` ok (same checker as claimedBy) | Approved | controller:167-172 |
| Approving | `finish` not ok (same checker) | Pending (+lastError) | controller:180-183 |
| Pending | `reject` (checker, remarks ≥ 10 chars, not requester or forwarder, no doneReceipts) | Rejected | controller:193-211 |

Portal-made (`POST /api/customer-portal/refund-requests`, routes/index.mjs:206):

| from | action (who) | to | code |
|---|---|---|---|
| (new) | customer | Requested | portal:222 |
| Requested | `forward` (maker `receiptRefund`) | Pending | portal:273-281 |
| Requested | `decline` (maker, remark required) | Declined | portal:283-290 |
| Pending onward | as maker-made | as above | |

Open for a new request on the same receipt: statuses Requested, Pending, Approving (`OPEN_STATUSES`, portal:44; the maker's check at controller:115). Declined, Rejected and Approved free the receipt.

Note: `Approving` is set by `claim` before the SAP refund and cleared on `finish`. The SAP refund is in `receipt-refund.controller.mjs` (not read in full). The client calls claim, then SAP, then finish, per the header at `controllers/refund-requests.controller.mjs:16-19`.

### B4. `history[]` (child rows)

Element: `{ at: ISO, by: string, action: string, note?: string }`. Actions seen: "Requested", "Requested by customer" (with optional note), "Forwarded" (with optional note), "Declined", "Approved" (note = SAP message), "Approval failed" (note = error), "Rejected" (note = remarks). `historyOf` (portal:134) hides "Approval failed" from the customer and renames "Forwarded" to "Sent for approval" (portal:133).

Append-only, unbounded.

### B5. `result` (on Approved; child object with its own children)

Built at controller:171-178 from the client's `result`. Trusted: `ok:true` is accepted without the server checking SAP.

| field | JS type | source |
|---|---|---|
| `refunded` | number (unit not checked; defaults to `amount`, rupees) | client `result.refunded` |
| `message` | string, unbounded | client |
| `emailed` | boolean | client `result.email.sent` |
| `emailTo` | string | client `result.email.to` |
| `documents[]` | array of strings `"number/fiscal year"` (shown with a link on Refunded) | client; `.map(text).filter(Boolean)` (:177) |

`documents[]` are the SAP FI documents of the refund. Child rows: NEW-E-4 (document number, fiscal year). See B9.

### B6. Lookups, keys, indexes

- Primary key: `id` (RF-). Lookup by linear `find` (controller:57-61).
- Maker list: `companyCode` filter, newest first (controller:66-71; route :137). No pagination, no limit.
- Open-receipt check: companyCode plus receipt ids in open statuses, flattened from lines (controller:113-117). Portal: receipt ids across all open requests, not filtered by company code (portal:112, :208).
- Customer list: portal `mineOf`, `customer` unpadded match (portal:105, :155-158). Approved refunds for the journey: `status === "Approved"` and `customer` (refund-documents.mjs:51-54).
- Portal list for the customer: sorted by `requestedAt` (portal:157). `refundsOf` sorts by `approvedAt` (refund-documents.mjs:73).

Proposed indexes: (`company_code`, `status`), (`customer`, `status`), `requested_at`, `approved_at`, and receipt id for the open check (a line-level index).

### B7. Lifecycle, retention, idempotency, concurrency

- Create: maker `POST /api/refund-requests` (controller:91-141) and portal `POST /api/customer-portal/refund-requests` (portal:193-236).
- Claim, finish, reject: checker (controller:143-211).
- Maker forward and decline: `POST /api/portal/refund-action` (routes/index.mjs:239).
- Delete: none. There is no delete route. Approved and Rejected rows stay forever. `refund-documents.mjs:81` rebuilds each approved refund's PDF from this row, and `customer-journey.mjs:436, :485-486` lists and serves them, so these rows must be kept for as long as the customer can open the PDF.
- Idempotency:
  - Create: no client key. A double-click is blocked only by the open-receipt check. That check is not atomic (below).
  - Finish: a retry after a failed approval is allowed (status back to Pending, `doneReceipts` kept, so only the rest are refunded). After a success the status is Approved and a second finish gets 409.
  - Reject: 409 when not Pending.
- Concurrency:
  - Read-modify-write of the whole file with no lock: create (controller:112 and :135-136; portal:207 and :230-231), claim (:146, :154), finish (:161, :187), reject (:198, :209), maker action (portal:268, :278, :288). Two concurrent creates on the same receipt can both pass the open check and the last write wins, so one request vanishes. Same for claim: two checkers can each be told "Approving" by their own response. The file keeps only the later claimedBy. The first checker's SAP refund then runs, its finish is refused 409 (:163), and the customer mail (`refundPaidNotice`, :189) is not sent even though SAP refunded. The SAP balance check stops a second refund, per the header (:22-23). This is inferred from the code, not tested.
  - Finish trusts the client (`ok` and `result`), so the file can say Approved without a verified SAP refund. The SAP refund itself is in `receipt-refund.controller.mjs` (out of scope).
  - Claim staleness: `Date.parse(r.claimedAt || 0)` (:149). If `claimedAt` is missing, `Date.parse(0)` is a 2000 date, so the claim is treated as stale and taken over. Unverified: whether a row can be Approving without claimedAt.
- Retention: none. Rejected, Declined and Approved rows are kept (see B7 delete note).

### B8. Volume, size, sensitive data

- Sample row (repo `data/refund-requests.json`, 1 request, 1 line, status Approved): 1192 characters of JSON.
- Limits:
  - portal: at most 50 lines (MAX_LINES, portal:41, :165); note at most 500 characters (portal:42, :196).
  - maker: no line limit (controller:96-102).
  - reject remarks: at least 10 characters, no maximum (controller:196-197). Decline remark (portal): non-empty, no maximum.
  - `message`, `lastError`, `history.note`, `result.message`: no maximum.
- Sensitive: customer name, BP number, sanction and disbursement numbers, UTR numbers and amounts, in plain text. `remarks`, `note` and `history` are free text.
- No files or blobs. The Refund Details PDF is built on demand (`refundPdf`, `refund-documents.mjs:81`), not stored. The e-mail and portal notices are sent separately (`portal-tell.mjs`, `event-notices.mjs`; not read).

### B9. Proposed SAP target

Existing table: **T007** (receipt) gives the receipt key: `CompanyCode`, `CustomerNo`, `ProductType`, `SanctionNo`, `CollateralID`, `DisbursementNo`, `ZrecDate`, `SrNo`, where SrNo alone is unique (receipt.mjs:6-10). T007 already has unused refund fields: `ZrefundAmt` (Edm.Decimal), `ZrefundFlag`, `ZwriteOff`, `ZcancFlag`, `ZcancApp` (receipt.mjs:22). These could hold the refunded amount and flag, but the mapping from the request is not verified. `DocumentNo` (10) holds the receipt's FI document, not a refund's.

New tables:
- **NEW-E-4** `refund request` (header): id (RF-, key); company_code; as_of; customer (BP); customer_name; amount (decimal 2 dp, rupees); status (Requested|Pending|Approving|Approved|Rejected|Declined); source (maker|customer); portal_id; note (≤500); requested_by, requested_at; forwarded_by/at; declined_by/at; rejected_by/at; claimed_by/at; approved_by/at; remarks (text, ≥10 on reject); last_error; done flag; result_refunded (decimal), result_message, emailed (bool), email_to.
- **NEW-E-5** `refund request line` (child of NEW-E-4): id, line_no, receipt_id (the book's id; key for the open check), amount (decimal, rupees), sr_no, company_code, receipt_date, sanction_no, disbursement_no, utr_no, receipt_amount, dues, remaining (decimal, paise or rupees; pick one unit).
- **NEW-E-6** `refund request history` (child): id, seq, at, by, action, note.
- **NEW-E-7** `refund request document` (child of NEW-E-4): id, fi_document_no, fiscal_year (from `result.documents`, "number/fiscal year").
- **NEW-E-8** `refund request done receipt` (child): id, receipt_id (from `doneReceipts`).
- File storage: none is needed. The PDF is rebuilt from the header and lines (refund-documents.mjs:21-49, :77-82). If the team wants stored copies, use DMS per AGENTS.md (decision for the user).

### B10. Edge cases and unverified

- Units: line `amount` is rupees (controller:99; portal:168). `receipt.amount/dues/remaining` are paise (controller:82-84; portal:187-189). `result.refunded` has no unit check (controller:172). Portal output converts paise to rupees (`rupees`, portal:49, :121-123). Choose one unit for SAP.
- Naming: reject and decline write `remarks`, but the details store uses `remark` (A1). The UI and the SAP table should use one name.
- `requestedBy` is the literal `"customer portal"` for portal rows, so the four-eyes check on `requestedBy` never matches them. The forwarder check still works (controller:148, :200).
- `source` is absent on maker rows (portal:141 defaults it to "maker"). Writers should set it explicitly.
- Two different maker bodies are documented: the header says `{ companyCode, receiptId, amount, asOf, receipt }` (controller:12), the code takes `lines[]` (controller:96). The old single-receipt body still works (controller:96).
- `asOf` format is not validated (controller:125; portal:217). Check the book's `asOf` format in `sap/prepayment.mjs` (not read).
- Customer-created rows are only findable by `customer` (unpadded), not by `portalId`, in `listPortalRefunds`. The field `portalId` is kept on the row but not used for lookup (portal:155-158).
- The four-eyes check on claim and reject looks at `requestedBy` and `forwardedBy`. A portal request that was forwarded by user X cannot be claimed by X (good).
- Adjacent writers not read: `receipt-refund.controller.mjs` (the SAP refund and the `finish` call), `approval-mail.mjs:619` (uses the RF- id as the one-notice key), `portal-tell.mjs` and `event-notices.mjs` (notices, possibly writing `data/portal-outbox.json`), `sap/prepayment.mjs` (the book), and `sap/receipt-refund.mjs`.

---

## C. T007 receipt rows (`integrations/sap/receipt.mjs`, SAP entity `LasWebReceipt`, `ZFS_LAS_WEB_T007`)

Contract per the header (receipt.mjs:6-30): key = CompanyCode (4), CustomerNo (10), ProductType (3), SanctionNo (13), CollateralID (13), DisbursementNo (13), ZrecDate (Edm.Date), SrNo (8). SrNo is from number range `ZFS_LAS03` interval 01, unique across company codes, and is the Receipt No. All key fields except SrNo are immutable and supplied by LAS. Entity set name: `LasWebReceipt` (receipt.mjs:50). Service key `lasReceipt` (config/sap-services.json, per header).

### C1. Fields read and written

Key (`receiptKeyOf` :72-81, `receiptPath` :83-86):

| field | JS type | max | written by | read by |
|---|---|---|---|---|
| `CompanyCode` | string | 4 | create (:112) | all |
| `CustomerNo` | string (ALPHA; compared unpadded) | 10 | create (:113, `r.customerCode`) | all |
| `ProductType` | string | 3 | create (:114, default "LAS" via `productTypeOf` :69) | all |
| `SanctionNo` | string (ALPHA) | 13 | create (:115, `r.sanctionNo` or "") | all |
| `CollateralID` | string | 13 | create always `""` (:116) | all |
| `DisbursementNo` | string (ALPHA) | 13 | create (:117, `r.disbursementDeal` or "") | all |
| `ZrecDate` | Edm.Date `YYYY-MM-DD` | — | create (:118, `r.date`) | all |
| `SrNo` | string (SAP-assigned) | 8 | response only (:241) | all |

Data (create :119-127, PATCH :303-309, resubmit :363-372):

| field | JS type | max / precision | written | read (`receiptFromSap` :136-193) |
|---|---|---|---|---|
| `UtrType` | string | 1 | create :120; resubmit :365 | :167 `utrType` |
| `UtrNo` | string | 22 (`MAX_UTR_LENGTH`, services/receipts.mjs:68, checked at :114) | create :119; resubmit :366 | :168-169 |
| `Zpurpose` | string | 2 | create :121; resubmit :364 | :166 |
| `Amount` | Edm.Decimal, sent as JSON number | precision 21; LAS limit 9999999999999.99 (services/receipts.mjs:69; checked :107-109) | create :122; resubmit :368 | :172 `Number` |
| `Currency` | string | 3 | create :123 (default INR, or proposal currency :239) | :175 |
| `Zstatus` | ZDE_LAS_STATUS, 2 chars | 01 pending, 02 approved, 03 rejected, 04 reversed (customer-requests.mjs:109) | create 01 (:124); decision 02/03/04 (:304, via :301); resubmit 01 (:364) | :138 via `statusOf` :57-63 |
| `Remark` | string | 255 (`slice(0,255)`) | decision on reject or return (:305) | :183-184 `reason` |
| `DocumentNo` | string | 10 | approve (:329) | :171 (ignored if all zeros) |
| `ZbAmt` | Edm.Decimal | precision 21 | read only here | :174 `balance`, :141 `receiptRemaining` :98-102 |
| `ZaFull` | boolean | — | read only here | :99, :140 |
| `CreatedBy` / `ChangedBy` | string (12 chars, uppercase in SAP) | 12 (`sapUser` :94) | create :125 (`r.createdBy`); decision and resubmit (:306, :369) | :153 `decidedBy` (lowercased), :180 |
| `CreatedDate` / `CreatedTime` | Edm.Date, Edm.TimeOfDay (UTC) | — | create :126-127; `sapStamp` in `loan-sanction.mjs` on read | :151 |
| `ChangedDate` / `ChangedTime` | Edm.Date, Edm.TimeOfDay (UTC) | — | decision :307-308; resubmit :370-371 | :152 |
| `ZcancFlag`, `ZcancApp`, `ZwriteOff` | boolean, string, string | — | read only | :186-187 |
| `ETag` (`@odata.etag`, LocalLastChangedAt) | string | — | from GET; sent as `if-match` on PATCH and DELETE (:207, :332, :373) | — |

Unused by LAS (header :21-22; not in any read or write here): `AccType`, `ZallcNo`, `Flow`, `FlowDesc`, `Zupd`, `ZcancFlag` (read at :186), `ZrefundAmt`, `ZrefundFlag`, `ZwriteOff` (read at :187).

Read-side fields that come from elsewhere, not from T007: `customerName` (from proposals or customers, :161), `proposalId` (:158), `disbursementId` (:163), `productType` (:165), `allocations` (always `[]`, :189), `tds` (0, :173), `principal` (false, :176).

### C2. Lookups, keys, indexes

- Primary: the 8-field key above. `id` for the app is `${CompanyCode}/${SrNo}` (:155). SrNo is unique on its own (header :9-11), so SrNo alone works for uniqueness.
- Lookups: `receiptPath(k)` builds the OData key (:83-86). Duplicate check across company codes: none needed (SrNo unique).
- Customer match: `unpadded(CustomerNo)` (:67). Sanction match: `unpadded(SanctionNo)` (:143). Drawdown match: `DisbursementNo` against the drawdown's `sapInstrument.number` (:146).
- Proposed index in the LAS side: (`CompanyCode`, `CustomerNo`, `Zstatus`), and (`DisbursementNo`).

### C3. Status enum and transitions (T007 `Zstatus`)

- 01 pending (create, or resubmit after returned) → PATCH 02 approved (+ DocumentNo) by the checker (:298-344), or PATCH 03 rejected (+ Remark), or PATCH 04 reversed/returned (+ Remark). Here "returned" maps to RETURNED_STATUS = LAS_STATUS.reversed (loan-sanction.mjs:54; `RECEIPT_STATUS.returned` is "Reversed", services/receipts.mjs:61).
- 04 returned → PATCH 01 by the maker's resubmit, only if still 04 (:361-374).
- 02 approved → allocated (LAS-side, `ZaFull` true, :140). Allocation is via the bound action `ALLOCATE_ACTION` (:54), not in this file.
- Guards: a decision needs Zstatus 01 in SAP (:324). Resubmit needs 04 (:361).

### C4. Arrays and child tables

None on the row. Allocations come from T008 (`sap-workspace.mjs`, :188). History is T013 (:52).

### C5. Lifecycle, concurrency, idempotency

- Create (`createReceiptRows` :223-267): one POST per receipt in order. All or nothing: a failed row removes the rows already made (`deleteReceiptRow`, :201-209, with GET then DELETE + if-match). Once a 502 happens, SAP may have saved the row, and the message asks the user to check LasWebReceipt by UTR (:247-248).
- Concurrency: in-process `inFlight` Set keyed by `username|JSON(body)` (:211-212, :232-234). It is per process only and not shared across instances.
- Decision (`decideReceiptRow` :287-297 and `writeDecision` :298-344): per-process `deciding` Set keyed by receipt id (:286, :290). GET for ETag, status must still be 01 (:324), PATCH with if-match. One retry on 412 (:334). A document already posted is not reversed; a retry finds it by DocumentNo (:326-328, the posting is in accounting-document.mjs).
- Resubmit (`resubmitReceiptRow` :347-382): same pattern, PATCH to 01 with if-match, one retry on 412.
- Delete: only the compensating delete of a failed batch (:201-209). LAS never deletes a receipt otherwise.
- Retention: SAP holds the receipts. LAS keeps no copy beyond the in-memory workspace.
- Timezones: ChangedDate and CreatedDate are UTC (:88-92).

### C6. Volume and size

- `MAX_RECEIPTS_PER_SUBMISSION` = 50 (services/receipts.mjs:63). Per-row UTR ≤22. Amount ≤ 9999999999999.99 (services/receipts.mjs:69).
- No file or blob fields on T007.

### C7. Proposed SAP target

- Keep T007 as is (existing ZFS_LAS_WEB_T007 / LasWebReceipt). It already stores the receipts; the refund request can refer to the receipt by (`CompanyCode`, `SrNo`).
- For refunds, the choice is:
  - (a) use the existing unused `ZrefundAmt` and `ZrefundFlag` on T007, plus a new child for each refund (NEW-E-4 to NEW-E-7 in section B9), or
  - (b) keep refunds only in the new tables.
  The choice is the user's. ZrefundAmt is Edm.Decimal, so it is compatible with the paise and rupee amounts, but its semantics are not verified (the refund code that writes it is `sap/receipt-refund.mjs`, not read).
- No new column is needed on T007 for the request store itself.

### C8. Edge cases and unverified

- `Zstatus` value "04" for "returned" is taken from `customer-requests.mjs:109`. The value of `LAS_STATUS.reversed` was not read directly. Treat it as the expected value.
- `CreatedBy` and `ChangedBy` are sent as the LAS username cut to 12 characters (`sapUser` :94). A longer name is truncated, so two users could match in SAP. Not verified against the four-eyes check (which compares LAS names, receipt.mjs:14).
- `Remark` is cut to 255 (:305), which may lose text from a longer rejection reason. The refund request's `remarks` has no cap.
- `CollateralID` is always blank (:116). The key allows 13 characters but the receipt never names collateral.
- The refund store snapshot (B2a) takes `utrNo`, `sanctionNo` and `disbursementNo` from the prepayment book, not from T007. The two should agree but this was not verified.
- Not read: `integrations/sap/accounting-document.mjs` (DocumentNo source), `allocation.mjs` (ZbAmt, ZaFull, ZallcNo writers), `loan-sanction.mjs` (`sapStamp`, LAS_STATUS), `sap/receipt-refund.mjs`, and `receipt-refund.controller.mjs` in full.

---

## Summary of risks found

1. Lost-update races in both JSON stores (A6, B7). Every write is read-modify-write of the whole file with no lock. Two concurrent creates or claims can drop a request, and two checkers can both claim a refund.
2. Refund finish trusts the client (B5, B7). `ok: true` marks Approved without server verification of the SAP refund.
3. Plain-text bank and demat values and customer data in JSON files (A7, B8), which AGENTS.md says must move to SAP.
4. No retention or delete for either store (A6, B7). Refund PDFs are rebuilt from the store, so approved rows must be kept.
5. Documentation drift: `apply` vs `approve` (A3); `remark` vs `remarks` (B10); the maker body doc (B10); `customerName` never written (A1).
6. Units differ within the refund row: rupees on lines and amount, paise on the receipt snapshot (B2, B10).

Unverified items are marked in each section. Files not read: `sap/receipt-refund.mjs`, `receipt-refund.controller.mjs` (full), `sap/prepayment.mjs`, `sap/accounting-document.mjs`, `sap/allocation.mjs`, `portal-drawdowns.mjs` (`portalIdOf`), `portal-customer.mjs`, `customer-readiness.mjs` (`fillMissingColumns`), `portal-tell.mjs`, `event-notices.mjs`, `approval-mail.mjs`, `src/pages/collections/refundPdf.js`.
