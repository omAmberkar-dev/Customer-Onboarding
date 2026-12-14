# Customer Self Service Portal

A web portal where a customer onboards with a lender and then manages their loans. It is the public front door to
**LAS Central** (Loans Against Securities):

- **Onboarding** – register, verify phone / email / PAN / GSTIN / bank / demat, upload documents, sign the agreement.
  LAS's maker and checker review the application; the portal shows the outcome and any "returned to customer" requests.
- **Self service** – once active, the customer sees their loans, drawdowns, refunds, loan closure, invoices,
  agreements, documents, notifications and Help & Support, and can raise change requests.
- **Everything is stored in SAP.** The portal keeps no database, cache or file store of its own: data and caches live in
  SAP tables, files in SAP DMS (see [AGENTS.md](AGENTS.md)). The browser talks only to the backend; the backend talks to
  SAP (OData), LAS Central and the shared services (email / OTP / identity checks).

```
frontend/  React 19 + Vite + Tailwind   what the customer sees
backend/   Flask API (Python 3.12+)     portal/api (routes) -> portal/services -> portal/integrations (SAP, LAS, shared)
docs/      Integration, SAP schema and deployment notes (start with docs/STRUCTURE.md)
```

## Prerequisites

- Node.js 20+ and npm
- Python 3.12+ (on Windows tick "Add to PATH")
- For real data: network access to the SAP system (VPN, relay or SAP Bridge, see `SAP_CONNECTION_MODE`) and credentials
  for SAP, the shared services and LAS. Without them the app still starts, see "Running without SAP" below.

## Configure

Secrets are **never** committed. Each app reads them from its own `.env`, which is git-ignored.

```bash
cp backend/.env.example  backend/.env      # then fill in the values
cp frontend/.env.example frontend/.env     # VITE_* only: these end up in the browser, never put a secret here
```

Generate the portal's own secrets instead of inventing them:

```bash
python -c "import secrets; print(secrets.token_hex(32))"      # AUTH_SECRET_KEY, AGREEMENT_OTP_SECRET
python -c "import secrets; print(secrets.token_urlsafe(32))"  # PORTAL_JOURNEY_KEY (must match LAS's .env)
```

Keys that must be set for a working setup (full list and comments in `backend/.env.example`):

| Key | Used for |
| --- | --- |
| `AUTH_SECRET_KEY` | Signs sessions, captcha and OTP proofs. Unset = random per start (everyone is signed out on restart). Required in production. |
| `SAP_BASE_URL`, `SAP_CLIENT`, `SAP_USERNAME`, `SAP_PASSWORD` | The single SAP technical user. A wrong password locks the user out for LAS too, so the portal never retries a 401. |
| `SHARED_SERVICE_API_KEY` | Email templates, OTP and identity checks through the shared services. |
| `LAS_API_URL`, `PORTAL_JOURNEY_KEY` | Server-to-server link to LAS Central. The key must equal the one in LAS's `.env`. |
| `SMTP_*` | Optional own mailbox for support emails. |
| `FSDB_RATES_CODE` | Optional market prices. |

With `APP_ENV=production` the server refuses to start unless `AUTH_SECRET_KEY`, the `SAP_*` keys, `PORTAL_PUBLIC_URL`
and `CORS_ORIGINS` are set (`backend/portal/config.py`).

## Run

From the repository root:

```bash
npm install        # root tooling (concurrently, nodemon)
npm run dev        # creates backend/.venv, installs both apps' dependencies, then starts both
```

- Frontend: http://localhost:5173
- Backend API: http://127.0.0.1:5000 (health check: `/health`)

Run them separately if you prefer:

```bash
npm run dev:backend                       # backend with auto-reload
npm run dev:frontend                      # Vite dev server
# or by hand
cd backend && .venv/Scripts/python app.py # Windows; use .venv/bin/python on macOS / Linux
```

The Flask debugger is **off** by default; set `FLASK_DEBUG=1` only on your own machine.

**Running without SAP:** with `SAP_STORAGE=off` (the default) the API answers `503` for everything except `/health`.
Set `SAP_STORAGE=on` plus the SAP keys to use real data.

Production: `gunicorn --config gunicorn.conf.py wsgi:app` (keep one worker, see the notes in `.env.example`) and
`npm run build` in `frontend/` for the static bundle. Details in [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md).

## Test

Backend (pytest; SAP calls are mocked, no network or credentials needed):

```bash
cd backend
.venv/Scripts/python -m pip install pytest    # pytest is not in requirements.txt
.venv/Scripts/python -m pytest
.venv/Scripts/python -m pytest tests/services/test_sap_core.py -k event   # one file / one test
```

`tests/conftest.py` sets a throwaway `AUTH_SECRET_KEY` and `SAP_STORAGE=on`, and lists a few test files that are skipped
until they are rewritten against SAP mocks (`collect_ignore`).

Frontend (Vitest + Testing Library, plus lint):

```bash
cd frontend
npm test
npm run lint
```

## Security notes

- Never commit `.env` files. `.gitignore` already blocks `.env`, `.env.*` and `.env_*`; only `*.env.example` is tracked.
- If a credential is ever committed, deleting the file is not enough: it stays in git history. Rotate it at its source
  (SAP, the shared-services owner, LAS, the mailbox provider) and then purge the history.
