"""OTP and rate-limit actions (SAP, 2026-11-27): RegisterCode / Verify / Consume / Discard on LasVerification, Hit on LasEphemeralKey, and the
checks sap_verification does itself because SAP only compares hashes. sap_client is replaced by a scripted fake."""
import pytest

from portal.integrations import sap_client
from portal.services import sap_core, sap_verification

V = sap_core.P_VERIFICATION
E = sap_core.P_EPHEMERAL
VID = "11111111-2222-3333-4444-555555555555"


class Actions:
    def __init__(self, monkeypatch):
        self.calls, self.answers = [], {}
        monkeypatch.setattr(sap_client, "request", self.request)

    def request(self, service, method, path="", **kwargs):
        self.calls.append((method, path, kwargs.get("json")))
        self.etags = getattr(self, "etags", []) + [kwargs.get("etag")]
        for marker, answer in self.answers.items():
            if marker in path:
                if isinstance(answer, Exception):
                    raise answer
                return answer, None
        return {}, None


@pytest.fixture
def actions(monkeypatch):
    return Actions(monkeypatch)


def test_hit_is_a_static_action_with_limit_and_blocks_the_try_after_it(actions):
    actions.answers["Hit"] = {E["count"]: 3, E["allowed"]: "X", E["retry_after"]: 0}
    assert sap_core.hit("RATE", "support:CR1", window_seconds=3600, maximum=3) == {"count": 3, "blocked": False, "retry_after": 0}
    method, path, body = actions.calls[0]
    assert (method, path) == ("POST", "LasEphemeralKey/com.sap.gateway.srvd_a2x.zfs_sd_lascore.v0001.Hit")
    assert body == {E["key_type"]: "RATE", E["key_value"]: "support:CR1", E["window_seconds"]: 3600, E["limit"]: 3}
    actions.answers["Hit"] = {E["count"]: 4, E["allowed"]: "", E["retry_after"]: 120}   # over the limit is an answer, not an error
    assert sap_core.hit("RATE", "support:CR1", window_seconds=3600, maximum=3) == {"count": 4, "blocked": True, "retry_after": 120}


def test_blocked_reads_the_row_and_counts_nothing(actions):
    actions.answers["LasEphemeralKey"] = {E["count"]: 4, E["expires_at"]: "2999-01-01T00:00:00Z"}
    assert sap_core.blocked("LOGIN_FAIL", "k", maximum=4, window_seconds=900) == 0       # at the limit is still allowed
    assert actions.calls[0][0] == "GET" and all(call[0] == "GET" for call in actions.calls)
    actions.answers["LasEphemeralKey"] = {E["count"]: 5, E["expires_at"]: "2999-01-01T00:00:00Z"}
    assert sap_core.blocked("LOGIN_FAIL", "k", maximum=4, window_seconds=900) > 0
    actions.answers["LasEphemeralKey"] = {E["count"]: 5, E["expires_at"]: "2000-01-01T00:00:00Z"}   # the window is over
    assert sap_core.blocked("LOGIN_FAIL", "k", maximum=4, window_seconds=900) == 0
    actions.answers["LasEphemeralKey"] = {E["count"]: 5}                                  # no expiry known: wait the whole window
    assert sap_core.blocked("LOGIN_FAIL", "k", maximum=4, window_seconds=900) == 900


def test_register_code_is_static_and_sap_s_text_refusals_become_otp_rate_limited(actions):
    actions.answers["RegisterCode"] = {V["verification_id"]: VID}
    assert sap_core.register_code("PHONE", " +919876543210 ", "SIGNUP_PHONE", "h" * 64) == VID
    method, path, body = actions.calls[0]
    assert (method, path) == ("POST", "LasVerification/com.sap.gateway.srvd_a2x.zfs_sd_lascore.v0001.RegisterCode")
    assert body == {V["app"]: sap_core.VERIFICATION_APP, V["channel"]: "PHONE", V["address"]: "+919876543210", V["purpose"]: "SIGNUP_PHONE",
                    V["subject_ref"]: "", V["code_hash"]: "h" * 64}
    for text in ("RESEND_TOO_SOON", "HOURLY_LIMIT"):
        actions.answers["RegisterCode"] = sap_client.SapError(text, "x", 429)
        with pytest.raises(sap_client.SapError) as caught:
            sap_core.register_code("EMAIL", "A@B.co", "SIGNUP_EMAIL", "h")
        assert caught.value.code == "OTP_RATE_LIMITED" and caught.value.status == 429


@pytest.mark.parametrize("status,code,http", [("MISMATCH", "OTP_INVALID", 422), ("ATTEMPTS_EXCEEDED", "OTP_LOCKED", 429), ("EXPIRED", "OTP_EXPIRED", 410),
                                              ("SUPERSEDED", "OTP_SUPERSEDED", 409), ("CONSUMED", "OTP_ALREADY_USED", 409)])
def test_a_wrong_code_is_a_normal_answer_in_sap_and_an_error_here(actions, status, code, http):
    actions.answers["Verify"] = {"status": status, "attempts_left": 2}
    with pytest.raises(sap_client.SapError) as caught:
        sap_core.verify(VID, "h")
    assert (caught.value.code, caught.value.status) == (code, http)
    assert actions.calls[0][1] == f"LasVerification({V['verification_id']}='{VID}')/{sap_core.ACTION_NS}Verify"


def test_ok_and_already_verified_are_success(actions):
    for status in ("OK", "ALREADY_VERIFIED"):
        actions.answers["Verify"] = {"status": status}
        assert sap_core.verify("v", "h") is True


def test_consume_and_discard_are_instance_actions_without_parameters(actions):
    actions.answers["Consume"] = {"status": "OK"}
    assert sap_core.consume("v") is True
    actions.answers["Consume"] = {"status": "NOT_VERIFIED"}
    with pytest.raises(sap_client.SapError) as caught:
        sap_core.consume("v")
    assert caught.value.code == "OTP_NOT_VERIFIED"
    sap_core.discard("v")
    key = f"LasVerification({V['verification_id']}='v')"
    assert [c[1] for c in actions.calls] == [f"{key}/{sap_core.ACTION_NS}Consume", f"{key}/{sap_core.ACTION_NS}Consume", f"{key}/{sap_core.ACTION_NS}Discard"]
    assert all(c[2] == {} for c in actions.calls)
    assert actions.etags == ["*", "*", "*"]   # instance actions of an ETag entity carry If-Match


# ---- sap_verification: SAP only compares hashes, so purpose, channel and address are checked here -----------------------------------

def record(**changes):
    return {"purpose": "SIGNUP_PHONE", "subject_ref": "", "channel": "PHONE", "address": "+919876543210", "verified": True, "consumed": False,
            "superseded": False, "attempts": 1, "expires_at": "2999-01-01T00:00:00Z", **changes}


def test_a_code_made_for_another_purpose_is_not_found_and_sap_is_never_asked_to_verify(monkeypatch):
    monkeypatch.setattr(sap_core, "row", lambda i: record(purpose="AGREEMENT"))
    monkeypatch.setattr(sap_core, "verify", lambda *a: pytest.fail("verify must not be called"))
    assert sap_verification.check("v", "SIGNUP_PHONE", "123456") == "not_found"


def test_the_status_words_map_from_sap_refusals(monkeypatch):
    monkeypatch.setattr(sap_core, "row", lambda i: record(verified=False))
    for code, word in (("OTP_INVALID", "wrong"), ("OTP_LOCKED", "locked"), ("OTP_EXPIRED", "expired"), ("OTP_SUPERSEDED", "superseded"),
                       ("OTP_ALREADY_USED", "already_used")):
        def refuse(*args, code=code):
            raise sap_client.SapError(code, "x", 422)
        monkeypatch.setattr(sap_core, "verify", refuse)
        assert sap_verification.check("v", "SIGNUP_PHONE", "123456") == word
    monkeypatch.setattr(sap_core, "verify", lambda *a: True)
    assert sap_verification.check("v", "SIGNUP_PHONE", "123456") == "verified"


def test_consume_checks_channel_and_address_first_then_uses_the_code_once(monkeypatch):
    used = []
    monkeypatch.setattr(sap_core, "consume", lambda i, *a: used.append(i) or True)
    monkeypatch.setattr(sap_core, "row", lambda i: record())
    assert sap_verification.consume("v", "PHONE", "+919876543210") is True and used == ["v"]
    assert sap_verification.consume("v", "EMAIL", "+919876543210") is False          # wrong channel
    assert sap_verification.consume("v", "PHONE", "+910000000000") is False          # another number
    for changes in ({"verified": False}, {"consumed": True}, {"superseded": True}):
        monkeypatch.setattr(sap_core, "row", lambda i, c=changes: record(**c))
        assert sap_verification.consume("v", "PHONE", "+919876543210") is False
    assert used == ["v"]                                                             # SAP was asked exactly once
