# Schema report: documents (scope NEW-I)

Repo: C:/Users/FSL153 Rakshit/Projects/Loans-Against-Securities (read only). Paths are relative to `server/` unless they start with `src/`, `config/` or `docs/`.

Rule that applies (AGENTS.md): all data storage, caching and file storage must be on SAP. Tables on SAP; files in SAP DMS (temporary and permanent), tracked via SAP tables. Nothing in files, sqlite, or remote DBs.

## Summary of what is off-rule

1. **Portal document store is on local disk, not SAP.** `workspace/portal-document-store.mjs` holds the portal's pushed files as `<dir>/<application id>/index.json` plus one `.bin` per document, default `data/portal-documents/` (env `PORTAL_DOCUMENT_STORE`). This is the only store in scope that breaks the rule. It is the main migration item (see NEW-I-1).
2. **Customer documents (T017 + DMS C67), sanction documents (T015 + DMS C65), and closure documents (DMS + closure row)** already live in SAP. Their gaps are listed per store below.
3. **T016 (drawdown documents) has no code in this repo.** The only reference is a comment at `integrations/sap/customer-documents.mjs:8`. Unverified, not in scope of any file here.

---

## Store A: Portal application held documents (LOCAL DISK, must move)

Files: `workspace/portal-document-store.mjs` (146 lines), `controllers/portal-application-documents.controller.mjs` (57 lines), `integrations/portal-customer.mjs` (storeApplicationDocuments, lines 163-224), `integrations/portal.mjs` (getDocument, 132-141; readHeldFile at 135), routes at `routes/index.mjs:200-201`, env docs `.env.example:61-64`.

### 1. Fields (held index entry)
Written at `workspace/portal-document-store.mjs:121`:

| field | JS type | max / validation | required | default | where |
|---|---|---|---|---|---|
| id | string | portal's document id, 1..100 chars trimmed (`controllers/...controller.mjs:38`); must be unique within push (`:39`); used as hex filename | yes | none | controller:38-39, store:121 |
| type | string | non-empty (`controller:41`); portal's label, not validated against SAP | yes | none | controller:41, store:121 |
| doc_type | string | optional, trimmed; portal key pan/aadhaar/gstin/bank/cin/other or a shared type id | no | "" | controller:47, store:121 |
| original_name | string | trimmed, non-empty via extension check; `documentProblem` requires .pdf/.jpg/.jpeg/.png (`services/vendor-request-rules.mjs:113`) | yes | none | controller:42, store:121 |
| size | integer (bytes) | integer check (`controller:44`); must be > 0 and <= 5 MB (`vendor-request-rules.mjs:114-115`, `DOCUMENT_MAX_BYTES` = 5*1024*1024 at :107); when bytes sent, must equal base64 decoded length (`services/customer-document-rules.mjs:108`) | yes | none | controller:43-46, store:121 |
| file | string | server-generated: hex of UTF-8 of `id` + `.bin` (`store:34`) | server | n/a | store:121 |
| bytes (input only, not persisted in index) | Buffer | from base64 `content_base64` (`controller:47`) | optional | n/a | controller:47 |

Index top level (`store:10-11`, `store:127`): `{ version: 1, round, documents: [...] }`. `round` is a positive integer (`controller:31`), not checked against prior rounds. `version` = `STORE_VERSION` 1 (`store:24`).

Per-push body (`controller:4-5`): `{ round, documents: [...] }`, at most 16 entries (`MAX_FILES`, `controller:20`).

### 2. Keys, uniqueness, lookups
- Primary key: application id, numeric, 1..10 digits (`appId`, `store:27-31`). Directory name is the id.
- Document key within an application: `id` (string). Unique within a push (`controller:39`). Across pushes, `replaceHeld` matches by `String(id)` (`store:119`, `store:50`).
- File name key: hex(UTF-8(id)) + ".bin" (`store:34`). Note: an id of 100 non-ASCII characters can be up to 400 bytes, so the filename is up to 804 chars, which exceeds the 255-byte NAME_MAX on common filesystems. Edge case, unverified on Windows.
- Lookups: `readHeldFile(id, docId)` by document id (`store:49-50`, called from `portal-customer.mjs:211` and `portal.mjs:135`). `readHeld(id)` returns the full list (`store:37`).
- Lock key: `<dir>.lock` (sibling file, `store:61`), mkdir-style `wx` lock.

### 3. Status / enum values
None. No status. `type` and `doc_type` are free text from the portal. The SAP mapping is by lookup (see store B, `portal-customer.mjs:175`: pan->D01, aadhaar->D02, gstin->D03, bank->D04, cin->D05, other->D06). Unknown types get a 400 at approve (`portal-customer.mjs:200`).

### 4. Arrays / nested
One array: `documents[]` in the index (no child tables). Max 16 per application (`MAX_FILES`).

### 5. Lifecycle
- **Create/update:** PUT `/api/customer-portal/portal-applications/{id}/documents` (`routes/index.mjs:201`, `controllers/...controller.mjs:52-56`). Full-set semantics: listed entries with bytes are written, listed entries without bytes keep the held file (`store:118-124`, `:121`), held entries not listed are deleted (`store:128-130`, `:130` removed count).
- **Delete:** `clearHeld` removes the whole application dir after SAP has all files (`portal-customer.mjs:222`, `store:137-146`). Not deleted if an earlier step throws (`portal-customer.mjs:213-222` comment: "Only now that every file is in SAP").
- **Retention/TTL:** none. Held files persist until the Approve for that application (or the customer's push listing none). An application that is never approved keeps its files forever. Unverified: whether the portal ever sends a delete for a rejected application. No code path clears on reject.
- **Replay/idempotency:** PUT is a full-set replace, so a repeat is safe (same result). Approve is idempotent at the SAP side via the skip check (see store B), not via this store.
- **Concurrency:**
  - PUT takes `<dir>.lock` (`store:113`, `:140`). Lock waits 50 x 100 ms, then 503 (`store:76`). A lock older than 60 s is treated as stale and removed (`store:75`).
  - **Race (important):** `storeApplicationDocuments` reads the held index (`portal-customer.mjs:182`, `:211`) and calls `clearHeld` (`:222`) without taking the lock. A PUT that lands during an Approve can be lost: `clearHeld` removes a set the PUT just wrote. The next Approve then sees no files for that document.
  - Two Approves for one application can run concurrently (the route layer has no lock; `portal.controller.mjs:125-173`).
- Write order: each `.bin` through tmp+rename+fsync (`store:82-103`), then index.json last as commit (`store:127`). Orphan `.bin` swept on next write (`store:129`). Rename retry on EPERM/EBUSY/EACCES, 5 tries (`store:96-100`).
- Read: missing index = empty (`store:39`). Unparseable index = 500, never replaced (`store:43-45`).

### 6. Volume / size
- Per file: 5 MB max (`DOCUMENT_MAX_BYTES`, `vendor-request-rules.mjs:107`). Per push: 16 files (`controller:20`). Worst case 80 MB per application.
- Body cap: `BODY_LIMIT = 16 * ceil(5*1024*1024*4/3) + 1 MB` = 112,896,688 bytes, about 107.7 MiB (`controller:22`). Reading uses that limit (`controller:55`).
- Number of applications: unknown; no volume hint in code. Unverified.
- Storage location: `PORTAL_DOCUMENT_STORE` or `data/portal-documents` (`store:25`). `.env.example:61-64` says a deployed app must point it at storage that survives restarts.

### 7. Files / blobs
- Each file is raw bytes in `<id-hex>.bin`. MIME type is derived from extension at read time (`portal.mjs:134`, `services/customer-document-rules.mjs:66-67`): pdf, png, jpg, jpeg only.
- Proposed SAP target: bytes to SAP DMS (`lasDms`, `ZFS_SB_ALMDMSDOC_O4_API`, `Document/SAP__self.Upload`, `services/...` as in store B), tracked in a new SAP table (NEW-I-1 below). The DMS upload has no document-type category of its own for temporary files; document type TRM is what the DMS service's own docs use (`config/sap-services.json` lasDms `table` field). The DMS `Description` is 40 chars max (`customer-documents.mjs:100`).

### 8. Proposed SAP target
**NEW-I-1: held portal application documents** (new table, one row per document):
- `APPNO` (portal application id, NUMC 10, key)
- `DOCID` (portal document id, CHAR 100, key)
- `ROUND` (NUMC, submission round)
- `PORTAL_TYPE` (CHAR, portal `type`, label)
- `DOC_TYPE` (CHAR, portal key pan/aadhaar/... or empty)
- `ORIG_NAME` (CHAR 200, matches T017 FILE_NAME)
- `FILE_SIZE` (INT, bytes)
- `DMS_DOCNO` (CHAR 25, DMS DocumentNumber of the temporary upload)
- `DMS_DOCVER` (CHAR 2)
- `CREATED_BY`, `CREATED_ON`, `CHANGED_ON` (SAP audit fields)
- Lock: SAP enqueue on APPNO (replaces `<dir>.lock`); a DMS flag (SetDeletionFlag) replaces `clearHeld`'s file removal.
- Not in scope to choose the table number: the task said T020-T022 are not to be reused, so use NEW-I-1.

### 9. Edge cases / unverified
- Race: PUT during Approve loses data (see 5). Needs a SAP enqueue or a compare-and-set on `round` before `clearHeld`.
- `storeApplicationDocuments` compares `h.fileName === name` with the raw `original_name`, but T017 stores `baseName(name)` (`customer-documents.mjs:206`). A name with a path separator would not match, so a retry re-uploads and creates a duplicate DMS file. Edge case.
- `held.some` compares holder strictly (`portal-customer.mjs:214`), while `sameHolder` in `customer-documents.mjs:179-182` treats "" and "signatory" as the same slot. Mismatch is possible on retry.
- `readHeld` returns `round` as `Number(held.round) || 0`, so a corrupt round silently becomes 0 (`store:42`).
- Dir is per application (not per round). Round history is not kept (only the last push).
- Not yet verified: whether the portal keeps a reject path that should clear held files.

---

## Store B: Customer request documents (T017 + DMS C67) — already SAP

Files: `integrations/sap/customer-documents.mjs` (308 lines), `controllers/customer-document.controller.mjs`, `services/customer-document-rules.mjs`, `services/document-requirements.mjs`, `services/document-checklist.mjs` (holder checks), `integrations/sap/document-types.mjs`, `integrations/portal-documents.mjs`.

### 1. Fields (T017 link row: `ZAPI_FS_LAS_WEB_T017_O4`, entity `LasCustomerDocument`, service `lasCustomerDoc`)
Written at `customer-documents.mjs:197-214`, read via `toDoc` (`:60-78`):

| field (SAP) | JS (read/write) | max / validation | required | default | where |
|---|---|---|---|---|---|
| RequestID | string | `^[A-Za-z0-9]{1,10}$` (`services/customer-document-rules.mjs:96`); T009 REQUEST_ID is 10 | yes | none | :198 |
| DocNumber | string (unpadded digits) | `^\d{1,25}$` (`rules:98`); DMS number; key | yes | from DMS Upload | :199, :194 |
| DocVersion | string | "00" default (`:63`, `:194`) | yes | "00" | :200 |
| DocCategory | string | the C67 category from lasDocTypes defaults.CustomerCategory (`document-types.mjs:22-27`, default C67 in `config/sap-services.json`) | yes | "C67" | :201 |
| DocType | string | SAP code D01..D06 from ZFS_T_018 (`document-types.mjs:35-41`) | yes | none | :202 |
| Holder | string | "" (customer), "signatory", or "ki:<PAN>" (`services/document-requirements.mjs:14`: `^(signatory|ki:[A-Z]{5}[0-9]{4}[A-Z])?$`, HOLDER_MAX 20 at :15) | no | "" | :203 |
| DocTypeId | string | shared type id `^[a-z][a-z0-9_]{0,63}$` (`document-requirements.mjs:12`), 25 ids in `DOCUMENT_TYPES` (:17-43) | no (LAS always writes it) | derived via `typeIdOfSap` (:52) for legacy rows | :204 |
| Description | string | DMS Description cut to 40 (`:100`, `:205`) | no | type label | :205 |
| FileName | string | baseName, cut to 200 (`rules:82`, comment at `:81`) | yes | none | :206 |
| MimeType | string | from extension: pdf, png, jpg, jpeg (`rules:66-67`), else "" | yes | "" | :207 |
| FileSize | integer | the client's size; must equal decoded bytes on upload (`rules:108`) | yes | none | :208 |
| Comments | string | TEXT255, not nullable (comment `:210-211`) | yes | "" | :209 |
| CreatedBy | string | SAP user, cut to 12 (`:49`) | yes | username | :210 |
| CreatedDate / CreatedTime | date / time | `localStamp()` | yes | now | :212-213 |
| ChangedBy | string | cut to 12, lowercased on read (`:76`) | replace only | | :237 |
| ChangedDate / ChangedTime | date / time | | replace only | | :238-239 |
| @odata.etag | string | used as If-Match on PATCH and DELETE (`:242`, `:271`) | server | "*" fallback | |

### 2. Keys, uniqueness, lookups
- Primary key: `(RequestID, DocNumber)` (`linkPath`, `customer-documents.mjs:46-47`).
- Lookup by request: `RequestID eq '<id>'` ordered by `DocType,DocNumber` (`:126-130`). Reads all pages (`readAll`, max 50 pages, `security-class.mjs:57-69`).
- Lookup by partner: T009 rows where BusinessPartner = partner, top 20 (`documentsOfPartner`, `customer-documents.mjs:302`), then T017 per request (`:306`).
- Uniqueness rules in code (not in SAP): one file per (DocTypeId, holder) for every type except "other" (max 1, `document-requirements.mjs:56`), and "other" max 30 (`OTHER_MAX_FILES`, `:55`). Checked by count before insert (`customer-documents.mjs:183-190`). **Race:** this is a read-then-insert with no lock, so two concurrent uploads of the same single-file type can both pass.
- Holder "" and "signatory" are one slot (`:179-182`).

### 3. Status / enums
- DocCategory: "C67" (from SAP defaults; `config/sap-services.json` lasDocTypes `CustomerCategory`).
- DocType: D01..D06 (C67 types read from ZFS_T_018 at runtime, `document-types.mjs:44-49`; labels D01 PAN card, D02 Aadhaar card, D03 GST registration certificate, D04 Bank account proof, D05 CIN, D06 Other supporting documents; `docs/SAP-INTEGRATION.md:83`).
- DocTypeId: 25 ids (`document-requirements.mjs:17-43`). Mapping: pan->D01, aadhaar->D02, gstin->D03, bank->D04, cin->D05, all others -> D06 (`:45-56`).
- Holder: "", "signatory", "ki:<PAN>" (`:14`).
- Mandatory types: D01 and D02 in SAP defaults (`config/sap-services.json`, `MandatoryDocTypes: ["D01","D02"]`), overridden per customer type (`customer-document-rules.mjs:18-42`: Individual needs D02, Organization needs D01).
- Document locking: `documentsLocked` if request status Approved or Rejected, or SAP customer exists (`rules:114-115`). Message `LOCKED_MESSAGE` (`:116`). Enforced by `assertRequestWritable` (`customer-documents.mjs:105-109`). The portal store path bypasses it (`portal-customer.mjs:176`: `assertWritable: async () => {}`).

### 4. Arrays / nested
No child tables. Holder-scoped rows are flat rows of the same link table. Key individuals are a separate SAP table (`lasKeyInd`, T023, `config/sap-services.json:341-349`), read for the checklist (`customer-documents.mjs:145`) but not written here.

### 5. Lifecycle
- **Create (upload):** `customer-documents.mjs:166-218`. Order: check file (`:167`) → check type (`:169-173`) → assertWritable (`:175`, request must exist and not be locked) → count check (`:183-190`) → DMS Upload POST `Document/SAP__self.Upload` (`:192`) → link POST (`:215`). If the link POST fails, DMS doc is flagged for deletion (`undone`, `:216`, `:88-94`). If the flag fails too, the error says so.
- **Replace:** DMS `CreateNewVersion` (`:226`), then PATCH link with If-Match (`:241`). A failed PATCH flags the new version (`:245`).
- **Remove:** DELETE link with If-Match (`:270`), then flag each version 00..DocVersion (`:274-279`). A flag failure after delete is a warning (`:280-282`).
- **Retention/TTL:** none in code. Documents stay as long as the link row exists. DMS has no physical delete; only deletion flags (`customer-documents.mjs:6` comment, `:19-20`).
- **Replay/idempotency:** upload is NOT idempotent. A repeat after the DMS step but before the link insert leaves an orphan DMS document (no link). The orphan is flagged only if the link fails with a response, not if the process dies between the two calls. Portal approve path is idempotent at the link level: `skipped` if same docType, fileName and holder already linked (`portal-customer.mjs:214-217`).
- **Concurrency:** no lock (see 2). `replace` relies on the link's ETag (`:241`). `remove` relies on the ETag (`:270`).
- **Known SAP quirk:** a GET right after a PATCH/DELETE on the same HTTP session returns 501 on this release; `client.mjs` drops the session and retries (`customer-documents.mjs:25-26`).

### 6. Volume / size hints
- Per file: 5 MB (`DOCUMENT_MAX_BYTES`, `vendor-request-rules.mjs:107`). DMS timeout 120 s (`config/sap-services.json` lasDms `timeoutMs: 120000`, comment `:358`).
- Upload body limit: 8 MB (`UPLOAD_BODY_LIMIT`, `rules:79`), for base64 of 5 MB.
- Per request: D01..D05 one each; D06 up to 30; plus other ids (`other` cap 30, `document-requirements.mjs:55`). Roughly 6 to 36+ files per request, depending on how the 25 ids are used.
- Per partner: up to 20 requests (`MAX_PARTNER_REQUESTS`, `customer-documents.mjs:296`).
- Number of link rows overall: not hinted.

### 7. Files / blobs
- Content: base64url WITH "=" padding to DMS (`rules:84-87`, `toSapBase64`). Read back via `GetOriginal()` (`:253-256`), then converted back to base64.
- Allowed types: PDF, JPG, JPEG, PNG only (`vendor-request-rules.mjs:108`). MIME from extension only (`rules:66-67`).
- DMS service: `ZFS_SB_ALMDMSDOC_O4_API`, document type TRM (`customer-documents.mjs:3` and `config/sap-services.json` lasDms `table`). Permanent storage: the DMS document itself.
- No temporary storage in SAP DMS for customer docs; the temporary form is the portal store (Store A).

### 8. Proposed SAP target
- **Existing:** ZFS_LAS_WEB_T017 (`lasCustomerDoc`). Columns LAS already writes: RequestID, DocNumber, DocVersion, DocCategory, DocType, Holder, DocTypeId, Description, FileName, MimeType, FileSize, Comments, CreatedBy/Date/Time, ChangedBy/Date/Time. Holder and DocTypeId are described in `docs/abap/ZFS_LAS_WEB-key-individuals-and-holder.md` (spec 2026-11-24, status in SAP not verified).
- **Needed (if not already in T017):** nothing new for Store B beyond those columns, unless the DMS-orphan problem needs a journal (see NEW-I-2).
- **Optional new table NEW-I-2:** a DMS upload journal, `(DMS_DOCNO, DMS_DOCVER, REQUEST_ID, STATUS: uploaded|linked|flagged, CREATED_ON)`, so a crash between upload and link can be found and flagged. Keeps upload idempotent by a client key.

### 9. Edge cases / unverified
- `upload` count check is not atomic (see 2).
- `DocTypeId` falls back to `typeIdOfSap(DocType)` for legacy rows (`customer-documents.mjs:68`, `:152`).
- `FileName` is stored after `baseName` (truncated to 200), but the portal dedup uses the raw name (see Store A edge).
- `Comments` is always "" on upload (`:209`, comment says the form does not ask for it).
- `CreatedBy`/`ChangedBy` cut to 12 and lowercased on read; stored upper or lower not verified.
- T017 key is RequestID + DocNumber, not DocNumber alone. A DMS document number linked to two requests is not prevented.
- Unverified: whether SAP enforces the RequestID length 10 and DocType D01..D06 domain on T017.

---

## Store C: Sanction documents (T015 + DMS C65) — already SAP

Files: `integrations/sap/sanction-documents.mjs` (169 lines), `integrations/sap/sanction-agreement.mjs` (callers at :95, :143, :169, :216, :265), `controllers/sanction-document.controller.mjs`, `integrations/portal-agreements.mjs:172`, `src/utils/sanctionAgreement.js` (agreementComments, parseAgreementComments, AGREEMENT_DOC, SIGNED_PDF_MAX).

### 1. Fields (T015: `ZAPI_FS_LAS_WEB_T015_O4`, entity `LasSanctionDocument`, service `lasSanctionDoc`)
Written at `sanction-documents.mjs:115-131`; read via `toSanctionDoc` (`:74-89`):

| field | JS | max / validation | required | default | where |
|---|---|---|---|---|---|
| CompanyCode | string | `^[A-Za-z0-9]{1,4}$` (`sanction-document.controller.mjs` keyOf) | yes | none | :116 |
| SrNo | string | `^\d{1,8}$` (controller); stored without leading zeros (`:117`) | yes | none | :117 |
| DocNumber | string | digits, `^\d{1,25}$` (`customer-document-rules.mjs:98`) | yes | DMS | :118 |
| DocVersion | string | "00" default (`:78`) | yes | "00" | :119 |
| DocCategory | string | `defaults.Category` of lasSanctionDoc = "C65" (`sanction-documents.mjs:45-52`, `config/sap-services.json:65`) | yes | "C65" | :120 |
| DocType | not written | T015 has no DocType (`:121`) | n/a | n/a | read via Comments |
| Description | string | 40 (`:107`, `:122`) | no | SAP's C65 name or LAS name | :122 |
| FileName | string | baseName, 200 (`:102`) | yes | none | :123 |
| MimeType | string | always "application/pdf" (`:108`, `:124`) | yes | "application/pdf" | :124 |
| FileSize | integer | bytes.length (`:125`) | yes | none | :125 |
| DocDate | date | localStamp date (`:126`) | yes | now | :126 |
| Comments | string | max 255 (`:127`, comment at `sanction-agreement`, "about 130") | no | "" | :127 |
| CreatedBy | string | 12 (`:33`) | yes | username | :128 |
| CreatedDate / CreatedTime | date / time | localStamp | yes | now | :129-130 |
| ChangedBy / ChangedDate / ChangedTime | | PATCH only (`:147-149`) | setComments only | | |
| @odata.etag | string | If-Match (`:150`) | server | "*" | |

Comments format (`src/utils/sanctionAgreement.js:61-86`): `type=<D03|D04|D05> v<version> sha256=<64 hex>[ sig=<page>,<x>,<y>,<w>,<h>][ withdrawn]`. Parsed back by `parseAgreementComments`.

### 2. Keys
- Primary key: (CompanyCode, SrNo, DocNumber) (`sanctionDocPath`, `:41-42`).
- List: CompanyCode + SrNo (`:93-94`), sorted by docType then docNumber (`:95`).
- SrNo is the T001 application key ("Request Id", controller `:24`).

### 3. Status / enums
- DocType (from Comments): D03 Dossier, D04 agreement as offered, D05 agreement as signed (`config/sap-services.json:66`, `src/utils/sanctionAgreement.js:44`).
- Category C65. SAP labels for C65 from ZFS_T_018 (`sanctionDocLabels`, `:60-70`), cached once per process in a module variable (`:59`), which is a cache (rule concern, see edge cases).
- Withdrawn flag in Comments (` withdrawn`, `parseAgreementComments`).

### 4. Arrays / nested
None. The signature block is inside Comments as text (`sig=...`).

### 5. Lifecycle
- Create: `upload` (`:100-136`): DMS Upload, then T015 POST; a refused link flags the DMS doc (`undone`, `:134`).
- Update: `setComments` only (`:139-153`), used to withdraw an offered agreement (`sanction-agreement.mjs:216`). No delete path.
- Retention: none in code.
- Replay: the offer/sign flows check state before upload (`sanction-agreement.mjs:95-144`, `:262-266`). A repeat upload of the dossier is guarded by `state.dossier` (sanction-agreement.mjs ~ line 140). Not verified beyond that.
- Signed agreement: `isPdf` check and size cap 10 MB (`SIGNED_PDF_MAX`, `sanction-agreement.mjs:242-243`, `sanctionAgreement.js:116`). The offered and dossier PDFs have no size cap in code.

### 6. Volume / size
- Per application: one dossier, one or more offered versions (version counter `nextVersion`, `sanction-agreement.mjs:98`), one signed. Growth unbounded by version count; not hinted.
- Signed PDF: 10 MB. Others: not capped in code.

### 7. Files / blobs
- DMS: service lasDms, Content base64url with "=" padding (`toSapBase64`). MimeType fixed PDF. Read via `GetOriginal()` (`:162`), then base64ToBytes.
- Every file is a PDF (header comment `sanction-documents.mjs:10`); not checked on upload except the signed file (`sanction-agreement.mjs:242`).

### 8. Proposed SAP target
- **Existing:** ZFS_LAS_WEB_T015 (`lasSanctionDoc`). No new column needed for the code as written.
- **Optional change:** add a DocType column to T015, so the type does not live in a text field that is parsed back by regex (`parseAgreementComments`). Would need an ABAP change; not required for the current code. Keep the sha256 in Comments or add a column.
- **Optional change:** a withdrawn flag column instead of the text token.

### 9. Edge cases / unverified
- `sanctionDocLabels` caches labels in a module-level variable (`sanction-documents.mjs:59-70`). That is process cache of SAP data, which the AGENTS.md rule prohibits, and labels never refresh until restart. A SAP name change is not seen until restart.
- Comments is TEXT255; `agreementComments` says about 130 chars, so room is ok, but the `sig=` block with long decimals could approach the cap. Unverified.
- Dossier PDF size is not capped.
- The sanction doc list is read without a lock; two Approves could upload two dossiers (guarded only by `state.dossier`).

---

## Store D: Loan closure documents (DMS + closure row) — already SAP, no link table

Files: `integrations/sap/closure-dms.mjs` (40 lines), `integrations/closure-processor.mjs:123-146` (documentsStep), `docs/LOAN-CLOSURE.md:175-179`.

### 1. Fields
- Upload body (`closure-dms.mjs:25-31`): FileName = document.name (no cap), MimeType fixed "application/pdf", Description = `${title} ${closureNo}` cut to 40 (`:29`), Content = base64url with "=" padding (`:30`).
- Return: DMS DocumentNumber, unpadded (`:37`).
- Closure row fields written by the processor (`closure-processor.mjs:124-135`): `ZmailedOn` (timestamp, `:113`), `ZdmsRef` (letter DMS number), `ZdmsCert` (certificate DMS number). Source in `closure-processor.mjs:123-127`. Closure row table is not in this scope (the lasClosure service, `closure-processor.mjs`).
- Read back: `letterDocNo` and `certificateDocNo` on the closure object (`closure-processor.mjs:125`).

### 2. Keys
- Closure row key: closure number (`closure.closureNo`, `closure-dms.mjs:29`); outside this scope.
- DMS: DocumentNumber.

### 3. Status / enums
- Document keys: `letter` and `certificate` (`closure-processor.mjs:124`). Titles: "Loan Closure Letter", "No Dues Certificate" (`docs/LOAN-CLOSURE.md:176`).
- Step state: done / failed (via `STEP_STATE`, outside scope).

### 4. Arrays / nested
None.

### 5. Lifecycle
- Documents are emailed once (`ZmailedOn` set before filing, `closure-processor.mjs:113-119`); the DMS filing runs after that, so a DMS failure does not repeat the email.
- Filing per document: skipped if its number is already on the closure (`:127`). Retries are the processor's own.
- Upload has no idempotency key (`closure-dms.mjs:9-11`). A timeout (502/504) may leave a stored file (`:33-34`). Retry can store a duplicate DMS file.
- No link table, no DMS category (`closure-dms.mjs:6-9`). Documents are found only through the closure row.

### 6. Volume / size
- No size cap in code. Two PDFs per closure.
- DMS timeout 120 s (lasDms, `config/sap-services.json:358`).

### 7. Files / blobs
- The PDFs are built from `closureDocuments` (`src/pages/closure/closureDocuments.js`, shared server/browser). Bytes are generated, not uploaded by the user. Not stored in LAS.

### 8. Proposed SAP target
- Existing closure row: add columns for `ZmailedOn`, `ZdmsRef`, `ZdmsCert` if not present (outside this scope; verify in the closure table scope).
- Optional: a DMS category for closure documents and a link table, like T017 (per `closure-dms.mjs:8-9`, an open point for the SAP team).
- Optional: NEW-I-2 journal (see Store B) to make the upload idempotent.

### 9. Edge cases / unverified
- Duplicate DMS files possible on 502/504 retry (no idempotency key).
- The step filing check uses the closure's stored numbers. If the save fails after upload, a number is lost. Unverified.

---

## Store E: Document type catalogues (read only) — not a store to migrate

- `integrations/sap/document-types.mjs`: reads ZFS_SD_DMSCATEGORY (lasDocTypes) DmsDocType rows for Category C67 (`:44-49`). Fields: DocType (code), Description (label, `:35-37`), `required` from MandatoryDocTypes (`:39`), `max` from `maxFiles` (`:40`, `services/customer-document-rules.mjs:56-59`: D06 = 30, others 1). Read through `readAll`. No LAS table.
- `services/document-requirements.mjs`: static config (25 type ids) in code, "plain data". This is configuration, not a store, but it is a list in code that must match SAP's C67 codes. It may need to become a SAP table if the rule is strict (see question for the team).

---

## Config and limits (all in scope)

| limit | value | where |
|---|---|---|
| per-file size (customer, portal, D06 etc.) | 5 MB | `services/vendor-request-rules.mjs:107` |
| allowed extensions | .pdf .jpg .jpeg .png | `services/vendor-request-rules.mjs:108` |
| signed sanction PDF | 10 MB | `src/utils/sanctionAgreement.js:116` |
| upload body (customer routes) | 8 MB | `services/customer-document-rules.mjs:79` |
| portal push body | ~107.7 MiB (16 x 5 MB base64 + 1 MB) | `controllers/portal-application-documents.controller.mjs:22` |
| portal push file count | 16 | `controllers/...:20` |
| customer D06 "other" count | 30 per (type, holder) | `services/document-requirements.mjs:55`, `customer-document-rules.mjs:58` |
| other types | 1 per (type, holder) | `services/document-requirements.mjs:56` |
| partner requests read | 20 | `integrations/sap/customer-documents.mjs:296`, `integrations/portal-documents.mjs:28` |
| DMS description | 40 | `customer-documents.mjs:100`, `sanction-documents.mjs:107`, `closure-dms.mjs:29` |
| T017 FILE_NAME | 200 | `customer-document-rules.mjs:82` |
| T015/T017 Comments | 255 | `sanction-documents.mjs:127`, `customer-documents.mjs:209` |
| T017 CreatedBy/ChangedBy | 12 | `customer-documents.mjs:49` |
| lock wait | 50 x 100 ms, stale after 60 s | `workspace/portal-document-store.mjs:75-76` |
| DMS timeout | 120 s | `config/sap-services.json` lasDms |
| readAll page cap | 50 pages | `integrations/sap/security-class.mjs:59` |

## Other open items

- Holder check and checklist: `services/document-checklist.mjs` (`checklist` :125, `holderProblem` :155, `resolveInboundHolder` :168). Not read in depth; holder rules beyond the regex are unverified.
- Frontend: `src/pages/customers/CustomerDocuments.jsx` and `src/pages/customers/PortalActionDialogs.jsx` hold drafts in component state (not read in depth, outside scope).
- `src/local-api/node/fs.js:57-62` makes fs functions unavailable in the browser build; the portal store is server-only.
- Tests that pin the current behaviour: `tests/portal-document-store.test.mjs`, `tests/portal-document-push.test.mjs`, `tests/sap-customer-documents.test.mjs`, `tests/customer-portal-documents.test.mjs`, `tests/portal-applications.test.mjs:20`, `tests/portal-demat.test.mjs:22`. Not read.
- T016: no code. Confirm with the team whether drawdown documents exist and where.
