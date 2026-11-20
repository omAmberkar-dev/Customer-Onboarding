# Onboarding documents: the portal pushes them to LAS at Submit (2026-11-20)

The portal does not keep a customer's onboarding documents. While the customer fills the form the files are a **draft hold** in the
portal database (`onboarding_document`). At **Submit** the portal sends them to LAS; once LAS has taken them the portal drops the
bytes (it keeps each file's record, so the form still lists the file). LAS holds them through the maker's and checker's review and
stores them in SAP when the checker approves and the BP is created.

```
customer uploads (draft hold, portal DB)
   └─ Submit ──► PUT  {LAS}/api/customer-portal/portal-applications/<id>/documents     portal → LAS, X-Portal-Key
                       2xx = LAS holds them  → the portal releases its bytes and commits the submission
                       anything else         → nothing is submitted, the customer is told to try again
maker opens the application      GET /las/applications/<id>   (portal: details + document records)
checker approves                 LAS creates the BP, stores the held files in SAP (DMS + T017), then deletes its held copies
```

## The route LAS must provide

`PUT /api/customer-portal/portal-applications/{id}/documents` — `portalKey: true` like the other `/api/customer-portal/*` routes
(header `X-Portal-Key`, `PORTAL_JOURNEY_KEY`). `{id}` is the portal application (vendor) id, the same id as `/las/applications/{id}`.

Body:

```json
{
  "round": 1,
  "documents": [
    {
      "id": "pan_3f9c1a2b7d40",
      "type": "PAN card",
      "doc_type": "D01",
      "original_name": "PAN ex.jpg",
      "size": 48213,
      "content_base64": "<standard base64, with = padding>"
    },
    { "id": "aadhaar_81d2c0e6a1f4", "type": "Aadhaar card", "doc_type": "D02", "original_name": "aadhaar.pdf", "size": 90112 }
  ]
}
```

- It is the **full list** of the application's documents. An entry **with** `content_base64` is new or changed: store it. An entry
  **without** it is one LAS already holds from an earlier push (a resubmission after a return): keep it as it is. A document LAS
  holds that is **not listed** has been removed or replaced by the customer: delete it.
- `id` is stable and unique per file. `size` equals the decoded length of `content_base64` when it is present.
- `type` / `doc_type` as before: `doc_type` is the SAP code (D01 PAN card, D02 Aadhaar card, D03 GST registration certificate, D04 bank
  account proof, D05 CIN / certificate of incorporation, D06 other); `type` is the portal's label for it.
- Idempotent: the same body twice changes nothing. Answer `200 {"stored": n, "kept": m, "removed": k}` once the files are durably
  held; any non-2xx makes the portal refuse the submission, so never answer 2xx before they are stored.
- Validate what the portal already validated, defensively: PDF, JPG or PNG, at most 5 MB each, `size` matches, at most 16 files.

## What changes in LAS

- A held-file store (like the other `server/workspace/*-store.mjs`), keyed by portal application id → document id → bytes + record.
- The maker's and checker's screens list the documents from `GET /las/applications/{id}` (records) and open a file from LAS's own store
  by id, not from the portal. While the portal still holds a file (its push was not made, or pushing is switched off) that GET also
  carries `content_base64`; LAS may use it as a fallback.
- At the checker's approval `storeApplicationDocuments` reads the held files, stores them in DMS / T017 as it does now, and then deletes
  its held copies. The portal deletes whatever it still has when the approve action reaches it.

## Switch

The portal only pushes when `PORTAL_PUSH_DOCUMENTS_TO_LAS=on` in its backend `.env` (default **off**). Turn it on once LAS has the
route above deployed: with it on and the route missing, every Submit is refused. With it off nothing changes from today: LAS keeps
reading the bytes from `GET /las/applications/{id}`.

## Prompt for the LAS repo

> In Loans-Against-Securities, add the receiving side of the Customer Onboarding portal's document push, as specified in
> `Customer-Onboarding/docs/LAS-DOCUMENT-PUSH.md`.
> 1. Route: `PUT /api/customer-portal/portal-applications/{id}/documents` with `portalKey: true` (server/routes/index.mjs). Body
>    `{ round, documents: [{ id, type, doc_type, original_name, size, content_base64? }] }`. Treat the list as the full set: store each
>    entry that has `content_base64`, keep the ones without it that are already held, delete held ones that are not listed. Validate
>    PDF/JPG/PNG, at most 5 MB each, at most 16 files, and that `size` equals the decoded length. Answer 200
>    `{ stored, kept, removed }` only after the files are durably written; 4xx for a bad body, 5xx if it could not store them.
> 2. Store: a new `server/workspace/portal-document-store.mjs` in the pattern of the other workspace stores (safe write, an env var to
>    name the file or directory, never under `data/` in tests). Keyed by portal application id and document id.
> 3. Maker/checker: `getDocument` in server/integrations/portal.mjs must read the file from this store by id, falling back to
>    `content_base64` on `GET /las/applications/{id}` when LAS has not been sent it. `withoutContent` stays. The list of documents the
>    screens show still comes from the application.
> 4. At the checker's approve, `storeApplicationDocuments` (portal-customer.mjs) must take the files from this store (else from the
>    application's `content_base64`), store them in DMS and T017 as now, skip ones already linked (same type and name), and delete the
>    held copies of the application only after every file is stored.
> 5. Tests in the style of tests/portal-document-store.test.mjs: the route stores / keeps / removes as above and is idempotent; it
>    refuses a wrong key, a bad body and an oversize file; a file held from a push opens for the maker; the approve stores the held files
>    and then empties the store; a failed store leaves them for the retry.
