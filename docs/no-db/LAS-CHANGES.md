# LAS changes — LAS becomes the only door to SAP for all customer data

Rule kept: only LAS talks to SAP. The portal calls LAS (`X-Portal-Key`), LAS reads and writes SAP. The portal never holds
SAP credentials. These are instructions for the LAS developer — the portal team does not edit LAS.

LAS already has most of the pieces: `config/sap-services.json` defines `lasWeb` (`LasWebTP`, `ZFS_LAS_WEB_T009`, described as
`CUSTOMER_STORE=sap`) and `lasCustomerDoc` (`T017`). Reuse the existing SAP customer store; do not write a second one.

---

## 1. New portal-facing API (`/api/customer-portal/…`, header `X-Portal-Key`)

All responses use the existing envelope. Every write takes `If-Match: <etag>` and returns the new `@odata.etag`; a stale
etag returns 409 `STALE_VERSION` (map SAP's 412).

| Method and path | Does | SAP |
|---|---|---|
| `POST /customers` | Sign-up: create the row, `status 00`, unique email, returns `requestId` | create `LasWebTP` |
| `GET /customers/by-email?email=` | Sign-in lookup (returns hash, status, id) | `$filter=Email eq` |
| `GET /customers/{id}` | Whole record incl. JSON fields, etag | read |
| `PATCH /customers/{id}` | Save draft or any allowed field set; body lists only changed fields | update |
| `POST /customers/{id}/submit` | `00→01`; sets round, `SubmissionJson`, `SubmittedAt` | update |
| `POST /customers/{id}/resubmit` | `04→06`, marks return items fixed | update |
| `POST /customers/{id}/change-requests` | `09→10`, writes `ChangeRequestJson` | update |
| `GET /customers/{id}/documents`, `POST …/documents`, `DELETE …/documents/{docId}`, `GET …/documents/{docId}/content` | Upload at draft time straight into DMS (C67), list, delete while draft/returned | `T017` + DMS |
| `POST /customers/{id}/documents/{docId}/change` | add / replace after onboarding | `T017` |
| `GET /customers/{id}/notifications` and `POST …/notifications/read` | see §4 | `NotifReadJson` |

Keep the existing endpoints (`/loan-applications`, drawdowns, finance, agreements, etc.) unchanged.

## 2. Maker and checker (LAS screens)

Today the portal exposes `/las/*` and LAS calls it to read, return, approve and reject onboarding requests. With no portal
database:
- LAS's maker and checker screens read and write `LasWebTP` directly and set `status` per the transition table in
  `SAP-CHANGES.md` §3.
- A return writes `ReturnItemsJson` / `ReturnHistoryJson`, `ReturnedAt`, `status 04`.
- Approve/reject set `02` / `03`, and LAS creates the business partner as it does now.
- The portal's `/las/*` routes become unused. Stop calling them once the portal flag is on.

## 3. Status handling

- One module in LAS owns the code↔name map (00–11) and the allowed-transition table. Both the portal API and LAS screens use it.
- Reject illegal transitions with 409 and a message.
- Loan applications keep their own statuses (do not reuse this domain unless SAP confirms it is separate).

## 4. Notifications and the read flag

LAS already produces the customer's communications and pushes them to the portal (`/las/notifications`). The portal can no
longer store them. LAS must instead:
1. Serve `GET /customers/{id}/notifications?since=` from wherever LAS already keeps the communication log.
2. **Decision needed:** if LAS keeps that log in its own database, that is a database in the "entire application". If it must
   be in SAP, a SAP table or the existing document store is required; I cannot see one for it.
3. Attachments (PDFs of sanction, drawdown, refund) are served from LAS on demand, not copied.
4. Read-state: `POST …/notifications/read` appends ids to `NotifReadJson`.

Same for refunds: `customer_refund` becomes a read from LAS's refund requests (`RF-…`).

## 5. Agreements

The portal stores no agreement data already. Change only the status writes: LAS sets `07` when it issues, `08` on signature
(from the signing callback), `09` on the checker's final approval. Stop sending `las.agreement.sent.v1` for the portal to write
status — the portal reads status from SAP.

## 6. Operational

- **Relay mode.** Portal calls arrive with no browser tab, so they use the job relay (`SAP_JOB_RELAY_URL`). That means one
  always-on VPN machine running `sap-relay.exe`. Every customer click now depends on it. Plan for it, or switch the LAS host to
  direct mode (`SAP_TRANSPORT=server`) once it can reach DS4.
- **Lock-out guard.** After one 401, LAS stops all SAP calls until restart. Keep that; never retry a 401.
- **Load.** The portal polls every 10 seconds per open tab. Add a short in-process cache (5–10 s) for `GET /customers/{id}` and
  coalesce identical concurrent reads, or SAP will be hit constantly.
- **Size.** `DraftJson`/`SubmissionJson` can be large; set a 1 MB limit with a clear error.
- **Idempotency.** Accept an `Idempotency-Key` header on `POST /customers` and `…/submit`, so a retried click does not create a
  second row or a second round.
- **Tests.** Cover each endpoint with a fake SAP (as `sap-relay.test.mjs` does), including 412→409 and 401 stopping calls.

## 7. Prompt to hand to the LAS developer

> Implement the portal-facing customer API in `docs/no-db/LAS-CHANGES.md` on top of the existing `lasWeb` (T009) and
> `lasCustomerDoc` (T017) SAP services. Add the new T009 fields listed in `SAP-CHANGES.md` §2. One status module with the 00–11
> map and transition table. Writes need `If-Match`. Idempotency keys on create and submit. Documents go to DMS at upload time.
> Do not add a database. Do not retry a 401. Add tests with a fake SAP.
