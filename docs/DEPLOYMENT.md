# Customer Self Service Portal — deployment (Azure App Service)

Two independent apps, deployed separately:

| Folder | What | Azure resource | Start |
| --- | --- | --- | --- |
| `backend/` | Flask API (Python 3.12+) | App Service, Linux, Python | `gunicorn --config gunicorn.conf.py wsgi:app` |
| `frontend/` | React + Vite single-page app | Static Web App (or any static host) | `npm ci && npm run build` → `dist/` |

The browser talks only to the backend. The backend talks to MySQL, Azure Blob Storage, the shared services API and
LAS Central (`/api/customer-portal/*`). The browser never calls LAS or SAP.

The folder layout of both apps is in [STRUCTURE.md](STRUCTURE.md).

## Backend on App Service

1. Create a **Linux** Web App, runtime **Python 3.12** (or newer).
2. **Configuration → General settings → Startup command:**
   `gunicorn --config gunicorn.conf.py wsgi:app`
3. **Configuration → Application settings** (these replace `.env`; never upload `.env`):

   | Setting | Value |
   | --- | --- |
   | `APP_ENV` | `production` |
   | `SCM_DO_BUILD_DURING_DEPLOYMENT` | `true` (App Service installs `requirements.txt`) |
   | `AUTH_SECRET_KEY` | a long random value: `python -c "import secrets; print(secrets.token_hex(32))"` |
   | `DB_HOST`, `DB_PORT`, `DB_NAME`, `DB_USER`, `DB_PASSWORD` | the portal database |
   | `CORS_ORIGINS` | the frontend's address, e.g. `https://<static-app>.azurestaticapps.net` |
   | `PORTAL_PUBLIC_URL` | the same frontend address (links in emails) |
   | `LAS_API_URL` | `https://fs-las-api-dwadfachgqbpgnfm.centralindia-01.azurewebsites.net` |
   | `LAS_INTEGRATION_KEY` | = `PORTAL_LAS_KEY` in LAS's settings |
   | `PORTAL_JOURNEY_KEY` | = `PORTAL_JOURNEY_KEY` in LAS's settings |
   | _(none)_ | onboarding documents are kept in the database (`migrations/onboarding_document.sql`), not in blob storage |
   | `SHARED_SERVICE_API_KEY`, `SMTP_*`, `SUPPORT_*` … | as in `.env.example` |

   Leave `LAS_API_URL_FALLBACK` unset in Azure (it is for a developer's local LAS).
4. **Health check** (Monitoring → Health check): path `/health`. `/health?db=1` also opens a database connection.
5. Allow the App Service's outbound IPs on the MySQL server's firewall.
6. Deploy the `backend` folder (VS Code Azure extension, `az webapp up`, or a GitHub Action with
   `app-location: backend`).

The app runs one gunicorn process with 8 threads (`GUNICORN_WORKERS` / `GUNICORN_THREADS`). Keep one process: the
login lockout, the captcha's single use and the Support rate limit are held in memory per process.

## Frontend on Azure Static Web Apps

1. Create a Static Web App. Build settings: app location `frontend`, output location `dist`.
2. Build-time settings (Vite bakes them into the bundle; never put a secret here):

   | Setting | Value |
   | --- | --- |
   | `VITE_API_BASE_URL` | the backend's address, e.g. `https://<backend-app>.azurewebsites.net` |
   | `VITE_SHARED_SERVICES_URL` | `https://fs-quad-shared.azurewebsites.net` |
   | `VITE_VERIFICATION_MODE` | `new` |

3. `public/staticwebapp.config.json` sends every unknown path to `index.html` (React Router) and sets caching and
   security headers.

## Order of a first deployment

1. Run every script in `backend/migrations/` that the database does not have yet.
2. Deploy the backend; check `https://<backend>/health?db=1` answers `{"status": "ok"}`.
3. Deploy the frontend with `VITE_API_BASE_URL` pointing at the backend.
4. Put the frontend's address in the backend's `CORS_ORIGINS` and `PORTAL_PUBLIC_URL`; restart the backend.
5. In LAS's settings, set the portal's address (the URL LAS calls for `/las/*`) and the two shared keys.

## LAS Central

The backend calls `LAS_API_URL` first and `LAS_API_URL_FALLBACK` (if set) when the first is unreachable or lacks a
route (reads also on a 5xx). A write is never repeated on the second LAS after a timeout or a 5xx, because the two
LAS servers keep separate workflow records.

As of 2026-11-17 the deployed LAS does not yet have the portal routes added since 2026-11-16 (drawdowns, loan
applications, LAS's forms) or the job-relay read path for the customer pages; until LAS deploys those, those pages
fall back to a local LAS when one is running, and otherwise show "can't be loaded right now".

## Local development

```
npm run dev            # from the repo root: installs what is missing, runs backend (5000) and frontend (5173)
```
or separately: `cd backend && python app.py`, `cd frontend && npm run dev`.
