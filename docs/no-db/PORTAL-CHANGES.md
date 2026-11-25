# Portal changes — Flask backend with no database

The portal keeps no data. It holds a signed session cookie/token, calls LAS (`X-Portal-Key`), and LAS reads/writes SAP.
The React frontend barely changes. Not done yet — this is the work plan.

---

## 1. Replace the database layer

Today: `portal/core/db.py` (MySQL) and `portal/core/sqlite_db.py`; `get_connection()` is used in ~49 places for `vendor` alone.

1. Add `portal/repositories/` with one small interface per area:
   - `customers.py` — `get(id)`, `find_by_email(email)`, `create(...)`, `patch(id, fields, etag)`, `submit(id)`, `resubmit(id)`
   - `documents.py` — `list`, `upload`, `delete`, `content`, `request_change`
   - `notifications.py` — `list`, `mark_read`
   - `requests.py` — change requests (customer side)
2. Each has two implementations: `las_*` (HTTP to LAS, the real one) and `memory_*` (dict-backed, for tests and local work).
3. Pick with `CUSTOMER_STORE=las|mysql` (the same name LAS uses for `sap`). Keep `mysql` during migration, remove it at the end.
4. Convert endpoints one flow at a time (§5). Delete `db.py`, `sqlite_db.py`, `scripts/import_sqlite.py` and `migrations/` at the end.
5. `vendor_id` (int) becomes SAP `RequestID` (10 digits). Everything that assumes an integer id (`int(...)`, `<int:vendor_id>`) must
   accept it. Keep it a string in JSON.

## 2. Status mapping

Add `portal/core/statuses.py` (single source) with the 00–11 map from `SAP-CHANGES.md` §1.
- `stage_for(code)` replaces `auth.stage_for(vendor.status)`. Keep `auth.STAGE_*`.
- Accept the *old* strings too during migration (`registered`, `Pending`, `agreement_sent`, `change_req_maker/checker` …).
- Decide how an old `01` row with an open change request is read (see SAP-CHANGES §1, trap 1).

## 3. Table by table

| MySQL table | Becomes |
|---|---|
| `vendor` | LAS customer record (`LasWebTP`) |
| `vendor_submission` | `SubmissionJson` on the record |
| `vendor_rejection`, `vendor_rejection_item` | `ReturnItemsJson`, `ReturnHistoryJson`. `rejections.open_field_keys` / `restrict_to_open_return` read the open items from the record. |
| `rejection_reason` | `portal/data/rejection_reasons.json` (static config) |
| `vendor_update_request` | `ChangeRequestJson`, `ChangeHistoryJson` |
| `onboarding_document`, `document_transfer`, `document_change_request` | Documents in DMS via LAS (upload at draft time) |
| `phone_verification` | Stateless signed token (§4) |
| `customer_notification`, `_attachment`, `_read` | Read from LAS; read flag in `NotifReadJson` |
| `customer_refund` | Read from LAS |
| `loan_application` | LAS (already holds the application; the portal table was an intake queue) |
| `audit_log` | Structured JSON log lines (shipped to Application Insights), plus SAP change docs |
| `email_groups`, `email_group_members`, `notification_events*` | Env var / shared email service |
| `vendor_agreement`, `agreement_event` | LAS Central (already the source) |
| `invoices`, `invoice_*` | Legacy: **confirm they are unused**, then delete |

## 4. Things that were stored and must now be stateless

- **Session:** already a signed token (`AUTH_SECRET_KEY`, 12 h). Keep; set the key in production.
- **Phone OTP:** `phone_verification` holds the code hash, attempts, expiry. Replace with a signed token containing
  `{phone, code_hash, exp}` that the client returns with the code. Per-phone **attempt limits** cannot be enforced without
  state: move the limit to the shared OTP service, or accept a rate-limit by IP/token only. Say which.
- **Verified flags:** write `EmailVerifiedAt` / `PhoneVerifiedAt` to the record when verified.
- **Draft autosave:** `PATCH` with the changed fields and `If-Match`; on 409 refetch and re-apply.
- **Uploads while drafting:** stream straight to LAS → DMS; keep nothing on disk.

## 5. Migration order

1. Status module + `customers` repository + `memory` implementation; port tests to the memory store.
2. Sign-up / sign-in / draft save / submit (`api/onboarding`, `core/auth.py`).
3. Documents (`api/customer/documents.py`, `services/document_*`).
4. Return / resubmit and the edit-restriction (`services/rejections.py`, `api/onboarding.py`).
5. Change requests (`api/customer/change_requests.py`, `profile.py`).
6. Notifications and refunds (`notifications_feed.py`, `notification_center.py`, `customer_refunds.py`).
7. Remove `/las/*` routes from the portal once LAS reads SAP directly.
8. Run the old data into SAP once (one-off script, run by you), then switch `CUSTOMER_STORE=las`, then delete MySQL.

## 6. Config and ops

- `portal/config.py`: remove `DB_*` from `REQUIRED_IN_PRODUCTION`; add `CUSTOMER_STORE`.
- Fewer instances' worth of state: nothing in memory except short caches (5–10 s). Document that a restart loses only caches.
- **Latency:** every page now costs LAS→SAP round trips (hundreds of ms). Cache the customer record per request, and use
  `?fields=` or one fetch per page, not one per component.
- **Outage:** if LAS or SAP is down, the portal is down. Show one clear "service unavailable, try again" state and keep the
  user's unsent edits in the browser.
- Add a health check that reports `las: up/down`.

## 7. Tests

- All backend tests that build SQLite tables (`tests/**`) switch to the `memory` repositories. Expect to rewrite most of them.
- Add contract tests for the LAS client (stale etag → 409, 401 not retried, timeouts).
- Frontend: no change beyond id types; run the full suite after.

## 8. Risks to accept before starting

- SAP is the only store: slower, no ad-hoc SQL, history only as JSON.
- Login lock-out on `FS_DEV` takes **everything** down.
- Notifications and audit have no SAP home unless LAS or SAP adds one (see LAS-CHANGES §4, SAP-CHANGES §5).
