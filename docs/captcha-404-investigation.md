# Login "captcha" returns 404 NOT FOUND (investigation, revised)

Reported: after typing the captcha on the portal sign-in page, the request answered `404 NOT FOUND`. The payload (email, password, captcha_id, captcha) was correct.
This replaces the first version of this file, which blamed a wrong server. The new evidence below points at the SAP call behind the captcha check.

## Which request fails

Two requests are involved, and they behave differently:

| Request | Touches SAP? | Can it return 404 from our code? |
| --- | --- | --- |
| `GET /vendors/captcha` (the image) | No: `issue()` only signs a hash | Only if the browser reached a server without this route |
| `POST /vendors/login` (after typing the code) | **Yes**: `login_captcha.verify` -> `sap_core.claim` writes the one-use nonce to SAP (T032) | **Yes**, see below |

The error happened after typing the code, so it is the second request.

## The 404 path in the code (verified by reading)

1. `backend/portal/api/customer/account.py` login calls `login_captcha.verify(...)` before the password check.
2. `verify` calls `sap_core.claim("CAPTCHA_NONCE", nonce, ...)`, which POSTs to the OData service `LasEphemeralKey` (T032).
3. `sap_client.service_root("LasEphemeralKey")` builds:
   `{SAP_BASE_URL}/sap/opu/odata4/sap/LasEphemeralKey/srvd_a2x/sap/LasEphemeralKey/0001/`
4. `sap_client._error_from` turns any HTTP 404 from that URL into `SapError("NOT_FOUND", "Not found.", 404)`.
5. `backend/portal/errors.py` returns a `SapError` with its own status, so the browser receives **404 `{"error": "Not found."}`**.

So a 404 on login means SAP (or the relay in front of it) answered 404 for the `LasEphemeralKey` service URL. The `sap_error` handler logs the real cause (`SAP_ERROR POST /vendors/login: NOT_FOUND HTTP 404 ...`); that log line says which URL and which SAP message.

Not the cause (checked): the frontend path (`/vendors/captcha`, `/vendors/login`), the blueprint prefix, and the `SAP_STORAGE` switch (off gives 503, not 404).

## Why the relay on port 3001 matters

LAS Central on `Adil-dev` (`docs/SAP-RELAY-ARCHITECTURE.md`) reaches SAP only through the relay `sap-relay.exe` on `http://localhost:3001`. The relay forwards every request to the **same path** on the SAP host and returns SAP's answer unchanged. It adds no credentials, it keeps SAP's session cookie so CSRF works, and it stops itself when the laptop locks or sleeps.

This portal backend does not use the relay. `sap_client` calls `SAP_BASE_URL` (currently the SAP host, `https://vhnlqds4ap01.sap.niififl.in:44300`) directly. From a machine that is not on the VPN, that host is unreachable (that gives 503, not 404).

Facts seen on this machine on 2026-11-28:
- `sap-relay.log`: the relay was started at 08:47 and **stopped at 09:21 ("the laptop was locked")**. A stopped relay gives connection errors, not 404.
- The SAP host was unreachable by direct call. The relay port answered 401 once earlier, while it was running.

## Most likely causes, in order

1. **The `LasEphemeralKey` OData service URL is not what SAP serves.** Rakshit's handover says: "Action URLs, property names of the new services ... are unverified against live `$metadata`." The service binding name or version (`/0001/`) may differ, or the service is not published/activated on DS4 client 100. SAP answers 404, the portal passes it on.
2. **Base URL goes to a host that does not serve these services** (a different SAP system, or a relay `sapBaseUrl` / `serviceRoot` in the relay's `config.json` that points elsewhere). The relay forwards the path as is, so a wrong target gives 404 for every service.
3. Less likely: a teammate's backend runs on a machine where `SAP_BASE_URL` points at a relay that is not theirs or not running the right target.

I could not confirm which of these from here, because the SAP host and the relay were unreachable at the time of the check.

## Fix

**A. Find the exact failing URL (2 minutes).** Read the backend log line `SAP_ERROR POST /vendors/login: NOT_FOUND HTTP 404 ...` on the machine that served the failing login. It carries the URL and SAP's message.

**B. Verify the service against SAP (VPN on, relay running).** Open
`{SAP base}/sap/opu/odata4/sap/LasEphemeralKey/srvd_a2x/sap/LasEphemeralKey/0001/$metadata?sap-client=100` (browser, signed in, or through the relay at `http://localhost:3001/...`).
- 200 with metadata: the service is fine; compare the entity set name and keys with `sap_core.py` (`EPHEMERAL`, `P_EPHEMERAL`, `_ekey`).
- 404: the binding or version is wrong or not published. Either publish it in SAP, or set the override that already exists in the client:
  `SAP_SERVICE_URL_LASEPHEMERALKEY=<the real service root, ending in />` in `backend/.env`. No code change needed.

**C. Use the relay the same way LAS does, if this backend runs on the laptop with the relay.** In `backend/.env` set
`SAP_BASE_URL=http://localhost:3001` (instead of the SAP host). The relay forwards the same paths, so `sap_client` works unchanged; `SAP_USERNAME`/`SAP_PASSWORD` still come from the `.env` and travel on each call (as in LAS). Keep `SAP_CLIENT=100`. Conditions: VPN on, relay window open and not locked/asleep, relay `config.json` `sapBaseUrl` set to the DS4 host. This is unverified against live SAP; confirm with one login while watching `sap-relay.log`.

**D. Guard against the lock-out.** Do not retry a login that returns a 401/SAP auth error: FS_DEV can be locked. A 404 is not an auth failure and is safe to retry once after the fix.

**E. Make it easier to find next time (done on branch `fix/login-captcha-sap-404`).**

| File | Change |
| --- | --- |
| `backend/portal/services/sap_core.py` `claim()` | An insert answered 404 now raises `SapError("SAP_SERVICE_NOT_FOUND", ..., 503)` with the URL hint in `detail` (logged by `errors.py`). The customer sees the usual "We couldn't reach our system just now" (503) instead of a bare 404 "Not found." It is only for inserts: `NOT_FOUND` on a read still means "no such row" and is unchanged everywhere else. |
| `backend/tests/services/test_sap_core.py` | New test `test_claim_answers_503_not_404_when_the_service_is_not_there`. Backend suite: 343 pass (342 before). |
| `backend/.env.example` | Documents `SAP_BASE_URL=http://localhost:3001` for going through the relay, with its conditions. |

This does not fix the missing service itself: steps A to C above still decide that. After this change the failing login shows as 503, and the log line `SAP_ERROR POST /vendors/login: SAP_SERVICE_NOT_FOUND ...` names the URL to check.

## Open questions for Rakshit

1. Is the `LasEphemeralKey` service (T032) published on DS4 client 100, with binding `LasEphemeralKey` and version `0001`?
2. Should the portal backend call SAP directly (`SAP_BASE_URL` = the host) or through the relay (`http://localhost:3001`)? The comment block at the end of the backend's previous `.env` said the portal never connects to SAP (LAS Central does); the handover says it does. Which is right?
3. Does the relay's `config.json` `sapBaseUrl` point at DS4 for the teammate who saw the 404?
