# Project structure

The Customer Self Service Portal is two apps in one repository, started together from the root (`npm run dev`):

```
Customer Self Service Portal/
├── backend/                 Flask API (Python)  - the portal's server
├── frontend/                React app (Vite)    - what the customer sees
├── docs/                    Integration and deployment notes (this file included)
├── package.json, setup.mjs  Root scripts: install both apps and run them together
└── .gitignore
```

The portal keeps no loan records of its own. Loans, sanctions, drawdowns, refunds and the customer's SAP record live in
LAS (Loans Against Securities), which the portal calls server to server. Agreements live in LAS Central.

## Backend - `backend/`

```
app.py, wsgi.py, gunicorn.conf.py   Entry points (dev server, gunicorn)
migrations/                         SQL for the tables the portal owns, one file per feature
scripts/                            Developer tools (fake LAS Central, SQLite import)
tests/                              Mirrors the code (see below)
portal/
├── __init__.py                     create_app(): registers every blueprint, in one place
├── config.py, errors.py            Settings read from the environment; shared error helpers
├── core/                           Plumbing every route uses: auth (tokens, stages), db, sqlite_db, safe_html
├── api/                            HTTP routes only. Thin: read the request, call services, shape the answer
│   ├── customer/                   The signed-in customer's own routes (/vendors/me/...): account, profile, loans,
│   │                               drawdowns, refunds, loan closure, invoices, documents, notifications, readiness, support
│   ├── las/                        What LAS calls (/las/..., X-LAS-Key): application review, document transfer,
│   │                               change-request review, events
│   └── onboarding/                 Sign-up, the application form and its submit, phone verification, sign-in captcha
├── services/                       Business rules with no HTTP in them: vendors, demat, PAN registry, readiness,
│                                   agreement hold/signing, rejections, update requests, document store
└── integrations/                   Clients for other systems: LAS (las_client, las_central), email and shared services,
                                    the identity-verification APIs
```

Dependencies point one way: `api` -> `services` -> `core`, and `api`/`services` -> `integrations`. `core` and `integrations`
never import `api`. A route module that grows rules moves them into `services`.

### Where new backend code goes

| You are adding                                         | Put it in                                      |
| ------------------------------------------------------ | ---------------------------------------------- |
| A screen's endpoint for the signed-in customer         | `portal/api/customer/<feature>.py`             |
| An endpoint LAS (or LAS Central) calls                 | `portal/api/las/<feature>.py`                  |
| A step of signing up or submitting the application     | `portal/api/onboarding/`                       |
| A rule, a validation or a calculation                  | `portal/services/<topic>.py`                   |
| A call to another system                               | `portal/integrations/<system>.py`              |
| A new table                                            | `migrations/<feature>.sql` and a note in its module |
| A new blueprint                                        | register it in `portal/__init__.py`            |

### Tests - `backend/tests/`

```
conftest.py                 Shared fakes (database, LAS, storage) and `patch_app`
api/customer, api/las, api/onboarding     One test file per route module
services/                   Tests of the business rules
test_*.py (top level)       Flows that cross modules (application lifecycle, fake LAS Central end to end, ...)
```

A new test goes next to the module it covers; a test that walks a whole flow stays at the top level.

## Frontend - `frontend/src/`

```
main.jsx, App.jsx               Mounts the app; providers
routes/AppRoutes.jsx            Every route and who may open it
pages/                          One file per screen (HomePage, RefundsPage, LoansDrawdownPage, ...), with its test
components/<feature>/           The screen's parts, grouped by feature: loans, refunds, finance, invoices, documents,
                                readiness, agreement, vendor-request (the onboarding form), layout (shell), common
hooks/                          Reusable behaviour: auto-refresh, verification, autosave, readiness
api/                            Every call to the backend, one file per area; `vendorApi.js` re-exports them
utils/                          Pure helpers and rules (formatting, finance, loans, notifications), with their tests
context/                        Auth and feature flags
schemas/, data/                 Form validation schemas; constant lists (document types, country codes)
styles/                         index.css (tokens and Tailwind), shell.css, login.css, motion.css; `las/` is the LAS design system
las/                            LAS's own loan forms, run inside the portal (copied from LAS; see las/src)
test/                           Test helpers and mocks
```

### Where new frontend code goes

| You are adding                      | Put it in                                         |
| ----------------------------------- | ------------------------------------------------- |
| A screen                            | `pages/<Name>Page.jsx` and a route in `AppRoutes` |
| A part of a screen                  | `components/<feature>/`                           |
| A backend call                      | `api/<area>.js`, re-exported from `vendorApi.js`  |
| Logic with no UI                    | `utils/`, with a `*.test.js` beside it            |
| Behaviour several components share  | `hooks/`                                          |

Tests sit beside the file they test (`Thing.jsx` / `Thing.test.jsx`).

## Not committed

`node_modules/`, `.venv/`, `dist/`, `.env` files, local databases, and screenshots dropped in the repository root are
ignored (see `.gitignore`). Secrets belong in `.env`, never in a tracked file; `.env.example` lists every setting.
