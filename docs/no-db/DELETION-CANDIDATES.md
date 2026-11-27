# Marked for deletion (nothing deleted yet; waits for the user's approval after testing against SAP)

Customer Central backend, as of 2026-11-27. No code imports any of these any more (checked by grep).

## Code
- `backend/portal/core/db.py` (MySQL connection) and `backend/portal/core/sqlite_db.py` (SQLite stand-in).
- `backend/portal/integrations/las_client.py` (portal -> LAS HTTP proxy; the SAP client replaces it).
- `backend/scripts/import_sqlite.py` (builds the local SQLite file).
- `backend/migrations/*.sql` (MySQL DDL for the old stores; the data moves to SAP tables, see docs/no-db/SAP-SCHEMA-PLAN.md).
- Left in the tree on purpose: `portal/integrations/las_mail.py` (e-mail templates, not storage), `shared_services.py`, `verification.py`,
  `support_email.py` (external e-mail / identity services, not data stores).

## Dependencies and settings
- `mysql-connector-python` is already removed from `backend/requirements.txt`.
- Env keys no longer read: `DB_ENGINE`, `DB_HOST`, `DB_PORT`, `DB_NAME`, `DB_USER`, `DB_PASSWORD`, `DB_CONNECT_*`, `DB_SSL_*`, `SQLITE_PATH`,
  `AZURE_STORAGE_*`, `AZURE_DOCS_BLOB_CONTAINER`, `LAS_API_URL`, `LAS_API_URL_FALLBACK`, `PORTAL_JOURNEY_KEY`, `LAS_INTEGRATION_KEY`,
  `LAS_CALLBACK_SECRET`, `LAS_CENTRAL_*`, `PORTAL_PUSH_DOCUMENTS_TO_LAS`. The user removes them from `backend/.env`.
- Local data: any `backend/local.db`.

## Already removed in this change (code, from the working tree)
- `api/las/*`, `api/customer/invoices.py`, `invoice_versions.py`, `services/document_store.py`, `services/las_refusals.py`,
  `integrations/las_central.py`, `scripts/fake_las_central.py`, and the tests that only covered them.
