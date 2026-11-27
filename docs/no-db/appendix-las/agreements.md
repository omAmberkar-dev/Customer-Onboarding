# Schema report: scope "agreements" (new-table prefix NEW-A)

Repo: C:/Users/FSL153 Rakshit/Projects/Loans-Against-Securities (read only). Paths below are relative to `server/` unless they start with `src/`, `config/` or `docs/`.

## 0. Summary and rule check

- The store today is ONE JSON file, `data/portal-agreements.json` (`workspace/portal-agreement-store.mjs:22`, overridable by env `PORTAL_AGREEMENT_STORE`). It holds six collections: `agreements`, `events`, `otpProofs`, `notices`, `renewals`, plus `version`. It is written whole (tmp file + rename, `updateStore` at :69-98) under a `<file>.lock` lock file.
- This breaks AGENTS.md ("all data storage ... on SAP"; "do not cache/store data in ... files"). Every record here must move to SAP tables. Evidence of intent in the repo: `.env.example:71` and `workspace/portal-agreement-store.mjs:6` both still describe the JSON file.
- Most of the business data is already in SAP: the PDFs (DMS), the offer/signed document links and their SHA-256 (ZFS_LAS_WEB_T015 Comments), the stage and signed date (ZFS_LAS_WEB_T001 SancStage, AgreementSignedOn). The JSON store only holds what SAP has no field for: signing evidence, the inbound replay ledger, OTP proof use, the outbound "agreement sent" notice outbox with retries, and renewal requests.
- Proposed: 5 new tables NEW-A-1 .. NEW-A-5 (section 7). No new storage for PDFs (already DMS).
- Dead code: `readAgreementEvidence` and `recordAgreementEvidence` (`workspace/portal-agreement-store.mjs:59-65`) have no callers outside the file (grep over the repo). Drop them in the migration.
- Stale references: `docs/LAS-PROMPT-SANCTION-AGREEMENT.md:14,152,153` names `controllers/customer-portal-agreements.controller.mjs`, which does not exist (the real file is `controllers/portal-agreements-v1.controller.mjs`). `docs/LAS-PROMPT-SANCTION-AGREEMENT.md:168` says the store sits "beside portal-loan-origin-store.mjs"; that file is not in the scope and was not checked.

## 1. Stores and their fields

Top-level document (`workspace/portal-agreement-store.mjs:25` EMPTY(); read at :28-35, merged over EMPTY so missing keys default; a corrupt file is refused with 500 and never replaced, :33).

| Collection | Key | Written by | Read by |
|---|---|---|---|
| `version` | - | every write (`STORE_VERSION = 1`, :21, :78) | none |
| `agreements` | agreementId | `portal-agreements.mjs:274-286` (keep) | `listAgreements` :149/:120; `readAgreementEvidence` (dead) |
| `events` | event_id (UUID, lowercased) | `keep` :275, renewal :309 | `replayOf` :199-204 |
| `otpProofs` | otp_proof_id (string <=100) | `keep` :276 | signedEvent :252 |
| `notices` (array) | eventId (UUID) | `queueSentNotice` :49-50; flush :108-120; prune :162-164 | `noticeStatus` :134-137; `resendNotice` :141; flush :87-96; tick :155-161 |
| `renewals` | agreementId | renewalEvent :302-308 | `itemOf` :121,:138; `getAgreementNotice` agreement-notice.controller.mjs:23-24 |

### 1a. `agreements[agreementId]` (written at portal-agreements.mjs:277-285)
- `customerId`: string, `text(body.customer_id)`; validated to digits <=10 by `customerIdOf` (:66-70, :193). Required.
- `signedAt`: string, `text(body.signed_at)`, not truncated; validated only as parseable ISO (:235). Required.
- `signedBy`: string, `text(body.signed_by).slice(0,200)`. Optional (empty allowed).
- `ip`: string, `text(body.client_ip).slice(0,64)`. Optional; format not validated.
- `evidence`: object, only keys in `EVIDENCE_KEYS` (:181-184, 14 keys), each value non-null/undefined, `String(v).slice(0,300)` (:273). Keys: issued_sha256, signed_sha256, signer_name, signer_designation, signer_mobile_masked, otp_channel, otp_verified_at, otp_proof_id, signature_method, details_confirmed_at, signed_at, ip, user_agent, signature_block_applied. All strings, <=300. Silent truncation (no error) — see edge cases.
- `signedSha256`: string, 64 lower-case hex (computed :232; equals body.document.sha256, checked :233).
- `receivedAt`: ISO string, server time (:284).
- Note: `agreements[id]` is overwritten on each keep (same key), so a repeated signed event rewrites it (with the same values, except `receivedAt`).

### 1b. `events[eventId]` (ledger; :275, :309)
- `digest`: 64 hex, SHA-256 over the stable (sorted-key) JSON of the WHOLE body (`digestOf` :56, `stable` :54-55). The body may contain an 8 MB base64 PDF; only the digest is kept.
- `type`: one of `portal.agreement.signed.v1`, `portal.agreement.renewal_requested.v1`, `portal.agreement.renewal_withdrawn.v1`.
- `agreementId`: string, 1-40 chars `[A-Za-z0-9_-]` (ctx.id, server-built `<companyCode>-<srNo>-<version>`).
- `at`: ISO string, server time.
- Ledger rows are written for renewal events that are answered as `ignored` too (:309 runs for every outcome).

### 1c. `otpProofs[proofId]` (:276)
- Key: `text(ev.otp_proof_id)`, required, length 1-100 (:236-237). Not sliced further.
- Value: agreementId string.
- Meaning: an OTP proof may be used once (`otp_proof_used` 409, :252). Only written in `keep`, i.e. only after a successful SAP signature.

### 1d. `notices[]` (portal-agreement-notice.mjs:46-52)
- `eventId`: UUID v4 (`randomUUID`, :34). The `event_id` the portal receives.
- `agreementId`: string (from offer, format `<companyCode>-<srNo>-<version>`, not validated in the queue function).
- `customerId`: string of digits (`String(customerId)`); from `offer.portalCustomerId` (sanction-agreement.mjs:197) or the service call (frontend-services.controller.mjs:111-113, validated `^\d{1,10}$` at :107).
- `body`: JSON string, the exact bytes sent (keys: contract_version "1.0", event_id, event_type "las.agreement.sent.v1", occurred_at ISO without ms, source_system "LAS-Central", customer_id number, agreement_id, version number, reissue bool). About 300-350 bytes. Serialised once, never re-built, so the HMAC and digest stay the same (:16).
- `state`: enum `pending | sending | delivered | dead` (see section 3).
- `attempts`: int, 0..20 (`MAX_ATTEMPTS`, :24).
- `nextAt`: ISO string; due when `<= now` (:89).
- `createdAt`: ISO string.
- `lastAt`: ISO string, set after each attempt (:114); optional.
- `lastError`: string, "" when ok, else `HTTP <status|-> <code|message>`; the message part is `answer.error` sliced to 200 (:76, :113).
- `lockedUntil`: ISO string, lease, 60 s (LEASE_MS :25, :93); deleted after each attempt (:111). Optional.

### 1e. `renewals[agreementId]` (:302-308)
- `state`: enum `requested | none` (the stored value is "none" only after a withdrawal; an absent key means none; `itemOf` :138 and agreement-notice.controller.mjs:24 treat absence and "none" alike).
- `requestedAt`: string, `text(body.requested_at)`, validated only as ISO (:298). Required when requested.
- `note`: string, `text(body.note).slice(0,500)`. Optional. Only on the requested state (after withdraw the object is replaced without note, :308).
- `eventId`: UUID (the event that requested it, :306). Dropped on withdrawal (:308).
- `withdrawnAt`: string ISO, `text(body.withdrawn_at)` (:308). Only after withdrawal.

## 2. Keys, uniqueness, lookups

| Lookup used | Where | Needs |
|---|---|---|
| agreements by id (get) | `itemOf` via `store.agreements[id]` :120 (for every agreement of a customer) | PK agreementId |
| events by event_id (get) | `replayOf` :200 (two call sites :220, :295) | PK eventId, digest compared |
| otpProofs by proof id (get) | :252 | PK otpProofId (unique) |
| notices: latest by agreementId (reverse scan) | `noticeStatus` :135 | index (agreementId, insert order) |
| notices: live (not dead) by agreementId | `queueSentNotice` dedupe :47 | index agreementId + state |
| notices: dead by agreementId | `resendNotice` :141 | index agreementId + state |
| notices: due (state pending|sending, nextAt <= now, lock expired) | `flushNotices` :87-96 | index (state, nextAt) |
| notices: delivered older than 30 days | prune :160-164 | index (state, lastAt/createdAt) |
| renewals by agreementId | :121, agreement-notice.controller.mjs:23 | PK agreementId |

Uniqueness that must be enforced by SAP (today enforced by the single-process JSON write + lock):
- event_id unique (ledger).
- otp_proof_id unique (used once).
- at most one agreement row per agreementId.
- at most one live notice per agreementId (dedupe in code only: :47; no DB constraint).
- at most one open renewal per agreementId (code-only: :302-305).
- signed copy per agreement: enforced in code via `ctx.signedDoc` (portal-agreements.mjs:243-247, from T015) and `recordSignature` (sanction-agreement.mjs:254-259).

Customer scope: `listAgreements` finds the customer's applications through SAP (`readCustomerLoans`, customer-journey.mjs; `customerApplications` :78-82), not through this store. The store has no customer index. Adding one is optional (`notices.customerId` exists but is not queried).

## 3. Status / enum values and transitions

Notice state (portal-agreement-notice.mjs):
- `pending` (queued, :49) -> `sending` (lease taken, :92-93) -> `delivered` (2xx, :115) | `pending` with `nextAt = now + min(900, 2^max(1,attempts)) s` (retryable, :116-118) | `dead` (non-retryable, or attempts >= 20, :119).
- `sending` with an expired lease (lockedUntil <= now) is taken again by the next flush (:89). A process that died mid-send is therefore re-sent. This means "at least once" delivery; the portal must dedupe on event_id (the portal does, per the comments in :16 and the digest design; not verified here).
- `dead` is terminal for that row. `resendNotice` (:140-145) creates a NEW row (new eventId, same agreementId/body version/reissue). The dead row is kept.
- `delivered` rows are pruned after 30 days by `lastAt || createdAt` (KEEP_DAYS :27, :160-164).

Retry classification (`retryable` :62-66): status 0 (no answer) retry; 409 retry only if code == `customer_not_ready`; 401, 408, 429, >=500 retry; everything else (404, 422, other 4xx) dead.

Agreement status (derived, NOT stored; `statusOf` :99-105): `signed` if a signed copy exists in T015; `superseded` if the offer is withdrawn, not the current version, or T001 SancStage != 10, or past its last day (`agreementExpiry`); else `sent`. Only `sent` allows a signature (:248-249). Renewal on `sent` or `signed` is accepted; only `superseded` is ignored (:304).

Renewal state (stored): `none` (absent) -> `requested` (renewal_requested, not superseded, not already open; :303-306) -> `none` (renewal_withdrawn while open; :307-308). Ignored answers: superseded, already_requested, not_requested. No other transitions.

Event types accepted: the three above; any other -> 422 `invalid_event` (:321).

## 4. Arrays and nested structures (child tables)

- `notices` is an array; it becomes NEW-A-4 with no children. Its `body` string is a serialised JSON object: the body is not split into columns on purpose (byte-identical resend). Option: keep it as one CHAR/STRING column.
- `agreements[id].evidence` is an object with at most 14 fixed string keys (EVIDENCE_KEYS). Fixed columns are simpler than a child table: NEW-A-1 columns (section 7).
- No child tables otherwise.

## 5. Lifecycle

Create:
- Agreement evidence: on a successful portal signature only (`keep`, :271-287), after SAP has stored the signed PDF and set T001.
- Event ledger: on each accepted signed event (after SAP, :261 or duplicate branch :245) and each renewal event (:309), including ignored renewals.
- OTP proof: same write as the evidence (:276).
- Notice: when the checker's Approve offers an agreement (command.controller.mjs:286-291 via portal-agreement-sync.mjs; or the browser relay `POST /api/svc/agreement-sent`, frontend-services.controller.mjs:108-116). Not queued when `offer.portalCustomerId` is empty (command.controller.mjs:293-294, logged only).
- Renewal: renewal_requested event (:306); overwritten by withdrawal (:308).

Update:
- Notice: lease (:92-93), attempt result (:108-120). Each attempt is a separate write (two writes per notice send: lease, result).
- Agreement evidence: overwritten on repeated keep (same key).
- Renewal: overwritten on withdrawal.

Delete:
- Only `delivered` notices older than 30 days (prune, :160-164; runs in `startAgreementNotices` tick, portal-agreement-notice.mjs:148-179, started from server/index.mjs:49).
- Nothing else is ever deleted: agreements evidence, events ledger, otpProofs, renewals, dead notices all grow forever.

Retention/TTL: 30 days for delivered notices only. Events ledger (replay control) has no TTL: needed for the duplicate answer forever (a replay after pruning would be accepted as new; but the signed event is also guarded by agreement state, so the risk is for renewal events). Decide the window before migrating (edge case E7).

Replay / idempotency:
- Signed event: digest check first (:218-221); if the same event_id arrived with the same digest -> 200 duplicate (no SAP write). Different digest -> 409 `event_conflict` (:203). A same-content event that arrives while the first is still running: the second runs inside the same serial chain and takes the `ctx.signedDoc` branch (:243-247) -> 200 duplicate (same sha) or 409 `agreement_already_signed` (different sha).
- Renewal event: same digest check (:295), then inside the write (:301-310).
- Outbound notice: the event_id is generated per row; a re-queue of a live notice returns the existing row (:47-48), so no second event_id for the same agreement while not dead.

Concurrency:
- Signed events: `serial()` (:59-64) = in-process promise chain. Renewal events also use it (:294). Not shared across processes.
- Store writes: `lock()` (:37-56) = `<file>.lock` created with O_EXCL. Retries 50 x 100 ms (~5 s) then 503 "busy" (:52). A lock older than 60 s (by mtime) is deleted and taken (:51), so a slow writer > 60 s can be overrun. Write = tmp file in the same dir, fsync, rename with up to 5 retries on EPERM/EBUSY/EACCES (:83-94). Read is not locked (readStore :28).
- Read-modify-write across SAP: the signed path reads state from SAP (`ownAgreement` :240), writes SAP (`recordSignature` :255), then writes the store (:261). There is no lock across SAP and the store. The staff path `agreementSignedUpload` (customer.mjs / command, applications.mjs:606) calls `recordSignature` with NO serial() and no store lock; it can race the portal signature. `recordSignature` itself checks the signed copy (sanction-agreement.mjs:254) but reads T015 before writing, so a race can produce two uploads (the second is refused or a duplicate row). Not verified against SAP.
- Notice flush: single-flight per process (`flushing` :79-81, :129); cross-process safety only from the 60 s lease (:25, :89).
- Offer vs withdraw vs sign: no lock; an offer or withdrawal can interleave with a signature (both go through SAP T001 patches). Not verified.
- A crash between the SAP signature (:255) and `keep` (:261) leaves SAP signed and no ledger row. The portal's retry then takes the `ctx.signedDoc` branch and writes the ledger (:245), so it heals. The OTP proof is recorded only in that retry. Good.
- A crash between `keep` and the pledge call (:263) is tolerated by design (logged, :264).

## 6. Volume / size hints, blobs

- No PDFs in this store. Documents are in SAP DMS (lasDms) and linked from T015 (sanction-documents.mjs:100-136). Limits: signed PDF <= 5 MB on the portal path (portal-agreements.mjs:50, :230); `recordSignature` (manual upload) accepts <= 10 MB (`SIGNED_PDF_MAX` src/utils/sanctionAgreement.js:116). Mismatch: a manual copy over 5 MB is accepted in LAS but the portal path refuses it.
- Event body: <= 8 MB JSON (`EVENT_BODY_LIMIT` portal-agreements-v1.controller.mjs:21), stored only as a 64-char digest.
- Per agreement (typical): 1 agreements row (evidence up to 14 x 300 chars, plus about 300 bytes), 1 otpProof, 1 signed event, 1 notice (+1 per resend), renewal events 0..n. Count is per signed agreement; growth = agreements offered per month. No volume figures in the repo (unverified).
- Notice body ~300-350 bytes; lastError <= 200 + prefix.
- Whole-file JSON: every write rewrites the entire file (:78). Size grows with the events ledger and dead/delivered notices. Not a concern for SAP rows; it is the reason for the migration.

## 7. Proposed SAP targets

Existing (no structural change needed for this scope):
- `ZFS_LAS_WEB_T015` (LasSanctionDocument, via ZAPI_FS_LAS_WEB_T015_O4; config/sap-services.json lasSanctionDoc :56-68): offer (D04) and signed (D05) copies, key CompanyCode+SrNo+DocNumber, Comments (255) carries type, version, SHA-256, signature area, "withdrawn". Already the source of `issued_sha256`/`signed_sha256` checks (portal-agreements.mjs:233-234, :250). No change.
- `ZFS_LAS_WEB_T001` (LasSanction, lasSanction; docs/abap/ZFS_LAS_WEB_T001-T015-sanction-agreement.md): SancStage (`sanc_stage`), CheckerApprovedBy/On, AgreementSignedOn (`agreement_signed_on`), PledgedOn. The signed date is already here. No change.

New tables (key names as SAP field names; types are proposals; agree lengths with SAP DDIC):

NEW-A-1 — Agreement signing evidence (replaces `agreements`, one row per agreement)
- Key: AgreementId CHAR40 (`<companyCode>-<srNo>-<version>`, URL-safe; :53-54 in src/utils/sanctionAgreement.js).
- CompanyCode BUKRS, SrNo NUMC8, Version NUMC3 (redundant with key, useful for index; optional).
- CustomerId NUMC10 (portal customer id).
- SignedAt CHAR40 or TIMESTAMPL (from body.signed_at; today stored as raw string; propose TIMESTAMPL after parse).
- SignedBy CHAR200; ClientIp CHAR64; SignedSha256 CHAR64; ReceivedAt TIMESTAMPL.
- Evidence columns (each CHAR300, from EVIDENCE_KEYS): IssuedSha256 CHAR64, SignerName, SignerDesignation, SignerMobileMasked, OtpChannel, OtpVerifiedAt, OtpProofId CHAR100, SignatureMethod, DetailsConfirmedAt, SignedAtEvidence (evidence.signed_at), EvIp, UserAgent, SignatureBlockApplied.
- Secondary index: CustomerId (optional; not used today).
- Writes: one upsert per signed event, same transaction as NEW-A-3 and NEW-A-2 rows (see below).

NEW-A-2 — Portal event ledger (replaces `events`)
- Key: EventId CHAR36 (UUID lower-case).
- Digest CHAR64; EventType CHAR60; AgreementId CHAR40; At TIMESTAMPL.
- Index: AgreementId (optional, for audit).
- Retention decision needed (E7).

NEW-A-3 — OTP proof register (replaces `otpProofs`)
- Key: OtpProofId CHAR100 (unique, "used once").
- AgreementId CHAR40; UsedAt TIMESTAMPL.
- Could be folded into NEW-A-1 as a unique secondary index on OtpProofId. Kept separate to make the uniqueness explicit in the DDIC (table key). Insert must fail on duplicate key -> map to 409 otp_proof_used.

NEW-A-4 — Agreement-sent notice outbox (replaces `notices`)
- Key: EventId CHAR36.
- AgreementId CHAR40; CustomerId NUMC10 (string in code, digits only); BodyJson STRING (or CHAR 1000); the exact bytes sent (JSON, ~350 bytes; do not re-serialise).
- State CHAR10 (domain: pending, sending, delivered, dead).
- Attempts INT4 (0..20); NextAt TIMESTAMPL; LockedUntil TIMESTAMPL (optional); CreatedAt TIMESTAMPL; LastAt TIMESTAMPL; LastError CHAR200.
- Indexes: (AgreementId, State) for the live/dead lookups; (State, NextAt) for the due scan and the 30-day prune (use LastAt).
- Lease: the flush needs a conditional update (set State=sending, LockedUntil only if State in pending/sending and LockedUntil <= now) — with SAP OData this is an ETag (If-Match) PATCH; the in-process flush and the lease rely on that.

NEW-A-5 — Renewal requests (replaces `renewals`)
- Key: AgreementId CHAR40.
- State CHAR10 (none, requested); RequestedAt TIMESTAMPL; Note CHAR500; EventId CHAR36; WithdrawnAt TIMESTAMPL.
- Open-request uniqueness is "at most one requested state per agreement": the row itself is that uniqueness.

Caching: no caching in this scope (every read goes to the file). Under SAP, reads go to the table directly; do not add a cache (AGENTS.md).

## 8. Edge cases, risks, unverified

E1. Storage violation: the whole store is a JSON file under `data/`. Must move (AGENTS.md). Until moved, `data/portal-agreements.json` is also the replay ledger, so losing it re-opens replay acceptance for renewal events and forgets OTP proofs (signed events are still guarded by the agreement state in SAP).
E2. Silent truncation: `keep` cuts every evidence value to 300 and `signedBy` to 200, `ip` to 64, `note` to 500, `lastError` message to 200 (:273, :280-281, :306, :76). Those cuts are not errors. The SAP column widths must match or be stated as a rule (the digest covers the untruncated body, so the cut evidence cannot be re-derived).
E3. `signedAt` and `requestedAt` / `withdrawnAt` are stored as raw strings after only a Date.parse check (:235, :298). Unbounded length is possible (a long string with a valid prefix). Normalise to a timestamp.
E4. `proofId` is only length-checked (1-100) and used as a raw key (:236-237, :276). Two distinct proofs with a shared prefix are distinct keys; that is intended, but case/whitespace is not normalised (`text` trims only).
E5. `ip` (`client_ip`) and `user_agent`: no format check. Ensure the SAP column is wide enough (64 for ip is fine for IPv6 with zone).
E6. `customerId` on notices is a string (`String(customerId)`, :49, :41 used as Number in the body). Keep one type in SAP (NUMC10).
E7. Retention of the events ledger: no TTL. A replay after pruning would be accepted as new for renewal events (renewal state is also idempotent: the second requested is ignored as already_requested, the withdrawn is ignored as not_requested, so the state effect is mostly harmless). Decide the window with the portal contract.
E8. Delivered notices pruned after 30 days (:160-164). Dead notices never pruned. Decide whether the dead rows should be purged.
E9. `flushNotices` lease: a send that takes > 60 s (LEASE_MS) can be sent twice (the lease expires while the HTTP call is still running; TIMEOUT_MS 10 s :26 makes that unlikely but not impossible, since the result update happens after the post). The portal must dedupe by event_id.
E10. `queueSentNotice` dedupe (:47) treats a DELIVERED notice as live. A re-offer of the same version (same agreementId) returns the delivered row and sends nothing. Reissues have version+1, so they get a new agreementId; check that the reissue flow never reuses a version.
E11. The notice body is re-built only at queue time (:35-45). `resendNotice` re-parses the dead body (:143-144) and creates a fresh body with a new event_id and new occurred_at (:37-39). So a resend is a NEW event, not the same bytes. Confirm the portal accepts that for a dead notice (it was not accepted before).
E12. `updateStore` writes with `writeSync(fd, string)` (:78) and does not loop on partial writes. Node usually writes the whole buffer for regular files; unverified on Windows for very large files (the store can be several MB with events).
E13. Stale lock break (:51) after 60 s by mtime: a writer slower than 60 s can be overrun by a second writer (lost update). Under SAP this disappears.
E14. Two `startAgreementNotices` timers in one process? Not possible through index.mjs (one call, :49). Multiple server processes would each run the timer; cross-process safety depends on the lease and the file lock only. Unverified how many processes run in production.
E15. Staff manual signature (`agreementSignedUpload`) does not write the store at all (no `keep`), so there is no evidence row, no OTP proof and no ledger row for a paper-signed copy. Probably intended (the evidence is the portal's); confirm.
E16. The renewal event on a `signed` agreement is accepted (:304 only refuses `superseded`). Confirm with the contract that a renewal request is meant for a signed agreement.
E17. Renewal row keyed by agreementId only: a renewal requested for version 1 stays on id `...-1` after version 2 is issued (listAgreements shows it on the old item only). Confirm intent.
E18. `readAgreementEvidence` / `recordAgreementEvidence` are exported but unused (`workspace/portal-agreement-store.mjs:59-65`). Remove in the migration.
E19. Tests use `PORTAL_AGREEMENT_STORE` (tests/portal-agreement-v2.test.mjs:16) and call `readStore`/`updateStore` directly (:19, :25, :123, :175), so the test seam is the file. The migration must provide an equivalent seam (e.g. a SAP service stub).
E20. Manual signature size limit mismatch: 10 MB in `recordSignature` (src/utils/sanctionAgreement.js:116) vs 5 MB on the portal path (portal-agreements.mjs:50). Not a store issue but affects the DMS upload size.
E21. Unverified: the portal's dedupe on event_id and its retry rules (only the LAS side is in the repo); the SAP side (table names, DDIC lengths, OData entity sets) for NEW-A-* does not exist yet; no SAP $metadata read was done (read-only scope, no SAP call made).
E22. Unverified: `docs/LAS-AGREEMENT-INTEGRATION.md` of the portal is referenced but not in this repo; contract details are taken from the code comments only.
E23. `src/local-api/browser/agreement-sync.js` (relay mode, browser) only forwards to `POST /api/svc/agreement-sent` (frontend-services.controller.mjs:108-116); it holds no store. It is in the frontend build only (vite.config.mjs:35-36).
E24. The `.env.example:71` text and the store header (:6) name the JSON file; update docs when moving.
E25. No file upload of its own in this scope; `EVENT_BODY_LIMIT` 8 MB (controller :21) is the only size bound on the inbound body; readJsonBody (`http/request.mjs`) not inspected.

## 9. Caller map (grep over the repo, excluding node_modules)

Store functions:
- `readStore`: portal-agreement-store.mjs (definition); portal-agreements.mjs:149, :219, :241, :295; portal-agreement-notice.mjs:155, :155 (tick), :141 (resend), :134 default; agreement-notice.controller.mjs:22; tests/portal-agreement-v2.test.mjs:19, :79.
- `updateStore`: portal-agreements.mjs:274, :301; portal-agreement-notice.mjs:46, :87, :108, :162; tests :25, :123, :175.
- `readAgreementEvidence`, `recordAgreementEvidence`: no callers (E18).
- `agreementStoreFile`: portal-agreement-store.mjs only.

Entry points into this scope:
- Checker Approve -> offer: command.controller.mjs:11 (import), :288-290 (notifyAgreementSent) -> portal-agreement-sync.mjs:9 -> queueSentNotice (portal-agreement-notice.mjs:33). Offer data: sap/sanction-agreement.mjs:186-199.
- Browser relay: src/local-api/browser/agreement-sync.js:7 -> `POST /api/svc/agreement-sent` (routes/index.mjs:176) -> frontend-services.controller.mjs:108-116 -> queueSentNotice.
- Portal reads and events: routes/index.mjs:80, :222-226 (`GET .../customers/`, `POST .../agreement-events`, X-Integration-Key via middleware/portal-key.mjs:22-29) -> portal-agreements-v1.controller.mjs -> portal-agreements.mjs (`listAgreements`, `issuedDocument`, `signedDocument`, `ingestEvent`).
- LAS screens: routes/index.mjs:228-229 -> agreement-notice.controller.mjs; client src/api/endpoints.js:128-129; screen src/modals/details/agreement.jsx:145 (and the resend button there).
- Timer: server/index.mjs:20, :49 -> startAgreementNotices (portal-agreement-notice.mjs:148).
- Sanction pipeline expiry (SAP side, not the store): integrations/sanction-pipeline.mjs:107-117 calls expireAgreement; the notice is not sent on expiry.
- Signature in SAP: portal-agreements.mjs:255 -> sap/sanction-agreement.mjs recordSignature (238-272) -> sap/sanction-documents.mjs upload (100-136) and T001 patch.
- Staff upload: services/commands/applications.mjs:606 / sap/customer.mjs:845 -> recordSignature (no store write).

## 10. Proposed mapping summary (for the migration)

| Store part | SAP target | Notes |
|---|---|---|
| agreements + evidence + signedSha256 | NEW-A-1 | one row per agreementId; evidence as fixed columns |
| events (replay ledger) | NEW-A-2 | key EventId; digest 64 hex |
| otpProofs | NEW-A-3 | key OtpProofId, unique (insert fails on duplicate) |
| notices | NEW-A-4 | key EventId; lease and retry columns; body kept as bytes |
| renewals | NEW-A-5 | key AgreementId |
| signed PDF and offer PDF | existing DMS + ZFS_LAS_WEB_T015 | no change |
| signed date, stage | existing ZFS_LAS_WEB_T001 (SancStage, AgreementSignedOn) | no change |
| file, lock, tmp rename | none | the SAP write replaces the file lock; keep the in-process `serial`/`flushing` guards |

Open questions for the migration: retention of NEW-A-2 (E7) and of dead rows in NEW-A-4 (E8); whether the portal dedupes on event_id (E9, E21); whether SAP OData supports the conditional lease update needed for NEW-A-4 (ETag/If-Match per row, as sanction-documents.mjs:139-153 does for T015).
