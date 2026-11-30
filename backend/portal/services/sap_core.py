"""The shared SAP tables the portal uses instead of its own stores (SAP-SCHEMA-PLAN §4, §17.3, §17.4): event history T030, verification
codes T031, ephemeral keys T032, the cache T088 and the event cursor T089. Service ZFS_SD_LASCORE.

Written to the contract proposed to LASCC-Re-Architecture (2026-11-26), BEFORE the SAP side exists: every entity, action and field name
below is provisional and lives in the constants at the top, so the final names are a one-place change. Tested with mocks only.

Nothing is kept in process memory. The caller's only state is the SAP row.
"""
import json
import logging
from datetime import datetime, timedelta, timezone

from portal.integrations import sap_client

log = logging.getLogger(__name__)

SERVICE = "zfs_sd_lascore"
BINDING = "zfs_sb_lascore_o4"  # verified by SAP 2026-11-27 (binding ZFS_SB_LASCORE_O4)

EVENTS = "LasEvent"                 # T030
VERIFICATIONS = "LasVerification"   # T031
EPHEMERAL = "LasEphemeralKey"       # T032
CACHE = "LasCache"                  # T088
CURSOR = "LasEventCursor"           # T089

# SAP property names, per entity: portal key -> SAP property. Entity sets, services and bindings are verified (SAP, 2026-11-27); the generated
# views expose the table fields in snake_case (verified on T047/T050), so these are the plan's column names. Not yet read from $metadata:
# the Hit / RegisterCode action parameters. T030 and T089..T088 properties are read from the DDIC tables (SAP, 2026-11-27). Fix them HERE only.
P_EVENT = {"event_uuid": "event_uuid", "seq_no": "seq_no", "source_key": "source_key", "target_app": "target_app", "obj_type": "obj_type",
           "obj_key": "obj_key", "seq": "obj_seq", "action": "action", "actor_role": "actor_role", "actor_user": "actor_user",
           "round": "round_no", "status_before": "status_before", "status_after": "status_after", "at": "event_at", "remark": "remark",
           "before_json": "before_json", "after_json": "after_json",
           # T030 has no event_type or payload_json (SAP, 2026-11-27): the event type IS the action (customer.submitted), the payload is after_json.
           "event_type": "action", "payload_json": "after_json"}
P_CURSOR = {"consumer": "consumer", "last_seq_no": "last_seq_no"}
# Bound-action name prefix: the OData V4 namespace of service ZFS_SD_LASCORE. The action is called as <EntitySet>/<namespace>.<Action>, the form
# LAS Central uses for every static or bound action of this system (e.g. TreasuryFlow/com.sap.gateway.srvd_a2x.zfs_sd_trmflowpost.v0001.PostFlows).
# Without it SAP does not find the action (404). Action and parameter names are checked in SAP's CDS (ZFS_A_EPHHIT / ZFS_A_EPHHITRES); this prefix
# itself is not yet confirmed against the live $metadata.
ACTION_NS = "com.sap.gateway.srvd_a2x.zfs_sd_lascore.v0001."
P_EPHEMERAL = {"key_type": "key_type", "key_value": "key_value", "counter": "counter", "expires_at": "expires_at", "digest": "digest", "payload":
               "payload", "created_at": "created_at", "retry_after": "retry_after_seconds", "window_seconds": "window_seconds",
               "limit": "limit", "count": "counter", "allowed": "allowed", "window_start": "window_start"}
P_VERIFICATION = {"verification_id": "verification_id", "app": "app", "channel": "channel", "address": "address", "purpose": "purpose", "subject_ref":
                  "subject_ref", "code_hash": "code_hash", "expires_at": "expires_at", "verified": "verified", "verified_at":
                  "verified_at", "consumed_at": "consumed_at", "superseded_at": "superseded_at", "attempts": "attempts"}
P_CACHE = {"cache_key": "cache_key", "cache_scope": "cache_scope", "payload": "payload", "created_at": "created_at", "expires_at": "expires_at"}

PORTAL_CONSUMER = "PORTAL"
# T031 / ZFS_A_OTPREG `app` is CHAR(5): "PORTAL" (6) does not fit. GUESS ("PRTL"), not agreed with SAP: confirm the value the RegisterCode
# behaviour accepts (SAP-SCHEMA-PLAN §4.2 lists PORTAL / LAS) and change it here only.
VERIFICATION_APP = "PRTL"
# LasVerification has an ETag (behaviour: etag master local_last_changed_at), and SAP wants If-Match on a call to one of its instance actions
# (Verify / Consume / Discard). "*": SAP locks the row and applies the rule atomically itself, so no version has been read here to send.
# GUESS from RAP's rule (a missing If-Match answers 428); not seen live.
INSTANCE_ACTION_ETAG = "*"
SEQ_OVERLAP = 50  # SeqNos from a number range can commit out of order: re-read a window and drop repeats by SourceKey


def _now():
    return datetime.now(timezone.utc)


def _iso(moment):
    return moment.strftime("%Y-%m-%dT%H:%M:%SZ")


def _out(names, **values):
    """Portal keys -> a request body with SAP property names."""
    return {names[key]: value for key, value in values.items()}


def _in(names, row, key, default=None):
    """One value from a SAP row, by portal key."""
    return row.get(names[key], default)


def _call(method, path, **kwargs):
    return sap_client.request(SERVICE, method, path, binding=BINDING, **kwargs)


# ---- T030 event history ---------------------------------------------------------------------------------------------------------

def audit(obj_type, obj_key, action, *, actor_role="customer", actor_user=None, round_no=None, status_before=None, status_after=None,
          remark=None, before=None, after=None, source_key=None, target_app=None):
    """Append one history row (create-only). `source_key` makes a repeat harmless: a DUPLICATE_KEY answer counts as done. Values for
    bank and ID fields go in as field names only, by the caller's choice (portal rule). `target_app` ("LAS"/"PORTAL") makes it an event."""
    # T030 is create-only. SAP assigns event_uuid, seq_no and obj_seq itself (they are read-only: never sent), and fills source_key, event_at and
    # target_app ('LAS') when blank (SAP, 2026-11-27). SAP writes the workflow events itself inside its actions; this is only for what the portal does.
    body = _out(
        P_EVENT, obj_type=obj_type, obj_key=str(obj_key), action=action, actor_role=actor_role,
        actor_user=actor_user or "", round=round_no or 0, status_before=status_before or "", status_after=status_after or "",
        remark=remark or "", before_json=json.dumps(before, default=str) if before is not None else "",
        after_json=json.dumps(after, default=str) if after is not None else "")
    if source_key:
        body[P_EVENT["source_key"]] = source_key
    if target_app:
        body[P_EVENT["target_app"]] = target_app
    try:
        _call("POST", EVENTS, json=body)
    except sap_client.SapError as err:
        if err.code == "DUPLICATE_KEY" and source_key:
            return
        raise


def _object_filter(obj_type, obj_key):
    return (f"{P_EVENT['obj_type']} eq {sap_client.odata_string(obj_type)} and "
            f"{P_EVENT['obj_key']} eq {sap_client.odata_string(obj_key)}")


def history(obj_type, obj_key, *, top=100, skip=0):
    """The history of one object, oldest first (T030 filtered by object, ordered by Seq)."""
    rows, _ = sap_client.query(SERVICE, EVENTS, binding=BINDING, top=top, skip=skip, orderby=f"{P_EVENT['seq']} asc",
                               filter=_object_filter(obj_type, obj_key))
    return rows


def last_with_action(obj_type, obj_key, action):
    """The newest row of one action (e.g. the latest key_individuals_saved), or None."""
    rows, _ = sap_client.query(SERVICE, EVENTS, binding=BINDING, top=1, orderby=f"{P_EVENT['seq']} desc",
                               filter=f"{_object_filter(obj_type, obj_key)} and {P_EVENT['action']} eq {sap_client.odata_string(action)}")
    return rows[0] if rows else None


# ---- T089 cursor and the consumer ------------------------------------------------------------------------------------------------

def _cursor(consumer):
    try:
        body, etag = _call("GET", sap_client.entity_path(CURSOR, **{P_CURSOR["consumer"]: consumer}))
    except sap_client.SapError as err:
        if err.code == "NOT_FOUND":
            return 0, None
        raise
    return int(_in(P_CURSOR, body, "last_seq_no") or 0), etag


def _save_cursor(consumer, last_seq, etag):
    if etag is None:
        _call("POST", CURSOR, json=_out(P_CURSOR, consumer=consumer, last_seq_no=last_seq))
    else:
        _call("PATCH", sap_client.entity_path(CURSOR, **{P_CURSOR["consumer"]: consumer}), json=_out(P_CURSOR, last_seq_no=last_seq), etag=etag)


def poll(handler, *, consumer=PORTAL_CONSUMER, page=100, max_pages=20):
    """Hand every new event for this app to `handler(row)`, at least once. Re-reads SeqNo gt LastSeqNo-50 each time and drops repeats by
    SourceKey inside the run; the cursor moves only after a page is handled, so `handler` must be idempotent. Returns how many were handled."""
    seq_name, key_name = P_EVENT["seq_no"], P_EVENT["source_key"]
    last, etag = _cursor(consumer)
    handled, seen = 0, set()
    for _ in range(max_pages):
        rows, _ = sap_client.query(
            SERVICE, EVENTS, binding=BINDING, top=page, orderby=f"{seq_name} asc",
            filter=f"{P_EVENT['target_app']} eq {sap_client.odata_string(consumer)} and {seq_name} gt {max(last - SEQ_OVERLAP, 0)}")
        fresh, new_last = [], last
        for row in rows:
            seq = int(row.get(seq_name) or 0)
            if seq <= last:
                continue
            new_last = max(new_last, seq)
            if row.get(key_name) in seen:
                continue  # a repeat of an event already handled in this run
            seen.add(row.get(key_name))
            fresh.append(row)
        if new_last == last:
            break
        for row in fresh:
            handler(row)
            handled += 1
        last = new_last
        _save_cursor(consumer, last, etag)
        _, etag = _cursor(consumer)  # the new ETag for the next page
        if len(rows) < page:
            break
    return handled


# ---- T032 ephemeral keys ---------------------------------------------------------------------------------------------------------

def _ekey(key_type, key_value):
    return {P_EPHEMERAL["key_type"]: key_type, P_EPHEMERAL["key_value"]: key_value[:128]}


def claim(key_type, key_value, *, ttl_seconds, digest="", payload=""):
    """Insert-on-unique-key: True when this call took the key (first use), False when it was already taken (a replay). Captcha nonces,
    OTP proofs, idempotency keys and event ids use this."""
    body = {**_ekey(key_type, key_value), **_out(P_EPHEMERAL, counter=1, expires_at=_iso(_now() + timedelta(seconds=ttl_seconds)),
                                                 digest=digest, payload=payload, created_at=_iso(_now()))}
    try:
        _call("POST", EPHEMERAL, json=body)
    except sap_client.SapError as err:
        if err.code == "DUPLICATE_KEY":
            return False
        if err.code == "NOT_FOUND":
            # An insert answered 404: the service or entity set is not there (not published, wrong binding or version, or the relay /
            # base URL points at another system). It is not a missing row, so the customer must not see a bare 404 on the sign-in:
            # answer as SAP being unavailable, and keep the real cause for the log (errors.py logs err.detail).
            raise sap_client.SapError("SAP_SERVICE_NOT_FOUND", sap_client.UNAVAILABLE_MESSAGE, 503,
                                      f"POST {EPHEMERAL} answered 404: check the service URL (SAP_BASE_URL / SAP_SERVICE_URL_*) and "
                                      f"that the service is published. {err.detail or ''}".strip()) from err
        raise
    return True


def hit(key_type, key_value, *, window_seconds, maximum):
    """Count one try in a window, atomically in SAP (static action Hit): {"count", "blocked", "retry_after"}. At most `maximum` tries are
    allowed in the window; the one after is `blocked` (SAP saves over-limit hits too and answers allowed = blank, not an error)."""
    body, _ = _call("POST", f"{EPHEMERAL}/{ACTION_NS}Hit",
                    json={**_ekey(key_type, key_value), **_out(P_EPHEMERAL, window_seconds=window_seconds, limit=maximum)})
    allowed = str(_in(P_EPHEMERAL, body, "allowed") or "").strip().upper() in ("X", "TRUE")
    return {"count": int(_in(P_EPHEMERAL, body, "count") or 0), "blocked": not allowed, "retry_after": int(_in(P_EPHEMERAL, body, "retry_after") or 0)}


def blocked(key_type, key_value, *, maximum, window_seconds):
    """Seconds still to wait for a key that is over `maximum` tries (read only, nothing is counted), else 0. The wait runs to the row's
    expires_at; without one it is estimated from window_start and `window_seconds`."""
    try:
        body, _ = _call("GET", sap_client.entity_path(EPHEMERAL, **_ekey(key_type, key_value)))
    except sap_client.SapError as err:
        if err.code == "NOT_FOUND":
            return 0
        raise
    if int(_in(P_EPHEMERAL, body, "count") or 0) <= maximum:
        return 0
    now = _iso(_now())
    expires = _in(P_EPHEMERAL, body, "expires_at")
    if expires:
        if str(expires) <= now:
            return 0
        return max(1, int((datetime.strptime(str(expires)[:19], "%Y-%m-%dT%H:%M:%S") - datetime.strptime(now[:19], "%Y-%m-%dT%H:%M:%S")).total_seconds()))
    return window_seconds


def clear(key_type, key_value):
    """Forget a counter (a successful login clears its failures)."""
    path = sap_client.entity_path(EPHEMERAL, **_ekey(key_type, key_value))
    try:
        _, etag = _call("GET", path)
        _call("DELETE", path, etag=etag or "*")
    except sap_client.SapError as err:
        if err.code != "NOT_FOUND":
            raise


# ---- T031 verification codes (the portal computes the HMAC; SAP never sees the code or the secret) -------------------------------

def _instance(verification_id):
    return sap_client.entity_path(VERIFICATIONS, **{P_VERIFICATION["verification_id"]: str(verification_id)})


def register_code(channel, address, purpose, code_hash, *, subject_ref="", ttl_seconds=None):
    """Start a verification (static action RegisterCode): returns the VerificationId. SAP lower-cases the address, applies the 60 s resend wait
    and the 5-an-hour limit atomically (SapError OTP_RATE_LIMITED 429; BUSY_TRY_AGAIN 503; INVALID_INPUT 422) and gives the code 600 s of life
    (`ttl_seconds` is only kept for callers' signature). Send the message only AFTER this succeeds; if sending fails call discard()."""
    try:
        body, _ = _call("POST", f"{VERIFICATIONS}/{ACTION_NS}RegisterCode", json=_out(
            P_VERIFICATION, app=VERIFICATION_APP, channel=channel, address=address.strip(), purpose=purpose, subject_ref=subject_ref, code_hash=code_hash))
    except sap_client.SapError as err:
        if err.code in ("RESEND_TOO_SOON", "HOURLY_LIMIT"):
            raise sap_client.SapError("OTP_RATE_LIMITED", err.message, 429, err.detail) from err
        raise
    return _in(P_VERIFICATION, body, "verification_id")


# Verify's `status` -> the SapError the callers already handle (a wrong code is a normal answer in SAP, not an HTTP error)
_VERIFY_REFUSALS = {"MISMATCH": ("OTP_INVALID", 422), "ATTEMPTS_EXCEEDED": ("OTP_LOCKED", 429), "EXPIRED": ("OTP_EXPIRED", 410),
                    "SUPERSEDED": ("OTP_SUPERSEDED", 409), "CONSUMED": ("OTP_ALREADY_USED", 409)}
_CONSUME_REFUSALS = {"CONSUMED": ("OTP_ALREADY_USED", 409), "NOT_VERIFIED": ("OTP_NOT_VERIFIED", 409), "EXPIRED": ("OTP_EXPIRED", 410),
                     "SUPERSEDED": ("OTP_SUPERSEDED", 409)}


def _refuse(table, status, detail):
    code, http = table.get(status, ("SAP_BAD_RESPONSE", 502))
    raise sap_client.SapError(code, "That code could not be used.", http, detail)


def verify(verification_id, code_hash):
    """Check a code (instance action Verify; SAP counts the attempt atomically and only compares hashes). True on OK (or ALREADY_VERIFIED);
    otherwise SapError OTP_INVALID / OTP_LOCKED / OTP_EXPIRED / OTP_SUPERSEDED / OTP_ALREADY_USED. The caller checks purpose and subject_ref."""
    body, _ = _call("POST", f"{_instance(verification_id)}/{ACTION_NS}Verify", json=_out(P_VERIFICATION, code_hash=code_hash), etag=INSTANCE_ACTION_ETAG)
    status = str((body or {}).get("status") or "").upper()
    if status in ("OK", "ALREADY_VERIFIED"):
        return True
    _refuse(_VERIFY_REFUSALS, status, f"Verify answered {status!r}, attempts_left={(body or {}).get('attempts_left')}")


def consume(verification_id, subject_ref=""):
    """Use a verified code once (instance action Consume, no parameters). Returns True on OK; otherwise SapError OTP_ALREADY_USED /
    OTP_NOT_VERIFIED / OTP_EXPIRED / OTP_SUPERSEDED. The caller checks purpose, channel and address first."""
    body, _ = _call("POST", f"{_instance(verification_id)}/{ACTION_NS}Consume", json={}, etag=INSTANCE_ACTION_ETAG)
    status = str((body or {}).get("status") or "").upper()
    if status == "OK":
        return True
    _refuse(_CONSUME_REFUSALS, status, f"Consume answered {status!r}")


def discard(verification_id):
    """Drop a code whose message could not be sent (instance action Discard deletes the row; a second call is a 404)."""
    _call("POST", f"{_instance(verification_id)}/{ACTION_NS}Discard", json={}, etag=INSTANCE_ACTION_ETAG)


def row(verification_id):
    """One verification row as {purpose, subject_ref, channel, address, verified, consumed, superseded, attempts, expires_at}, or None."""
    select = ",".join(P_VERIFICATION[k] for k in ("purpose", "subject_ref", "channel", "address", "verified_at", "expires_at", "consumed_at",
                                                  "superseded_at", "attempts"))
    try:
        body, _ = _call("GET", _instance(verification_id), params={"$select": select})
    except sap_client.SapError as err:
        if err.code == "NOT_FOUND":
            return None
        raise
    return {"purpose": _in(P_VERIFICATION, body, "purpose") or "", "subject_ref": _in(P_VERIFICATION, body, "subject_ref") or "",
            "channel": _in(P_VERIFICATION, body, "channel") or "", "address": _in(P_VERIFICATION, body, "address") or "",
            "verified": bool(_in(P_VERIFICATION, body, "verified_at")), "consumed": bool(_in(P_VERIFICATION, body, "consumed_at")),
            "superseded": bool(_in(P_VERIFICATION, body, "superseded_at")), "attempts": int(_in(P_VERIFICATION, body, "attempts") or 0),
            "expires_at": _in(P_VERIFICATION, body, "expires_at")}


def status(verification_id):
    """{"verified", "consumed", "superseded", "expires_at"} for the unauthenticated status poll, or None when unknown."""
    found = row(verification_id)
    return None if found is None else {key: found[key] for key in ("verified", "consumed", "superseded", "expires_at")}


# ---- T088 cache (holds no source-of-truth data; a read past ExpiresAt is a miss) -------------------------------------------------

def _ckey(key):
    return {P_CACHE["cache_key"]: key}


def cache_get(key):
    """The cached JSON for a key, or None when absent or expired."""
    try:
        body, _ = _call("GET", sap_client.entity_path(CACHE, **_ckey(key)))
    except sap_client.SapError as err:
        if err.code == "NOT_FOUND":
            return None
        raise
    expires = _in(P_CACHE, body, "expires_at")
    if expires and expires <= _iso(_now()):
        return None
    try:
        return json.loads(_in(P_CACHE, body, "payload") or "null")
    except ValueError:
        return None


def cache_put(key, scope, payload, ttl_seconds):
    """Upsert one cache row (PATCH when it exists, POST when it does not). A failure to cache is logged, never raised: it is only a cache."""
    row = _out(P_CACHE, cache_scope=scope, payload=json.dumps(payload, default=str), created_at=_iso(_now()),
               expires_at=_iso(_now() + timedelta(seconds=ttl_seconds)))
    path = sap_client.entity_path(CACHE, **_ckey(key))
    try:
        try:
            _, etag = _call("GET", path)
            _call("PATCH", path, json=row, etag=etag or "*")
        except sap_client.SapError as err:
            if err.code != "NOT_FOUND":
                raise
            _call("POST", CACHE, json={**_ckey(key), **row})
    except sap_client.SapError as err:
        log.warning("CACHE_WRITE_FAILED %s: %s", key, err.code)


def cache_drop(key):
    """Remove one cache row (an event invalidates what it changed)."""
    path = sap_client.entity_path(CACHE, **_ckey(key))
    try:
        _, etag = _call("GET", path)
        _call("DELETE", path, etag=etag or "*")
    except sap_client.SapError as err:
        if err.code != "NOT_FOUND":
            log.warning("CACHE_DROP_FAILED %s: %s", key, err.code)
