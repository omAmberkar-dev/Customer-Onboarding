# SAP schema report: scope "prefs-caches" (new-table prefix NEW-H)

Repo: `C:/Users/FSL153 Rakshit/Projects/Loans-Against-Securities` (read-only). Paths below are relative to `server/` unless they start with `src/`.
Rule applied (AGENTS.md): all storage and caching must be on SAP (tables, DMS). Nothing in `data/*.json`, process memory, or localStorage.
No existing ZFS_LAS_WEB_T0xx table fits any store in this scope, so every proposal is a NEW-H-n table. `docs/SAP-PERSISTENCE-REQUIREMENTS.md` (2026-10-14) also says sessions are stateless and need no storage, which the current code confirms.

## Summary of decisions

| # | Store | Where it lives today | Proposed |
|---|---|---|---|
| S1 | Saved table layouts (per user, per table) | `data/table-layouts.json` (file) | NEW-H-1 header + NEW-H-2 items |
| S2 | Standard table layout (admin, global) | same file, key `_standard` | NEW-H-3 singleton |
| S3 | Browser copies of layouts and selection | localStorage (frontend) | DROP (server copy is the only copy) |
| S4 | Theme (light/dark) | localStorage `las-theme` | NEW-H-7 user prefs |
| S5 | Report rail open/closed | localStorage `las.reportRail` | NEW-H-7 user prefs |
| S6 | Workspace snapshot cache (20 s TTL) | process memory | DROP TTL; keep single-flight only |
| S7 | Lookup cache (pick lists, 30 min to 1 min TTL) | process memory | DROP; keep single-flight only |
| S8 | Email OTP records | process memory | NEW-H-4 (CHANNEL = EMAIL) |
| S9 | Phone OTP records (WhatsApp) | process memory | NEW-H-4 (CHANNEL = PHONE) |
| S10 | Phone-to-verification map (relay mode) | process memory | NEW-H-4 (same rows; relay mode decision needed) |
| S11 | Sessions: signed token | stateless (no store) | no table for validity; revocation list NEW-H-5 or drop |
| S12 | Logout revocation list | process memory | NEW-H-5 (SESSION_REVOKED) or accept 8 h tokens |
| S13 | Login throttle (10 per minute per address) | process memory | NEW-H-6 (LOGIN_ATTEMPT) or platform rate limit |

Defects found along the way, all relevant to moving these to SAP:
- Verification and throttle state is per process, so it breaks when Azure Functions scales out or restarts (see S8, S13).
- The send paths await the delivery before inserting the record, so two concurrent sends can both pass the rate check (S8, S9).
- Caches invalidate only in the process that performed the write, so other instances serve stale SAP data for up to the TTL (S6, S7).

---

## S1. Saved table layouts (per user, per table)

Files: `server/controllers/table-layouts.controller.mjs`; `server/routes/index.mjs:120-121`; client `src/tables/layoutStore.js`, `src/tables/layout.js`, `src/components/TableLayouts.jsx`.

### 1. Fields (store shape `{ [username]: { [tableId]: { layouts, selected, changedOn } } }`)

| Field | JS type | Limits seen/validated | Required | Default | Source |
|---|---|---|---|---|---|
| username (outer key) | string | role names; from session user | yes | none | controller:125-132 (`user.username`) |
| tableId (`id`) | string | trimmed; 1..300 chars | yes | none, 400 if missing | controller:127-128 |
| layouts | array of layout | max 100 entries (MAX_LAYOUTS) | yes (must be an array) | none | controller:23, 60-61, 129 |
| layouts[].name | string | trimmed, sliced to 40; non-empty | yes | none | controller:63-66 |
| layouts[].description | string | sliced to 60 | no | `""` | controller:67; UI maxLength 60 at TableLayouts.jsx:815 |
| layouts[].isDefault | boolean | `=== true` | no | false | controller:68 |
| layouts[].layout | object (JSON) | must have a `columns` array; nothing else checked on the server | yes | none | controller:63, 69 |
| layouts[].changedOn | string | `String(x.changedOn ?? "")`, client-supplied | no | `""` | controller:70 |
| selected | string | sliced to 40 | no | `""` | controller:130 |
| changedOn (per table) | ISO timestamp, server time | set on every POST | server | now | controller:132 |

The `layout` object is built client-side by `normalizeLayout` (`src/tables/layout.js:41-86`): `version: 1`, `columns` (string keys), `headers` (label map, each label ≤60 chars, `layout.js:53`), `sort` (≤5 entries, `{col, desc}`, `layout.js:67`), `subtotals` (≤3, `layout.js:81`), `collapsed` (boolean), `unit` (one of 5 ids, `layout.js:83`), `density` (`compact` | `comfortable`, `layout.js:84`). The server stores it as given (`cleanLayouts` does not normalise it). A child table needs `LAYOUT_JSON` as a long string, bounded by the shape above.

### 2. Keys, uniqueness, lookups

- Natural key: (USERNAME, TABLE_ID). One row per user per table.
- Reads: by USERNAME only (`GET`, controller:76-78 returns `readStore()[user.username]`). The "all tables for this user" read is the only one; no filter by table id on the server.
- Layout name uniqueness (case-insensitive) is enforced client-side only (`src/tables/layout.js:233`). The server does not check duplicates (`cleanLayouts` controller:59-73 does not). Same for "only one default per table" (`layout.js:238`, client only).
- Reserved names: client refuses the name `standard` (`layout.js:231-232`). Server reserves the top-level key `_standard` (controller:87); no username can collide since usernames are fixed roles (`auth.controller.mjs`, ROLES).

### 3. Status and enum values

- No status field. Enums: `density` (compact, comfortable), `unit` (actual, thousands, lakhs, crores, millions), see S2 and `layout.js:2-8`.
- Transitions: none. Each POST replaces the whole table entry (controller:132). Delete = POST with the layout removed (`TableLayouts.jsx:159-173`). No delete endpoint exists.

### 4. Child structures

Proposed split, because the layout list is an array of objects with independent fields:

- NEW-H-1 `LAS_TBL_LAYOUT` (header, one row per user per table): USERNAME CHAR 12 (roles), TABLE_ID CHAR 300, SELECTED CHAR 40, CHANGED_ON TIMESTAMPL. Key: USERNAME, TABLE_ID.
- NEW-H-2 `LAS_TBL_LAYOUT_ITEM` (child of NEW-H-1, up to 100 rows per header): USERNAME, TABLE_ID, ITEM_NO NUMC 3, NAME CHAR 40, DESCRIPTION CHAR 60, IS_DEFAULT CHAR 1 (X/space), LAYOUT_JSON STRING (long, no fixed max; bounded by normalizeLayout), CLIENT_CHANGED_ON CHAR 30 (the client's `changedOn` string, kept as given). Key: USERNAME, TABLE_ID, ITEM_NO. Index: (USERNAME, TABLE_ID, NAME) for the name-uniqueness check, if SAP enforces it.

### 5. Lifecycle

- Create and update: POST `/api/table-layouts` (controller:125-135). Replaces the whole table entry for the user. Retention: forever, no TTL, no archival.
- Delete: only by POST without the layout. A table whose layouts are all removed keeps its entry with `layouts: []`.
- Replay and idempotency: a POST replayed with the same body is idempotent. Last write wins.
- Concurrency:
  - Within one process, `readStore` and `writeStore` run synchronously with no await between them (controller:131-133), so two concurrent POSTs in the same process do not lose data.
  - Across processes, the file is read and rewritten whole; a second instance's write is lost (lost update). Moving to SAP per-row removes the whole-file overwrite but not the last-write-wins on one table.
  - Client: the browser sends the full list (`TableLayouts.jsx:105-109`), built from its in-memory copy. Two tabs saving the same table: last write wins. `TableLayouts.jsx:137` tries to read the latest list first, but only from local data.
  - Atomic write: temp file, fsync, rename with 5 retries on EPERM/EBUSY/EACCES (controller:34-56). This goes away with SAP.

### 6. Volume and sizes

- Users: demo roles only (small, bounded by ROLES). Tables per user: one per table id in the app (count not verified; grep `LayoutToolbar` / `useTableLayout` callers to size it).
- Max 100 layouts per table; the layout JSON is small (column keys, headers, sort). No files or blobs.
- Writes are user-driven (save, choose, delete), not frequent.

### 7. Proposed SAP target

NEW-H-1 `LAS_TBL_LAYOUT` and NEW-H-2 `LAS_TBL_LAYOUT_ITEM` as above. Reads: one header read plus its items, per user. Writes: per table, replace the items in one batch. Permissions: a user reads and writes only their own rows (enforce in the LAS server, not SAP).

### 8. Edge cases, unverified

- Migration: the existing `data/table-layouts.json` (if present on a server) must be imported once. Not checked whether a copy exists in any environment (`data/` is gitignored; the listing showed no table-layouts file).
- `tableId` max 300 (controller:128) makes TABLE_ID CHAR 300 necessary. Confirm the longest real id in use.
- The test store override `TABLE_LAYOUTS_STORE` (controller:22; `tests/table-layouts-store.test.mjs:11`) goes away with SAP; the test needs a SAP fake.
- Browser-only test helper `tests/browser/catalog-support.mjs:30` fakes the same endpoint.

---

## S2. Standard table layout (admin sets, everyone reads)

Files: `server/controllers/table-layouts.controller.mjs:87-122`; routes `server/routes/index.mjs:126-127`; client `src/tables/layoutStore.js:52-57`, `src/components/TableLayouts.jsx:211-218`; permission `server/services/permissions.mjs:14` (`tableStandard: ["admin"]`).

### 1. Fields (stored under top-level key `_standard`)

| Field | JS type | Limits | Required | Default | Source |
|---|---|---|---|---|---|
| density | string enum | `compact` \| `comfortable` | no (set-on-write) | `compact` | controller:88, 101-104, 114 |
| unit | string enum | `actual`, `thousands`, `lakhs`, `crores`, `millions` | no | `actual` | controller:89, 105-108, 115 |
| pageSize | integer | 1..500 (`Math.floor(Number(...))`) | no | 8 | controller:109-113, 116 |
| changedBy | string | username of the admin | server | none | controller:117 |
| changedOn | ISO timestamp | server time | server | now | controller:118 |

Only the fields sent are changed (controller:98-113), and the earlier values are kept otherwise.

### 2. Keys
Singleton. One row. Read by everyone (GET controller:91-93). Client copy kept in module memory (`layoutStore.js:14`).

### 3. Status / enums
Enums above. No transitions. Role gate: admin only (controller:96; `permissions.mjs:14`). The client also hides the control for non-admins (`TableLayouts.jsx:259`, `admin` check) and asks for `window.confirm` (`TableLayouts.jsx:212`).

### 4. Child structures
None.

### 5. Lifecycle
- Create on first admin save; update on each later save. No delete. Forever.
- Concurrency: sync read-modify-write (controller:98-120) as in S1. Two admins saving different fields at once: the second read may miss the first write across processes.

### 6. Volume
One row.

### 7. Proposed SAP target
NEW-H-3 `LAS_TBL_STANDARD` (singleton): DENSITY CHAR 12, UNIT CHAR 10, PAGE_SIZE INT4 (1..500), CHANGED_BY CHAR 12, CHANGED_ON TIMESTAMPL. Key: a fixed key field, e.g. `STD_KEY` CHAR 1 = 'X'.

### 8. Edge cases, unverified
- The standard is applied only to tables with no user layout (`layoutStore.js` / `TableLayouts.jsx:44`). Confirm that is still intended after S3 is removed.
- The reserved key `_standard` lives in the same file as user keys (controller:87). Moving it to its own table removes that coupling.

---

## S3. Browser copies of table layouts and the chosen layout (frontend)

Files: `src/tables/layout.js:211-248`; `src/components/TableLayouts.jsx:18-35, 54-69, 137-138`.

### 1. Fields
- localStorage key `las-table-layouts-v1:<tableId>` (`layout.js:211` `storageKey`). Value: JSON array of the same layout items as S1 (name, description, isDefault, layout, changedOn). Written by `keepLocal` (`TableLayouts.jsx:30`) and read by `readLayouts` (`layout.js:212-226`; `TableLayouts.jsx:54`, `:137`).
- localStorage key `las-table-layout-selected-v1:<tableId>` (`TableLayouts.jsx:19`). Value: the layout name chosen last, string. Written `TableLayouts.jsx:31`; read `TableLayouts.jsx:62`.
- Module memory: `src/tables/layoutStore.js:13-14` (`tables`, `standard`) and `:47` (set on every save). Per page load; a copy of the server data.

### 2. Keys / lookups
By table id only. The stored copy is read when the server copy is not yet read (`TableLayouts.jsx:58, 62`).

### 3. Enums / transitions
Same as S1.

### 4. Children
Same as S1.

### 5. Lifecycle
Written on each save, choose and delete (`TableLayouts.jsx:105-109`). Copy-up migration: a browser copy with no server copy is uploaded once (`TableLayouts.jsx:69`).

### 6. Volume
Small. Per browser.

### 7. Proposed SAP target
DROP all localStorage keys and the module-memory copy. The server copy (NEW-H-1 / NEW-H-2 / NEW-H-3) is the only copy. The table reads from the server on load; while it reads, it shows the standard layout.
Decision for a human: whether to keep a one-time migration (read `las-table-layouts-v1:*` and `las-table-layout-selected-v1:*`, POST them, then delete the keys). The copy-up at `TableLayouts.jsx:69` does this today for users whose server copy is empty.

### 8. Edge cases
- `saveLayout(memory, ...)` (`TableLayouts.jsx:138`) passes a no-op storage, so `saveLayout` only builds the array. Its persistence is done by `persist` (`TableLayouts.jsx:106-109`). Simplify when S3 goes.
- Browser storage failure is swallowed (`keepLocal`, `TableLayouts.jsx:28-35`). Once it is gone, a failed server save is the only error path, shown at `TableLayouts.jsx:108`.

---

## S4. Theme preference

File: `src/App.jsx:109-115`.

### 1. Fields
localStorage key `las-theme`. Value: `"light"` or `"dark"` (any string accepted). Default `"light"` (App.jsx:110). Also written to `document.documentElement.dataset.theme` (App.jsx:113).

### 2. Keys
One per browser, not per user. Not per user today, so two users on one browser share the theme.

### 3. Enums
light, dark (in practice; any value is stored, and only the CSS selector reads it).

### 4. Children
None.

### 5. Lifecycle
Written on every theme change (App.jsx:112-115). Never expires.

### 6. Volume
One value per browser.

### 7. Proposed SAP target
NEW-H-7 `LAS_USER_PREF` (USERNAME CHAR 12, PREF_KEY CHAR 40, PREF_VALUE CHAR 60, CHANGED_ON TIMESTAMPL; key USERNAME, PREF_KEY). PREF_KEY = `theme`. Read on sign-in (`getCurrentUser` path, App.jsx:117). The theme must still render before the user is known (default light) to avoid a flash; decision needed. Alternative: drop the setting and use the OS preference (`prefers-color-scheme`), which needs no store.

### 8. Edge cases
- A signed-out user has no row; default light.
- A theme read from SAP adds a request to the first paint. A cookie or the server's `/api/me` response could carry it instead (decision, not a storage question).

---

## S5. Report rail open or closed

File: `src/pages/ReportsPage.jsx:120-140`.

### 1. Fields
localStorage key `las.reportRail`. Value `"closed"` or anything else (open). Default open (`!== "closed"`, :126). Written `:134` as `"closed"`/`"open"`.

### 2. Keys
One per browser.

### 3. Enums
open, closed.

### 4. Children
None.

### 5. Lifecycle
Written when toggled. No expiry. A storage failure is ignored (:122-123, :136-137).

### 6. Volume
One value.

### 7. Proposed SAP target
NEW-H-7 `LAS_USER_PREF`, PREF_KEY = `reportRail`, PREF_VALUE `open`/`closed`. Or drop it: the rail's default open state is fine per visit. This is a UI nicety; dropping it is the cheapest option.

### 8. Edge cases
Each report page toggles the same rail. Per-user preference in SAP means one write per toggle.

---

## S6. Workspace snapshot cache

Files: `server/workspace/workspace-cache.mjs` (all); callers `server/workspace/sap-workspace.mjs:55, 379`; invalidation callers `server/integrations/sap/client.mjs:10, 239-240`, `server/controllers/command.controller.mjs:24, 145`, `server/integrations/portal-loan-pushback.mjs:39, 52`.

### 1. Fields
In-memory variables: `kept` = `{ at (ms), value }` (value = whole workspace snapshot, plus raw SAP rows in a non-enumerable `sapRows` property, lines 18-24), `reading` (in-flight promise), `generation` (int counter). TTL from env `WORKSPACE_CACHE_MS`, default 20000 ms (line 12).

### 2. Keys
None; single snapshot.

### 3. Enums
None.

### 4. Children
The snapshot is the whole workspace (`sap-workspace.mjs`; the snapshot's shape is not reviewed here, since it belongs to another scope).

### 5. Lifecycle
- Read: `cachedWorkspace(load)` (:32-54). Shares one read among concurrent callers. Keeps the value for TTL if no write happened during the read (:40).
- Invalidate: `invalidateWorkspace()` (:26-30) on every SAP write (`sap/client.mjs:239-240`, before and after the request), on command writes (`command.controller.mjs:145`) and on portal pushback (`portal-loan-pushback.mjs:52`).
- No TTL beyond 20 s. Process-local.

### 6. Volume
Ten SAP lists per read (comment, lines 2-3). Snapshot size not measured.

### 7. Proposed SAP target
No SAP table. DROP the TTL and `kept` (SAP is the store, and a process-local cache breaks AGENTS.md). Keep the single-flight part (`reading`, :34-35, :49-53) only, since it stores no data and only shares the in-flight read. Its purpose (SAP load, 2026-11-21) is kept.

### 8. Edge cases
- With TTL removed, the 20 s staleness across instances (a write on instance A, a read on instance B) disappears.
- Load impact rises. Measure after the change; the SAP-side load note (2026-11-21) motivated the TTL.
- `structuredClone` per read (:18-24) is needed only for the cache; single-flight callers still share a value and should copy it (:53).

---

## S7. Lookup cache (SAP master data pick lists)

Files: `server/services/lookup-cache.mjs` (all); callers `server/app.mjs:16, 52` (invalidate on any successful non-GET except login/logout, `:18`); `server/controllers/sap-lookup.controller.mjs:94, 99, 105, 112, 133`; `server/integrations/portal-las-forms.mjs:31, 192`.

### 1. Fields
In-memory `lists` Map (line 24): key → `{ at (ms), value }` or `{ pending }`. Values are the lists' records (company codes, business partners, product types, sanction collateral types, collateral master). Record fields are defined by the SAP readers in `sap-lookup.controller.mjs` and not reviewed here.

### 2. Keys
Key strings: `companyCodes`, `businessPartners`, `productTypes`, `sanctionCollateralTypes`, `collateralMaster` (sap-lookup.controller.mjs). Default TTL 60 s for unknown keys (`lookup-cache.mjs:26`).

### 3. Enums
None.

### 4. Children
Business partners and collateral master carry child records of their own (not reviewed).

### 5. Lifecycle
- TTL per key (`LOOKUP_TTL_MS`, `lookup-cache.mjs:16-22`): companyCodes 30 min, productTypes 30 min, sanctionCollateralTypes 30 min, businessPartners 5 min, collateralMaster 2 min.
- Failures not kept (`:37-39`).
- Concurrent callers share one read (`:28`, `:30-43`).
- Invalidate: all lists cleared on any successful non-GET request (`app.mjs:52`).

### 6. Volume
Master lists: company codes, partners, product types, collateral master. Sizes not measured.

### 7. Proposed SAP target
No SAP table. These are SAP's own master data; a second copy in SAP would only duplicate it. DROP the TTL. Keep single-flight only (`:28-43`), or drop the cache completely if SAP can take the load.

### 8. Edge cases
- Multi-instance: a save on instance A clears only A's lists (`app.mjs:52`). Instance B serves old company codes or partners for up to 30 min (`lookup-cache.mjs:17-19`) after a new customer is created elsewhere. Removing the TTL removes this.
- `businessPartners` is also read by `portal-las-forms.mjs:192` (uses `s.sapRows?.partners` first). Keep the same fallback when the cache goes.
- NO_DATA_CHANGE excludes login and logout (`app.mjs:18`). Any new write route that does not change SAP still clears everything. Harmless, but noted.

---

## S8. Email verification codes (LAS-sent)

File: `server/integrations/email-otp.mjs` (all). Callers: `server/integrations/shared-services.mjs:9, 41-50` (choose LAS vs shared by `lasSendsCodes`, line 41: SMTP configured and `EMAIL_VERIFICATION_VIA` not `shared`); `server/controllers/vendor-request.controller.mjs` (send `:44-48`, verify, status: email pattern check `EMAIL_PATTERN` before send); mailer `integrations/mailer.mjs:24` (`smtpConfigured`).

### 1. Fields (record in `records` Map, line 43)

| Field | JS type | Limits | Required | Default | Source |
|---|---|---|---|---|---|
| id (verification_id) | string, UUID v4 | 36 chars | yes | `randomUUID()` | email-otp:81 |
| email | string | trimmed, lower-cased (`normalise`, :52); format checked by caller only; no length check in this module | yes | none | :64, :92 |
| hash | string, hex | 64 chars (HMAC-SHA256); the code is never stored | yes | none | :41, :92 |
| attempts | integer | 0..5 (MAX_ATTEMPTS) | yes | 0 | :111 |
| at | number (ms epoch) | send time | yes | now | :66, :92 |
| verifiedAt | number (ms epoch) | 0 when not verified | yes | 0 | :92, :115 |
| supersededAt | number (ms epoch) | 0 when not superseded | yes | 0 | :91, :92 |

Code: 6 digits (`CODE_LENGTH` 6, :23; generated with `randomInt`, :82). Code regex `^[0-9]{6}$` (:37).

### 2. Keys and lookups
- Primary: id (`verifyEmailCode`, `emailCodeStatus`; :106, :124).
- Rate limit lookups scan all records by email and time (`records.values()` filter by email and `at` within the last hour, :68; supersede scan at :91). No index needed in memory; in SAP needs an index on (EMAIL, SENT_AT).
- Uniqueness: id only. Several records per email are normal (a newer one supersedes older ones).

### 3. Status and transitions
`statusOf` (:54-60) returns, in order:
- `verified` when verifiedAt set (terminal).
- `superseded` when supersededAt set (terminal); set by a newer send for the same email (:91).
- `locked` when attempts >= 5 (terminal).
- `expired` when now - at >= 10 min (terminal).
- `pending` otherwise.
Transitions: pending → verified (correct code within limits, :114-116); pending → superseded (new send, :91); pending → locked (5th wrong attempt, :111, :119); pending → expired (time only, no write). `DEAD` messages at :32-36 map expired/locked/superseded to replies.
Status values returned to the caller: pending | verified | expired | locked | superseded | not_found (`emailCodeStatus`, :123-127).

### 4. Children
None.

### 5. Lifecycle
- Create: on each successful send (:92), after the mail is sent (:84).
- Update: attempts on each verify (:111); verifiedAt on success (:115); supersededAt on a newer send (:91).
- Delete: pruned after 24 h, but only inside `sendEmailCode` (:67). Retention: 24 h max, otherwise forever in memory.
- Limits: 60 s between sends per address (:71-73); 5 sends per address per hour (:75-79); valid 10 min (:25); 5 attempts (:24).
- Replay/idempotency: verifying a verified id returns verified again (:109) (idempotent). A wrong code always increments attempts (:111), so guesses cannot bypass the limit. Confirm the same happens after a SAP write (the counter must be incremented in SAP before comparing, not after).
- Concurrency:
  - Bug (race): `await send(...)` at :84 happens before `records.set` at :92. Two concurrent send requests for one address both pass the 60 s and 5-per-hour checks (:68-80) before either inserts. The rate limit can be bypassed under concurrency. Same in phone-otp.mjs (see S9).
  - Verify is synchronous in one process (no await in :106-121): safe per process. Across instances, two instances can each count an attempt against a stale copy, so the 5-attempt cap is not exact.
  - The hash key (`HASH_KEY`, :40) is `AUTH_SECRET_KEY` or a per-process random value. With no `AUTH_SECRET_KEY`, a restart or another instance cannot verify codes (the file header says a restart drops codes). For SAP, `AUTH_SECRET_KEY` must be set in config, or the hash must not be trusted across instances.

### 6. Volume
One record per send; at most 5 sends per address per hour; records dropped after 24 h. Volume depends on sign-up traffic (not measured).

### 7. Proposed SAP target
NEW-H-4 `LAS_VERIFICATION` (shared with S9, distinguished by CHANNEL):
- VERIFICATION_ID CHAR 36 (key)
- CHANNEL CHAR 5 (`EMAIL` / `PHONE`)
- ADDRESS CHAR 254 for EMAIL (email max 254 per common practice; the RFC limit is 320, so check the caller's max); CHAR 16 for PHONE (E.164: `+` plus at most 15 digits)
- CODE_HASH CHAR 64
- ATTEMPTS INT1 (0..5)
- SENT_AT TIMESTAMPL
- VERIFIED_AT TIMESTAMPL (initial initial = blank)
- SUPERSEDED_AT TIMESTAMPL (initial = blank)
- Secondary index: (CHANNEL, ADDRESS, SENT_AT) for the per-address rate limit.
- Purge: delete rows older than 24 h (a periodic job, or on insert as today).
Key facts: the email is personal data; restrict read access in SAP. Never store the code.

### 8. Edge cases, unverified
- Where SMTP is not set, the shared service holds the codes instead (`shared-services.mjs:41`), outside LAS and outside this table.
- Email length: no maximum in this module. Decide and enforce in the controller.
- Race in S8 and S9 (above) needs a fix in either code or SAP (a conditional insert or a lock on (CHANNEL, ADDRESS)).
- `EMAIL_VERIFICATION_VIA=shared` forces the shared service (`shared-services.mjs:41`). Unverified which environments set it.

---

## S9. Phone verification codes (WhatsApp, LAS-sent)

File: `server/integrations/phone-otp.mjs` (all). Callers: `server/integrations/phone-verification.mjs:25, 35, 48, 55` (via `whatsappConfigured`, phone-otp:64); `server/controllers/vendor-request.controller.mjs:80, 88, 95`; `server/integrations/vendor-checks.mjs:53` (uses the phone the code was sent to).

### 1. Fields (record in `records` Map, line 45)

| Field | JS type | Limits | Required | Default | Source |
|---|---|---|---|---|---|
| id (verification_id) | string UUID v4 | 36 | yes | `randomUUID()` | phone-otp:131 |
| phone | string | normalised: whitespace and hyphens removed (:114); E.164 regex `^\+[1-9][0-9]{7,14}$` (:38), so at most 16 chars | yes | none | :114-115, :137 |
| hash | hex string | 64 (HMAC-SHA256 of `id:code`, :43) | yes | none | :137 |
| attempts | integer | 0..5 | yes | 0 | :156 |
| at | number (ms) | send time | yes | now | :116, :137 |
| verifiedAt | number (ms) | 0 when not verified | yes | 0 | :137, :160 |
| supersededAt | number (ms) | 0 when not superseded | yes | 0 | :136-137 |

Constants: 6-digit code (:22), 5 attempts (:23), 10 min validity (:24), 60 s resend (:25), 5 sends per hour (:26), 24 h keep (:29), 8 s WhatsApp send timeout (:28). Client-side phone sent by the form is E.164 (`vendor-request.controller.mjs:75-80`).

### 2. Keys and lookups
- By id: verify and status (`verifyCode`, `codeStatus`, `codePhone`; :150, :169, :175).
- Rate limit by phone and time (`records.values()` filter, :118; supersede scan :136).
- Indexes needed in SAP: (CHANNEL, ADDRESS, SENT_AT), as S8.
- `phoneSentTo` (`phone-verification.mjs:62`, used by `vendor-checks.mjs:53`) needs the phone for a verification id, at submit time. In SAP that is the same row read.

### 3. Status and transitions
Same as S8 (`statusOf` :56-62; `DEAD` :33-37): verified, superseded, locked, expired, pending; plus not_found (:170). Transitions as S8 (new send supersedes at :136; attempts at :156; verify at :160).

### 4. Children
None.

### 5. Lifecycle
- Create: after the WhatsApp message is accepted (`deliver` returns null, :133-134), then insert (:137). Failure means no record and a 503 or 502 reply (:98-110).
- Update: attempts (:156), verifiedAt (:160), supersededAt (:136).
- Delete: pruned at send time after 24 h (:117). Never pruned otherwise.
- Concurrency: the same race as S8. `await deliver` (:133) happens before the rate check's result is recorded (:137). Two concurrent sends for one number can both pass the 60 s check (:118-124). Fix with a conditional insert or a lock on (CHANNEL, ADDRESS) before sending.
- Replay: a second verify of a verified id returns verified (:153), idempotent.
- Hash key: same as S8, `AUTH_SECRET_KEY` (:42). Hash input is `id:code` (:43), differs from email (`email:id:code`), so the two hash spaces do not match. Not a problem, but keep them separate if the table is shared.
- Logs: never the number or the code (header lines 16-17; warning text :98, :109 contains no number).

### 6. Volume
As S8. Each send costs a WhatsApp message (cost per message not known).

### 7. Proposed SAP target
NEW-H-4 `LAS_VERIFICATION` with CHANNEL = `PHONE`, ADDRESS = E.164 number (CHAR 16), as in S8.

### 8. Edge cases, unverified
- `sendCode` is only used when `SHARED_SERVICE_API_KEY` is set (`phone-otp.mjs:64`, `phone-verification.mjs:35`). Otherwise the portal relay holds the codes and the phone map (S10); those codes live in the Customer Onboarding portal's store, outside LAS, which conflicts with the AGENTS.md rule. Needs a human decision.
- The phone in SAP is personal data.

---

## S10. Verification id to phone map (relay mode)

File: `server/integrations/phone-verification.mjs:27-30` (Map `sentTo`), `:34-45` (set), `:61-62` (`phoneSentTo` read).

### 1. Fields
`sentTo`: verification id (string) → `{ phone (string, E.164 as sent), at (ms) }`.

### 2. Keys
Verification id. Reads by id only.

### 3. Enums
None.

### 4. Children
None.

### 5. Lifecycle
Set only when the portal answers a send with 200 and a `verification_id` (:38-43). Pruned at insert time after 24 h (:41). Used only in relay mode (`whatsappConfigured()` false and `portalApiUrl` set). The `sentTo` entry is the only LAS-side record of the phone in that mode. Lost on restart (the header, lines 18-21, says the maker verifies again).

### 6. Volume
One entry per relayed send.

### 7. Proposed SAP target
If relay mode stays, the same NEW-H-4 row can carry it (CHANNEL PHONE, ADDRESS). Otherwise drop relay mode when `SHARED_SERVICE_API_KEY` is always set; then S10 disappears with S9's table. Decision needed (see S9 edge case).

### 8. Edge cases
`phoneSentTo` prefers the local record (`codePhone`, :62), then `sentTo`. Two sources for one fact.

---

## S11. Sessions (signed token, stateless)

File: `server/workspace/sessions.mjs` (all). Callers: `server/controllers/auth.controller.mjs:1, 10, 37, 58`; `server/middleware/auth.mjs:5, 21, 23`.

### 1. Fields (token, not stored)
Token: `v1.<base64url {"u": username, "e": expiry ms}>.<base64url HMAC-SHA256 signature>` (:9, :33-34). Fields: u (string, role name), e (number ms). Cookie `las_session` (middleware/auth.mjs:9) and Bearer header.
Session length: `SESSION_HOURS = 8` (auth.controller.mjs:10).
Secret (sessions.mjs:17-21): `SESSION_SECRET` if set; else HMAC-SHA256 of `LAS_DEMO_PASSWORD` with the key `las-session-v1`; else 32 random bytes per process.

### 2. Keys
None stored. The token itself is the key for revocation (S12).

### 3. Enums
`signed` set = `["v1"]` (:26). No other version accepted.

### 4. Children
None.

### 5. Lifecycle
- Issue: login (auth.controller.mjs:37). No store write.
- Validate: each request (middleware/auth.mjs:21-23); signature, expiry, and revocation (S12) checked.
- Sign-out: `deleteSession` (sessions.mjs:57-66; auth.controller.mjs:58) adds the token to the in-memory revocation map (S12) and clears the cookie.
- No refresh; expiry at 8 h.

### 6. Volume
Per signed-in user, per 8 h.

### 7. Proposed SAP target
No table for validity: the signature and expiry are enough, and stateless sessions need nothing from SAP (matches `docs/SAP-PERSISTENCE-REQUIREMENTS.md` section 1, which says sessions can be stateless). Revocation (S12) needs NEW-H-5 or must be dropped.

### 8. Edge cases, unverified
- If none of the three secrets is set, every instance has its own random secret; a sign-in on one instance fails on another (sessions.mjs:20). Confirm the Azure settings set `SESSION_SECRET`.
- A change of `LAS_DEMO_PASSWORD` changes the session key for all users. Unverified whether that is intended.
- `docs/SAP-PERSISTENCE-REQUIREMENTS.md:15` and `:101` still say sessions are in SQLite. Stale: the code is stateless. Update the doc.

---

## S12. Sign-out revocation list

File: `server/workspace/sessions.mjs:29, 45, 57-66`.

### 1. Fields
`signedOut` Map: full token string → expiry ms (from the token's `e` claim, or now + 24 h if the token does not parse, :60-65).

### 2. Keys
Full token string. The token is up to a few hundred characters; a hash is safer.

### 3. Enums
None.

### 4. Children
None.

### 5. Lifecycle
Added on logout (`deleteSession`). Pruned on every logout call (:58), not on validation. Survives until the token's own expiry (max 8 h, `SESSION_HOURS`). Lost on restart and not shared between instances, so a logged-out token keeps working on any other instance or after a restart (until its 8 h expiry).

### 6. Volume
One entry per sign-out, for at most 8 h each.

### 7. Proposed SAP target
NEW-H-5 `LAS_SESSION_REVOKED`: TOKEN_HASH CHAR 64 (SHA-256 of the token, key), EXPIRES_AT TIMESTAMPL. Read on every request (`findSessionUsername`, :45), so it needs a fast read. Alternative: drop the revocation and keep the 8 h token (decision: security versus SAP load on every request).

### 8. Edge cases
- Reading the list on every authenticated request is a SAP read per request, a load concern (see S6).
- The check (:45) runs after the signature check, so forged tokens are not looked up.

---

## S13. Login throttle

File: `server/middleware/login-throttle.mjs` (all). Caller: `server/controllers/auth.controller.mjs:6, 26` (`throttleLogin(req.socket.remoteAddress)`).

### 1. Fields
`attempts` Map: key (client address, string) → array of timestamps (ms). Only timestamps in the last 60 s are kept (:7-9); the array is rewritten on each attempt (:15-16).

### 2. Keys
`req.socket.remoteAddress` (IP string, up to 45 chars for IPv6).

### 3. Enums
None. Limit: 10 attempts per 60 s (:10); error 429 (:11-13).

### 4. Children
None.

### 5. Lifecycle
- Each login request is counted, successful or not, before the username and password are checked (auth.controller.mjs:24-26).
- Keys are never deleted; an address that stops calling stays in the Map (the filter only empties its array).
- Per process: a restart resets all counts; instances do not share counts.

### 6. Volume
One write per login attempt. Small.

### 7. Proposed SAP target
NEW-H-6 `LAS_LOGIN_ATTEMPT`: CLIENT_KEY CHAR 45 (key part 1), ATTEMPT_AT TIMESTAMPL (key part 2), with rows older than 1 min purged on each insert. Every login would then write to SAP. Note: any SAP write through `sapRequest` clears the workspace and invalidates caches (`sap/client.mjs:239-240`), so write this table without going through that client path, or the cache invalidation would fire on every login attempt. Alternative: enforce the limit at the platform (Azure front door or API management) and drop this store.

### 8. Edge cases, unverified
- `req.socket.remoteAddress` on Azure Functions is probably the platform's internal address, so all users may share one bucket (10 attempts per minute for everyone). Not verified in the deployment; check whether `x-forwarded-for` is used anywhere (no use found in `server/`).
- Only the password check is counted; the user-not-found branch also counts (it is after throttle, auth.controller.mjs:26-29).

---

## Files found outside this scope (not reported in full)
- `src/api/client.js:25-45`: session token in `sessionStorage` (`las-session-token`). Not localStorage, but it is storage in the browser for the auth token. Decide with the auth scope.
- `src/utils/navFilter.js:9-41`: filter preset in `sessionStorage` (`las-nav-filter`, expires after 60 s). Per-tab UI state; candidate for dropping.
- `data/table-layouts.json` is written by S1 (default path, `table-layouts.controller.mjs:22`). Other `data/*.json` files belong to other scopes.

## Open items and things not verified
- Count of table ids in use (S1 volume).
- Snapshot size of the workspace (S6) and of each lookup list (S7): not measured.
- Whether `AUTH_SECRET_KEY`, `SESSION_SECRET`, `SHARED_SERVICE_API_KEY`, `EMAIL_VERIFICATION_VIA`, `SMTP_*` are set in each environment: not checked (config is outside this scope).
- Whether the platform puts a proxy in front of the API (affects S13 and S8 IP handling).
- Whether the phone/relay path to the Customer Onboarding portal (S9, S10) is kept, since its store is outside LAS and outside the AGENTS.md rule.
- The races in S8 and S9 are read from code only; not reproduced.
- No SAP table definitions were checked (no ABAP or SAP metadata for NEW-H tables exists yet); types above are proposals.
