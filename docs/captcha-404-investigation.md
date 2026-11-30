# Login "captcha" returns 404 NOT FOUND (investigation, revised twice)

Reported: after typing the captcha on the portal sign-in page, the request answered `404 NOT FOUND`. The payload (email, password, captcha_id, captcha) was correct.

**Corrections to the earlier versions of this file / the Slack notes:** the service URL I quoted before (`.../LasEphemeralKey/srvd_a2x/sap/LasEphemeralKey/0001/`) was wrong. It came from a mistake in my probe (I passed the entity name where the service name belongs). The portal really uses service `zfs_sd_lascore` and binding `zfs_sb_lascore_o4`. The conclusions below come from reading SAP (DS4) with the ADT tools and from LAS Central on `Adil-dev`.

## Which request fails

| Request | Touches SAP? |
| --- | --- |
| `GET /vendors/captcha` (the image) | No: only signs a hash |
| `POST /vendors/login` after typing the code | Yes. `login_captcha.verify` -> `sap_core.claim` inserts the one-use nonce into T032 |
| a wrong password on that login | Yes. `auth.record_login_failure` -> `sap_core.hit` calls the static action `Hit` on `LasEphemeralKey` |

Everything the captcha and the login throttle do is stored and checked in SAP (T032, entity `LasEphemeralKey`).

## What SAP has (checked with ADT on DS4, package `ZFS_LAS_2026`)

| Object | Finding |
| --- | --- |
| Service definition `ZFS_SD_LASCORE` | Exists and exposes `LasEphemeralKey` (and `LasEvent`, `LasVerification`, `LasEmailGroup`, `LasConfig`, `LasCache`, `LasEventCursor`, ...). There is **no** separate `LasEphemeralKey` service. |
| Service binding `ZFS_SB_LASCORE_O4` | Exists ("LAS LASCORE OData V4 API"). I could not check from here whether it is **published**. |
| CDS root view `ZFS_R_LASEPHEMERALKEY` (table `zfs_las_web_t032`) | Keys `key_type`, `key_value`; fields `counter`, `window_start`, `expires_at`, `digest`, `created_at`, `payload`. All fields the portal sends exist. |
| Behaviour `ZFS_R_LASEPHEMERALKEY` | `create`, `update`, `delete` allowed; static action `Hit` with parameters `ZFS_A_EPHHIT` (`key_type`, `key_value`, `window_seconds`, `limit`) and result `ZFS_A_EPHHITRES` (`counter`, `limit`, `allowed`, `retry_after_seconds`). Names match `P_EPHEMERAL` in `sap_core.py`. |

So the entity, its fields and the action parameters are all as the portal expects.

## The mismatch found

`sap_core.py` called the actions **without the OData V4 namespace**: `LasEphemeralKey/Hit`, `LasVerification/RegisterCode`, `<instance>/Verify`, `/Consume`, `/Discard`. `ACTION_NS` was `""` with the comment "URL forms of the actions are unverified."

LAS Central on `Adil-dev` calls every static or bound action of this SAP system with the qualified name, for example
`TreasuryFlow/com.sap.gateway.srvd_a2x.zfs_sd_trmflowpost.v0001.PostFlows`, `BpSiAuth/com.sap.gateway.srvd_a2x.zfs_sd_bpsiauth.v0001.SetAuthorization`.
For the portal that is `LasEphemeralKey/com.sap.gateway.srvd_a2x.zfs_sd_lascore.v0001.Hit`. An unqualified action name is not found by SAP, so the request is answered 404; `sap_client` turns that into `SapError NOT_FOUND`, and the portal returns it as `404 {"error": "Not found."}`.

This hits the login whenever `hit` runs (a wrong password, and the support/agreement rate limits) and the OTP actions (RegisterCode, Verify, Consume, Discard). It does **not** explain a 404 on the nonce insert (`claim`, a plain POST): for that one the other causes below apply.

## Same problem for the email and WhatsApp codes ("Email verification is unavailable right now")

Sign-up emails and WhatsApp codes both start with `sap_verification.register` -> `sap_core.register_code`, the static action `RegisterCode` on `LasVerification` (T031). Any `SapError` there is answered as `503 "Email verification is unavailable right now"` (email) or the matching WhatsApp message, and the log says `Email verification could not use SAP: <code> <detail>`; the mail is never sent. Two things were wrong, checked against SAP (`ZFS_R_LASVERIFICATION`, `ZFS_A_OTPREG`, table `ZFS_LAS_WEB_T031`):

1. The action URL had no OData V4 namespace (fixed on this branch, see above).
2. **`app` is `CHAR(5)` in SAP, and the portal sends `"PORTAL"` (6 characters).** `sap_core.register_code` sends `app="PORTAL"`. `ZFS_A_OTPREG.app` and `ZFS_LAS_WEB_T031.app` are both `CHAR(5)`, so SAP can reject the value as too long (or cut it to `PORTA`). `channel` ("EMAIL"/"PHONE", 5), `purpose` (12), `code_hash` (64) and `address` fit. The schema plan itself lists the column as `CHAR 5` with values `PORTAL` / `LAS`, which cannot both hold. **Not changed here:** the value SAP accepts has to come from Rakshit (the behaviour's local code could not be read through ADT). Once agreed, change `app="PORTAL"` in `sap_core.register_code` (and `PORTAL_CONSUMER` if it must match).

If the mail still does not go after SAP accepts the code, the next place is the mail send itself (`las_mail.send`, Gmail SMTP on port 465 with an app password): it logs a failed send and then also answers "unavailable".

## Other possible causes (still open)

1. The binding `ZFS_SB_LASCORE_O4` is not **published** on DS4 client 100. Then every call to the service (the nonce insert too) answers 404.
2. `SAP_BASE_URL` (or the relay's `sapBaseUrl` in `sap-relay-final/config.json`) points at a different system than DS4.
3. The SAP relay (port 3001) was not running. A stopped relay gives connection errors, not 404, but its log showed it stopping whenever the laptop locks.

## Fix applied (branch `fix/login-captcha-sap-404`)

| File | Change |
| --- | --- |
| `backend/portal/services/sap_core.py` | `ACTION_NS = "com.sap.gateway.srvd_a2x.zfs_sd_lascore.v0001."` so every action URL is qualified. |
| `backend/portal/services/sap_core.py` `claim()` | An insert answered 404 now raises `SapError("SAP_SERVICE_NOT_FOUND", ..., 503)` with the URL hint in the log, instead of a bare 404 on the sign-in. Reads are unchanged (`NOT_FOUND` there still means "no such row"). |
| `backend/tests/services/test_sap_core.py`, `test_sap_otp_actions.py` | New test for the 503 mapping; action path assertions now expect the qualified names. Backend suite: 343 pass. |
| `backend/.env.example` | Documents `SAP_BASE_URL=http://localhost:3001` to go through the relay. |

The qualified namespace is taken from how LAS Central calls this system and from SAP's V4 naming; it is **not yet confirmed against the live `$metadata`** of `zfs_sd_lascore`. Confirm before merging (below).

## How to confirm (VPN on, relay running)

1. Open `<base>/sap/opu/odata4/sap/zfs_sb_lascore_o4/srvd_a2x/sap/zfs_sd_lascore/0001/$metadata?sap-client=100` (browser signed in, or through `http://localhost:3001/...`). A 404 here means the binding is not published (cause 1). A 200 shows the namespace in `<Schema Namespace="...">`: it should be `com.sap.gateway.srvd_a2x.zfs_sd_lascore.v0001`.
2. Try one login. If it still fails, the backend log line `SAP_ERROR POST /vendors/login: <code> ... HTTP 404 ...` names the URL SAP rejected.
3. Do not retry a failing login more than once: a SAP 401 can lock the technical user (FS_DEV).

## Questions for Rakshit

1. Is `ZFS_SB_LASCORE_O4` published on DS4 client 100?
2. Is the live namespace `com.sap.gateway.srvd_a2x.zfs_sd_lascore.v0001`?
3. Should the portal backend call SAP directly or through the relay (`SAP_BASE_URL=http://localhost:3001`)?

## Live `$metadata` check (2026-11-30, through the relay, VPN on)

`GET .../zfs_sb_lascore_o4/srvd_a2x/sap/zfs_sd_lascore/0001/$metadata` answered 200:
- Namespace `com.sap.gateway.srvd_a2x.zfs_sd_lascore.v0001` (matches `ACTION_NS`), entity sets `LasEphemeralKey`, `LasVerification`, `LasEvent`, `LasCache`, ... so the binding is published.
- Actions: `RegisterCode` and `Hit` are bound to the collection (called as `Entity/<ns>.Action`); `Verify`, `Consume`, `Discard` are bound to one instance. Parameter names and lengths match the portal; `app` is now `MaxLength 6` (widened in SAP), so the portal sends `"PORTAL"` again (`VERIFICATION_APP`).
- Not visible in `$metadata`: whether instance actions require `If-Match` (the portal now sends `*`).

## "Your Application Was Not Approved" right after sign-up (2026-11-30)

- That screen is shown for portal stage `rejected`. The portal gets the stage from SAP's `PortalStatus` (`sap_customers.stage_for`): `03` is rejected, and **a blank or unknown status is also treated as rejected** ("nothing opens by accident"). No mail is involved: the text "the reason was sent to your email" is the generic wording for that stage, nothing was actually sent.
- Live read of T009 through OData (status and source only, no personal data): the portal sign-up row `CR00000106` (`Source = SELF_SERVICE`) has `PortalStatus` **blank** and `RegisteredAt` **blank**. 29 rows created by the LAS maker (`Source = MAKER`) also have a blank `PortalStatus`.
- Cause: `sap_customers.create` expected SAP to set `PortalStatus = 00` and `RegisteredAt` on create. SAP does not (the BDEF `ZFS_R_LASWEBTP` declares no determination for them and leaves both fields writable), so a new customer reads as rejected on the first login.
- Fix on this branch: the portal sets `PortalStatus = "00"` and `RegisteredAt` itself when it creates the sign-up row (test added; backend suite 344 pass). Rows already created with a blank status (e.g. `CR00000106`) are not repaired by this: sign up again with another email, or set `PortalStatus` to `00` on that row in SAP.
- For SAP (Rakshit): either add a determination on create that sets `PortalStatus = '00'` and `RegisteredAt`, or keep it portal-side. Also decide what a LAS-maker row with a blank `PortalStatus` should mean for the portal login.

## "Invalid email or password" for a user whose email is in the SAP table (2026-11-30)

- The login looks the customer up by `Email` (lower-cased, exact match) in T009 and then compares the password hash. Not found and wrong password give the same message.
- Live read for `om.a+venv4@gmail.com`: no T009 row has that address. The only rows for `om.a+venv4` carry `@fourthsignal.com`. Check the domain you typed against the table.
- Several addresses sit on **two rows**: a migrated customer row (`Source MIGRATED`, `EmailSlot ACTIVE`, holds the password hash) and a LAS-maker row (`Source MAKER`, blank `PortalStatus`, no hash), e.g. `om.a+venv4@fourthsignal.com` has `CR00000076` and `1000000045`. The lookup picked the first row returned, so it could land on the maker row, which has no password: "Invalid email or password".
- Fix on this branch: `sap_customers.by_email` now prefers the row with `EmailSlot = ACTIVE`, then not rejected, then one that has a password hash (test added; suite 345 pass).
- Migrated rows hold the legacy 64-hex SHA-256 hash (supported by `verify_password`); portal sign-ups hold `scrypt$...` (111 characters, fits the CHAR(128) column).
- For SAP: the OData `Email` property does not allow `tolower`/`contains`, so the match is case-sensitive; the portal lower-cases the typed address, so any address stored with capitals will not match.

## Dashboard shows dashes: the loan figures (2026-11-30)

- The customer you sign in with (`CR00000076`, migrated from the old portal) has **no `BusinessPartner`** on its T009 row. LAS's loans are under partner `700000787` (sanction `100143`, customer GOOGLE), which sits on the LAS maker row `1000000045` for the same email. With no partner the portal read no sanctions, drawdowns, receipts or dues, so every figure was empty.
- Fix on this branch: `sap_loans.customer()` takes the partner from another T009 row with the same email when the live row has none (`sap_customers.partner_by_email`, exactly one partner or none). Data fix, if you prefer it in SAP: set `business_partner = 700000787` on `CR00000076`.
- With the partner link live read (read only) returns 5 sanctions, 4 drawdowns, 5 receipts, ~92 dues, 8 transactions for this customer.
- `sap_loans.finance` now also returns `facilities`, `drawdowns`, `summary` and `available`, worked out as LAS's `customer-finance.mjs` does: flow 1200 = interest, 1110/1130/1140/1120 = principal, other flows = fee; flows 1100/1106 (category 10, the disbursement itself) are never dues; due status paid / overdue / due (7 days) / partially_paid / upcoming; outstanding = all principal + interest and fees once due.
- Approximations (to confirm with LAS/SAP): *Available* = sanctioned limit net of utilised and pending drawdowns (LAS uses the collateral's drawing power); *interest and fees charged* = dues whose date has come (LAS reads SAP's posted flows); GST flows are counted as fees; per-receipt allocation lines (T013) are not read (shown as "can't be shown"); flow 1108 (prepayment, "Loan: Repayment (without Int)") counts as a fee like LAS's kindOf does.
