# Revision 1 — corrections after cross-checking with the LAS repo (2026-11-25)

Supersedes the parts of `SAP-CHANGES.md`, `LAS-CHANGES.md` and `PORTAL-CHANGES.md` named below. Sources: a read of this
repo, and the LAS repo's architecture pass (answers from its session; "unverified" = not seen in code or live SAP).
Rule from AGENTS.md: **all data, caches and files live on SAP / SAP DMS. No local files, SQLite, MySQL, blob storage.**

---

## 1. Corrections to the original plan

| # | Original plan said | Finding | Change |
|---|---|---|---|
| 1 | `invoices`, `invoice_*` are legacy; confirm unused | **Live.** `invoices.bp`, `invoice_versions.bp` registered; `frontend/src/api/invoices.js` calls them; ~44 queries; `invoice_versions` keeps `blob_name`/`blob_url` (Azure Blob). | Invoices need a SAP home (header, line, tax, version, return tables + DMS for the files) **or** a business decision to retire the feature. Add to Decisions (§5). |
| 2 | Notifications: LAS "serves them from its communication log" | **LAS keeps no log.** It POSTs to the portal's `/las/notifications` and holds only undelivered items in `data/portal-outbox.json`. The portal owns the log. Attachments are built on the fly (base64). | A SAP notification table (+ read state) is mandatory. LAS writes to it instead of pushing; the portal reads it. `NotifReadJson` is fine for read state only if the table is not built. |
| 3 | Portal calls `PATCH /customers/{id}` through LAS with `X-Portal-Key` | LAS's portal key is **not allowed to write T009**; it is limited to customer T001/T003 writes (`runPortalLoanWrite`, `runPortalAgreementWrite`). | New writer path for T009 (e.g. `runPortalCustomerWrite`) with a field allow-list, separate from the maker/checker writer. Portal still never holds SAP credentials. |
| 4 | Status domain 00–11 in T009 | T009 `status` currently holds names (Pending/Approved/Rejected/Reversed) via `config/sap-customer-fields.json`, and writes are refused until `"confirmed": true` (unverified). T001/T004 use ZDE_LAS_STATUS 01–04 (04 = Correction Required in UI). "Returned to Customer"/"Resubmitted" are **not** SAP statuses today. | Keep 00–11 **only for T009**; loan applications keep ZDE_LAS_STATUS. LAS maps with one module. First task: confirm `requestCodes.status` and flip `confirmed`. Portal `01` trap (SAP-CHANGES §1) stands. |
| 5 | Phone OTP → signed token | Also true for LAS: its email/phone OTP codes are in process memory (10 min). | Same signed-token approach on both sides. Attempt-limit counters have no stateless home: decide (§5). |
| 6 | Portal state is only `vendor*`, documents, notifications | Also in-memory: captcha single-use nonces (`login_captcha._used`), caches in `central_agreements`, `customer_readiness`, `pan_registry`, `las_client._missing_routes`. | Captcha: stateless is impossible for single-use, so accept a time-bounded replay window (5 min, already signed) or store nonces in SAP. Caches: allowed only as short per-process TTL caches **if** AGENTS.md "caching" is read as "authoritative data"; get that reading confirmed. Otherwise remove. |
| 7 | `audit_log` → structured logs to Application Insights | `support_requests.py` and others write `audit_log`. App Insights is not SAP. | Use the generic SAP event-history table (§2.1). Logs may stay as operational telemetry only. |
| 8 | Relay mode / one always-on VPN machine | Unchanged, but it is a single point of failure for every customer click. | Keep as a risk; prefer `SAP_TRANSPORT=server`. |

---

## 2. SAP objects needed (beyond T009 fields in `SAP-CHANGES.md` §2)

The LAS repo confirms T001–T023 have **no** generic audit, history, notification or OTP tables. Table numbers T020/T021/T022
are already assigned (sale lines, closure) — **do not reuse them**; agree fresh numbers with the SAP team before ABAP work.

### 2.1 Generic tables (one each, shared by portal and LAS)
1. **Event history** — `ObjectType, ObjectKey, Round, Action, Actor, ActorRole, At, Remark, BeforeJson, AfterJson`.
   Covers: portal `audit_log`, return/rejection history, change-request history, agreement events, LAS monitor audit.
2. **Notification** — `NotifId, CustomerId, ApplicationRef, Kind, Title, Body, CreatedAt, ReadAt` and an **attachment link**
   (DMS doc number, not base64). Replaces `customer_notification*` and LAS `portal-outbox.json`.
3. **OTP / attempt counter** — `Subject (email/phone), CodeHash, ExpiresAt, Attempts, LockedUntil`. Only if per-phone limits
   are required; otherwise omit and accept IP/token limits.

### 2.2 LAS stores that must move (all currently `data/*.json` in the LAS repo)
| LAS file | Status | SAP target |
|---|---|---|
| `portal-agreements.json` | Authoritative (signing evidence, replay ledger, OTP proofs, renewals) | New table linked to T015 |
| `portal-closure-requests.json` | Authoritative until action | New table, or a `Requested` status on T021 |
| `portal-drawdowns.json` | Authoritative (stage, round, history, terms) | Extra fields + history rows (§2.1) on T004 |
| `portal-loan-origin.json` | Authoritative (purpose, collateral, remarks, amount, tenure) | New columns / child table on T001 |
| `customer-details-requests.json` | Authoritative (Demat/Bank update requests) | New request table; approval still writes T009 |
| `refund-requests.json` | Authoritative | Refund request table or status on T007 |
| `portal-outbox.json` | Transitional retry queue | Drop if portal pulls from the notification table |
| `sent-to-checker.json` | Internal flag | `SentBy/SentAt` on T001 |
| `limit-/collateral-monitoring.json` | Authoritative, internal | New tables (fresh numbers) |
| `closure-simulation.json` | Transitional | Delete when real closure service is live |
| `table-layouts.json` + `localStorage` | UI prefs | Small table keyed user+tableId, or stop persisting |
| `data/portal-documents/` | Staging for unapproved applications | Upload to DMS at push time (C67) with a draft T017 row |

These belong to the LAS repo; this repo only depends on them for §3 items marked **(blocks portal)**.

---

## 3. Revised work order

| Step | Owner | Blocks portal? |
|---|---|---|
| A. Confirm `requestCodes.status` + `confirmed`, add 00–11, add T009 fields | SAP + LAS | yes |
| B. Event-history + notification tables (fresh numbers) | SAP | yes |
| C. New T009 portal writer (allow-list) + `/api/customer-portal/customers*` | LAS | yes |
| D. Documents: draft upload straight to DMS (`portal-applications/{id}/documents` already exists for loans; extend to customers) | LAS | yes |
| E. LAS writes notifications to SAP table; stop pushing to the portal | LAS | yes (notifications) |
| F. Invoice decision + tables | Business, SAP | yes (invoices) |
| G. Portal: repositories (`las_*` / `memory_*`), statuses, migrate flows in the order of `PORTAL-CHANGES.md` §5 | Portal | — |
| H. LAS-side store migrations (§2.2) | LAS | no |

The portal can start step G with the `memory_*` repositories as soon as A is agreed; it must not wait for H.

---

## 4. Portal-side additions to `PORTAL-CHANGES.md`

- Add rows for `invoices*` (see §5 decision), `support_requests` (→ event-history table), and the in-memory stores in §1 row 6.
- `config.py`: also drop `DB_ENGINE`; remove `mysql-connector-python` from `requirements.txt` at the end.
- Health check `?db=1` becomes `?las=1`.
- The LAS client already has `X-Portal-Key` and a missing-route cache; the missing-route cache stays only if allowed (§1 row 6).

---

## 5. Decisions needed from you

1. **Invoices:** keep (needs SAP tables + DMS) or retire?
2. **Caching reading:** are short per-process TTL caches (5–20 s) acceptable under AGENTS.md, or must all go?
3. **Captcha and OTP attempt limits:** SAP table, or accept weaker stateless limits?
4. **History as JSON in T009 vs child event table:** with the generic event table in §2.1, the `*HistoryJson` fields in
   `SAP-CHANGES.md` §2 can shrink to "current open item" only. Recommended: do that.
5. **T020–T022 numbering** collision: SAP team to assign.
6. Whether LAS keeps its own copy of notification attachments or only DMS links.
