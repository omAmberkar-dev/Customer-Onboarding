"""The shared SAP tables (portal/services/sap_core.py), against a scripted fake of sap_client. Names are provisional (contract only)."""
import pytest

from portal.integrations import sap_client
from portal.services import sap_core


class Fake:
    def __init__(self):
        self.calls, self.rows, self.fail = [], [], {}

    def request(self, service, method, path="", **kwargs):
        self.calls.append((method, path, kwargs))
        if (method, path) in self.fail:
            raise self.fail[(method, path)]
        if method == "GET" and path.startswith("LasEventCursor"):
            return {sap_core.P_CURSOR["last_seq_no"]: getattr(self, "cursor", 0)}, 'W/"1"'
        return {}, None

    def query(self, service, entity_set, **kwargs):
        self.calls.append(("QUERY", entity_set, kwargs))
        return self.rows, None


@pytest.fixture
def fake(monkeypatch):
    f = Fake()
    monkeypatch.setattr(sap_client, "request", f.request)
    monkeypatch.setattr(sap_client, "query", f.query)
    return f


def test_a_repeated_audit_with_a_source_key_counts_as_done(fake):
    fake.fail[("POST", "LasEvent")] = sap_client.SapError("DUPLICATE_KEY", "again", 409)
    sap_core.audit("CUSTOMER", "CR1", "signed_up", source_key="CUSTOMER|CR1|0|signed_up")
    with pytest.raises(sap_client.SapError):
        sap_core.audit("CUSTOMER", "CR1", "signed_up")  # no key: a duplicate is a real error


def test_claim_is_true_once_and_false_on_a_replay(fake):
    assert sap_core.claim("CAPTCHA_NONCE", "n1", ttl_seconds=300) is True
    fake.fail[("POST", "LasEphemeralKey")] = sap_client.SapError("DUPLICATE_KEY", "taken", 409)
    assert sap_core.claim("CAPTCHA_NONCE", "n1", ttl_seconds=300) is False


def test_claim_answers_503_not_404_when_the_service_is_not_there(fake):
    fake.fail[("POST", "LasEphemeralKey")] = sap_client.SapError("NOT_FOUND", "Not found.", 404, "HTTP 404 no service")
    with pytest.raises(sap_client.SapError) as caught:
        sap_core.claim("CAPTCHA_NONCE", "n2", ttl_seconds=300)
    assert caught.value.code == "SAP_SERVICE_NOT_FOUND" and caught.value.status == 503
    assert caught.value.message == sap_client.UNAVAILABLE_MESSAGE
    assert "LasEphemeralKey" in caught.value.detail and "HTTP 404 no service" in caught.value.detail


def test_poll_rereads_a_window_drops_repeats_and_moves_the_cursor_after_the_batch(fake):
    fake.cursor = 100
    seq, key = sap_core.P_EVENT["seq_no"], sap_core.P_EVENT["source_key"]
    fake.rows = [{seq: "90", key: "old"}, {seq: "101", key: "a"}, {seq: "102", key: "a"}, {seq: "103", key: "b"}]
    handled = []
    assert sap_core.poll(handled.append) == 2
    assert [row[key] for row in handled] == ["a", "b"]
    query = next(c for c in fake.calls if c[0] == "QUERY")[2]
    assert query["filter"] == f"{sap_core.P_EVENT['target_app']} eq 'PORTAL' and {seq} gt 50" and query["orderby"] == f"{seq} asc"
    patch = next(c for c in fake.calls if c[0] == "PATCH")
    assert patch[2]["json"] == {sap_core.P_CURSOR["last_seq_no"]: 103} and patch[2]["etag"] == 'W/"1"'


def test_a_failing_handler_leaves_the_cursor_where_it_was(fake):
    fake.cursor = 5
    fake.rows = [{sap_core.P_EVENT["seq_no"]: "6", sap_core.P_EVENT["source_key"]: "a"}]

    def boom(row):
        raise RuntimeError("handler failed")

    with pytest.raises(RuntimeError):
        sap_core.poll(boom)
    assert not any(c[0] in ("PATCH", "POST") for c in fake.calls)


def test_an_expired_cache_row_is_a_miss(monkeypatch, fake):
    payload, expires = sap_core.P_CACHE["payload"], sap_core.P_CACHE["expires_at"]
    monkeypatch.setattr(sap_client, "request", lambda *a, **k: ({payload: '{"x": 1}', expires: "2000-01-01T00:00:00Z"}, None))
    assert sap_core.cache_get("WS:CR1") is None
    monkeypatch.setattr(sap_client, "request", lambda *a, **k: ({payload: '{"x": 1}', expires: "2999-01-01T00:00:00Z"}, None))
    assert sap_core.cache_get("WS:CR1") == {"x": 1}


def test_an_audit_row_never_carries_the_keys_sap_assigns(fake):
    sap_core.audit("CUSTOMER", "CR1", "support_request_sent", actor_user="a@b.co", round_no=2, remark="hi")
    body = next(c for c in fake.calls if c[0] == "POST")[2]["json"]
    names = sap_core.P_EVENT
    assert names["event_uuid"] not in body and names["seq_no"] not in body and names["at"] not in body
    assert body[names["obj_type"]] == "CUSTOMER" and body[names["round"]] == 2 and names["source_key"] not in body
