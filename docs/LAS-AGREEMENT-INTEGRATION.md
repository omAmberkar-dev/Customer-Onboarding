# LAS Central ⇄ Customer Portal: agreement signing (contract + build plan)

Status: v2 DRAFT, after reviews by the DSA-SSP backend/frontend and DSA Central sessions, and the user's decisions.

## 0. Principles (user decisions)

- **LAS Central is the system of record.** The portal stores NO agreement data: no agreement tables, no PDF blobs, no
  outbox. Everything about an agreement travels over HTTP between the two servers. The only portal DB write is the existing
  `vendor.status` stage column (gating).
- Signature = simple electronic signature as in DSA-SSP: drawn/typed/uploaded image + WhatsApp OTP + stamped into the
  reserved block + "Certificate of Electronic Signing" page. Not PKI, PAdES or Aadhaar eSign.
- Auth mirrors DSA: Central -> portal is HMAC-signed; portal -> Central uses a static `X-Integration-Key`.
  `event_id` / `otp_proof_id` dedupe at Central is the only replay control on the key direction.
- No decline, no countersign. Help path = "Contact support" link (prefilled with the agreement reference).
- A correction (e.g. wrong signatory mobile) is a **re-issue of the same agreement_id** by Central while unsigned; its
  `issued_sha256` changes, which invalidates any OTP proof bound to the old document.

## 1. Journey

```
LAS maker submit -> LAS checker approve        vendor.status Pending -> 01 -> approved ("Agreement being prepared")
Central issues / re-issues the letter          las.agreement.sent.v1 notice -> vendor.status agreement_sent (gated on /agreement)
Customer reviews, WhatsApp OTP, signs          portal stamps PDF, POSTs portal.agreement.signed.v1 to Central (synchronous)
Central answers 200 accepted                   vendor.status agreement_signed (read-only "Signed" page)
Next activity                                  TBD
```
Blocking rule: a sent notice gates the customer only while vendor.status is `approved`, `agreement_sent` or
`agreement_signed` (onboarding). For any later status (active, ...) a new version / renewal is shown as "Ready to sign" on
`/agreements` without blocking; the older signed agreement still covers the customer until its end_date.

## 2. Central -> portal (push, HMAC)

`POST /integrations/las/events`, header `X-LAS-Signature: sha256=<hex HMAC-SHA256(LAS_CALLBACK_SECRET, raw body)>`
(compared as bytes, constant time; 401 `invalid_signature`; 503 when the secret is unset). Body ≤ 64 KB (no PDF).

`las.agreement.sent.v1`:
```json
{ "contract_version":"1.0", "event_id":"<36-char uuid>", "event_type":"las.agreement.sent.v1",
  "occurred_at":"2026-11-18T10:00:00Z", "source_system":"LAS-Central",
  "customer_id":1234, "agreement_id":"LASAGR-0001", "version":1, "reissue":false }
```
| Case | Reply | Central action |
|---|---|---|
| status moved / already correct | 200 `{accepted:true}` | done |
| customer is past onboarding (non-blocking) | 200 `{accepted:true, gated:false}` | done |
| unknown customer_id | 404 `customer_not_found` | final (dead-letter) |
| customer not approved yet | 409 `customer_not_ready` | **retry** (ordering) |
| bad envelope | 422 `invalid_event` | final |
| 401 / 429 / 5xx / network | — | retry, max 20, backoff min(900, 2^n) s |

The notice is idempotent by nature (it only sets a status), so no inbox ledger is kept.

## 3. Portal -> Central (pull + post, `X-Integration-Key: <LAS_CENTRAL_INTEGRATION_KEY>`)

Base `{LAS_CENTRAL_URL}/api/integrations/customer-portal/v1`, timeout `LAS_CENTRAL_TIMEOUT_SECONDS`.

- `GET /customers/{customer_id}/agreements` -> `{items:[{agreement_id, version, reference, status: sent|signed|superseded,
  issued_at, effective_date, end_date, tenure{years,months}, issued_sha256, document{filename, byte_size},
  signatory{name, designation, mobile:{dialCode, number}}, signature_blocks{customer:{page,x,y,width,height}}|null,
  signed{signed_at, signed_sha256, filename, byte_size}|null, renewal{state: none|requested, requested_at}|null}]}` newest first.
  Rules Central must keep: end_date ≥ effective_date (tenure informational); the newest **signed** agreement's end_date
  drives expiry; a superseded signed agreement keeps its signed copy.
- `GET /customers/{id}/agreements/{agreement_id}/document` -> application/pdf (issued), header `X-Content-SHA256`.
- `GET /customers/{id}/agreements/{agreement_id}/signed-document` -> application/pdf.
- `POST /agreement-events` with one of:

`portal.agreement.signed.v1`
```json
{ "contract_version":"1.0", "event_id":"<uuid>", "event_type":"portal.agreement.signed.v1", "occurred_at":"...",
  "source_system":"LAS-Customer-Portal", "customer_id":1234, "agreement_id":"LASAGR-0001", "version":1,
  "signed_at":"...", "signed_by":"<portal login email>", "client_ip":"...",
  "signing":{"method":"esign","evidence":{"issued_sha256","signed_sha256","signer_name","signer_designation",
    "signer_mobile_masked","otp_channel":"whatsapp","otp_verified_at","otp_proof_id","signature_method",
    "details_confirmed_at","signed_at","ip","user_agent","signature_block_applied"}},
  "document":{"filename","mime_type":"application/pdf","byte_size","sha256","base64"} }
```
`portal.agreement.renewal_requested.v1` `{envelope, customer_id, agreement_id, version, requested_at, note?}`
`portal.agreement.renewal_withdrawn.v1` `{envelope, customer_id, agreement_id, version, withdrawn_at}`

Central's checks and replies for the signed event (copied from DSA Central):
(i) evidence.issued_sha256 == hash Central holds for the CURRENT issue of that agreement, (ii) sha256 of decoded bytes ==
document.sha256 == evidence.signed_sha256, (iii) `otp_proof_id` never used before, (iv) allow-listed evidence keys, each
≤ 300 chars, (v) base64 length%4 + charset, `%PDF-`, ≤ 5 MB; ledger digest over key-sorted JSON, recorded in the same
transaction as the effect.
| Case | Reply |
|---|---|
| recorded | 200 `{accepted:true, duplicate:false}` |
| same event_id + same content | 200 `{accepted:true, duplicate:true}` |
| already signed with the same signed_sha256 | 200 `{accepted:true, duplicate:true}` |
| superseded / already signed differently | 409 `agreement_superseded` / `agreement_already_signed` |
| issued_sha256 mismatch (re-issued meanwhile) | 409 `agreement_reissued` |
| otp_proof_id reused | 409 `otp_proof_used` |
| unknown agreement / wrong customer | 404 `agreement_not_found` |
| validation | 422 `invalid_event` (+ field) |
Renewal: one open request per agreement (second = 200 `{ignored:"already_requested"}`), superseded = 200
`{ignored:"superseded"}`; Central creates a task for a person, never an automatic new version.

Delivery is **synchronous**: the customer's Sign click waits for Central. 2xx accepted -> success; 409 stale codes -> the
UI reloads; 5xx / timeout -> "LAS is not reachable, your signature was not recorded, try again" (same event_id reused on
retry within the request, so a lost response is a duplicate, not a double sign).

## 4. Signing in the portal (stateless)

Customer API (Bearer token, `vendor_required`); every call is scoped by the session's vendor_id, lookups miss = 404.
- `GET  /vendors/me/agreements` -> Central's list, shaped for the UI (+ `can_sign`, `signing{available, reason?,
  signatory{name, designation, mobile_masked}, signature_methods, otp{length, expires_in_seconds, resend_after_seconds,
  max_attempts}}`).
- `GET  /vendors/me/agreements/<id>/document`, `/signed-document` (proxied from Central, `Cache-Control: no-store`).
- `POST /vendors/me/agreements/<id>/signing/otp` -> sends a 6-digit code by WhatsApp to the signatory mobile from Central;
  returns `{sent_to, expires_in_seconds:600, resend_after_seconds:60, attempts_allowed:5, otp_token}`.
  `otp_token` = itsdangerous-signed `{vid, agreement_id, issued_sha256, phone, code_hmac, nonce}` (max age 600 s).
- `POST /vendors/me/agreements/<id>/signing/otp/verify {otp, otp_token}` -> `{verified:true, valid_for_seconds:900, proof_token}`;
  proof = signed `{vid, agreement_id, issued_sha256, phone, verified_at, proof_id}` (max age 900 s).
- `POST /vendors/me/agreements/<id>/signing/preview {signature, method}` -> stamped PDF, no certificate, nothing kept.
- `POST /vendors/me/agreements/<id>/sign {signature, method, details_confirmed:true, proof_token}` -> updated agreement.
  Order: throttle -> cheap validation (details_confirmed is exactly true, method, decode image) -> verify proof (vid,
  agreement, phone and issued_sha256 must match Central's current agreement) -> fetch issued PDF, re-check sha256 -> stamp +
  certificate in memory -> POST to Central -> on accept, vendor.status agreement_sent -> agreement_signed.
- `GET/POST/DELETE /vendors/me/renewal(-request)` -> proxied to Central's list / renewal events.

Limits held in memory per worker (approximate, documented): 5 wrong codes per otp nonce, 60 s resend wait and
10 sends/h per vendor, 10 sign + 30 preview calls/h per vendor. Single use of a proof is enforced by Central
(`otp_proof_id`). Ported from DSA-SSP `pdf_signing.py` (caption/certificate layout) and the OTP policy of `signing_otp.py`.

## 5. Portal changes

Removed: `portal/api/customer/agreements.py` old flow (vendor_agreement / agreement_otp / agreement_event reads and writes,
email code, decline, details-review change request, `/agreements/verify`), `agreement_pdf.fill_placeholders` template,
`change_requests.restore_after_change_request_cancel`, related frontend (AgreementWelcome, DetailsReview, DeclineDialog,
VerifyAgreementPage, AgreementUpdated).
Re-pointed to Central: `agreement_hold` (newest signed end_date, short in-memory cache, fail-open with a log),
customer_home / notifications agreement readers.
New: `portal/integrations/las_central.py` (client), `portal/api/las/las_events.py` (HMAC inbound), `portal/services/
agreement_signing.py` (OTP tokens, stamping, certificate), `scripts/fake_las_central.py` (dev stand-in for Central).
Changed: LAS checker approve -> `approved`; new frontend stage page for `approved`; gate redirects; react-pdf viewer.
Env: `LAS_CALLBACK_SECRET`, `LAS_CENTRAL_URL`, `LAS_CENTRAL_INTEGRATION_KEY`, `LAS_CENTRAL_TIMEOUT_SECONDS`,
`AGREEMENT_OTP_SECRET` (falls back to AUTH_SECRET_KEY), WhatsApp template vars (existing).
