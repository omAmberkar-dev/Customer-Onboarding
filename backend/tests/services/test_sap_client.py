"""The SAP OData client's rules (portal/integrations/sap_client.py): CSRF, If-Match, 412 -> STALE_VERSION, never retry a 401.
No network: the requests session is replaced by a scripted fake."""
import pytest

from portal.integrations import sap_client


class FakeResponse:
    def __init__(self, status=200, body=None, headers=None, text=""):
        self.status_code, self._body, self.headers, self.url = status, body, headers or {}, "https://sap.test/svc/"
        self.text = text or ("" if body is None else str(body))
        self.content = b"" if body is None and not text else b"x"

    def json(self):
        if self._body is None:
            raise ValueError("no json")
        return self._body


class FakeSession:
    """Answers in order; records every call."""
    def __init__(self, answers):
        self.answers, self.calls = list(answers), []

    def get(self, url, **kwargs):
        return self.request("GET", url, **kwargs)

    def request(self, method, url, **kwargs):
        self.calls.append((method, url, kwargs))
        return self.answers.pop(0)

    def close(self):
        pass


@pytest.fixture(autouse=True)
def sap_env(monkeypatch):
    monkeypatch.setenv("SAP_BASE_URL", "https://sap.test")
    monkeypatch.setenv("SAP_CLIENT", "100")
    monkeypatch.setenv("SAP_USER", "tech")
    monkeypatch.setenv("SAP_PASSWORD", "not-a-real-password")
    monkeypatch.setenv("SAP_CONNECTION_MODE", "direct")  # these tests fake the requests session; the road is tested in test_sap_transport.py
    sap_client.reset()
    yield
    sap_client.reset()


def use(answers):
    sap_client._connection("x")  # creates this thread's state
    session = FakeSession(answers)
    sap_client._local.state["session"] = session
    return session


def test_storage_is_off_unless_switched_on(monkeypatch):
    monkeypatch.delenv("SAP_STORAGE", raising=False)
    assert sap_client.storage_enabled() is False
    monkeypatch.setenv("SAP_STORAGE", "on")
    assert sap_client.storage_enabled() is True


def test_literals_and_keys_are_escaped():
    assert sap_client.odata_string("O'Neil") == "'O''Neil'"
    assert sap_client.key_predicate(EntityType="CUSTOMER", RoundNo=2) == "(EntityType='CUSTOMER',RoundNo=2)"


def test_a_read_sends_the_client_and_no_csrf():
    session = use([FakeResponse(200, {"value": [{"Email": "a@b.c"}], "@odata.count": 1})])
    rows, total = sap_client.query("ZFS_SD_LASWEB", "LasWebTP", filter="Email eq 'a@b.c'", top=1, count=True)
    assert rows == [{"Email": "a@b.c"}] and total == 1
    method, url, kwargs = session.calls[0]
    assert method == "GET" and url.endswith("/ZFS_SD_LASWEB/0001/LasWebTP")
    assert kwargs["params"]["sap-client"] == "100" and kwargs["params"]["$top"] == 1
    assert "x-csrf-token" not in kwargs["headers"]


def test_a_write_fetches_the_token_once_and_sends_if_match():
    session = use([FakeResponse(200, {}, {"x-csrf-token": "T1"}), FakeResponse(200, {"Pan": "ABCDE1234F"}, {"ETag": 'W/"2"'})])
    body, etag = sap_client.patch("ZFS_SD_LASWEB", "LasWebTP(RequestID='CR1')", {"Pan": "ABCDE1234F"}, 'W/"1"')
    assert etag == 'W/"2"' and body["Pan"] == "ABCDE1234F"
    fetch, write = session.calls
    assert fetch[2]["headers"]["x-csrf-token"] == "Fetch"
    assert write[2]["headers"]["x-csrf-token"] == "T1" and write[2]["headers"]["If-Match"] == 'W/"1"'


def test_a_stale_csrf_token_is_refetched_once():
    session = use([
        FakeResponse(200, {}, {"x-csrf-token": "T1"}),
        FakeResponse(403, None, {"x-csrf-token": "Required"}, text="CSRF token validation failed"),
        FakeResponse(200, {}, {"x-csrf-token": "T2"}),
        FakeResponse(201, {"CommId": "1"}),
    ])
    body, _ = sap_client.post("ZFS_SD_LASCOMM", "LasComm", {"Subject": "x"})
    assert body == {"CommId": "1"} and not session.answers
    assert session.calls[-1][2]["headers"]["x-csrf-token"] == "T2"


def test_412_becomes_stale_version_409():
    use([FakeResponse(200, {}, {"x-csrf-token": "T"}), FakeResponse(412, {"error": {"code": "X", "message": "etag"}})])
    with pytest.raises(sap_client.SapError) as caught:
        sap_client.patch("S", "E(K='1')", {}, 'W/"1"')
    assert caught.value.code == "STALE_VERSION" and caught.value.status == 409


def test_a_401_is_never_retried():
    session = use([FakeResponse(401, None, text="Unauthorized"), FakeResponse(200, {"value": []})])
    with pytest.raises(sap_client.SapAuthError):
        sap_client.get("S", "E")
    assert len(session.calls) == 1 and len(session.answers) == 1


def test_after_a_401_every_later_call_is_blocked_without_touching_sap(caplog):
    session = use([FakeResponse(401, None), FakeResponse(200, {"value": []})])
    with pytest.raises(sap_client.SapAuthError):
        sap_client.get("S", "E")
    for _ in range(3):
        with pytest.raises(sap_client.SapAuthError):
            sap_client.get("S", "E")
    assert len(session.calls) == 1
    assert sum("SAP_AUTH_LATCHED" in record.message for record in caplog.records) == 1


def test_a_401_while_fetching_the_token_is_not_retried_either():
    session = use([FakeResponse(401, None), FakeResponse(200, {}, {"x-csrf-token": "T"})])
    with pytest.raises(sap_client.SapAuthError):
        sap_client.post("S", "E", {})
    assert len(session.calls) == 1


def test_known_codes_keep_their_http_status():
    use([FakeResponse(409, {"error": {"code": "DUPLICATE_KEY", "message": "again"}})])
    with pytest.raises(sap_client.SapError) as caught:
        sap_client.get("S", "E")
    assert (caught.value.code, caught.value.status) == ("DUPLICATE_KEY", 409)


def test_an_update_without_an_etag_is_refused_before_any_call():
    session = use([])
    with pytest.raises(ValueError):
        sap_client.patch("S", "E(K='1')", {}, None)
    assert session.calls == []


def test_the_secret_never_reaches_an_error():
    use([FakeResponse(500, None, text="boom")])
    with pytest.raises(sap_client.SapError) as caught:
        sap_client.get("S", "E")
    assert "not-a-real-password" not in repr(caught.value.detail) + caught.value.message


def test_missing_settings_are_a_503(monkeypatch):
    monkeypatch.delenv("SAP_PASSWORD")
    with pytest.raises(sap_client.SapError) as caught:
        sap_client.get("S", "E")
    assert caught.value.status == 503 and caught.value.code == "SAP_NOT_CONFIGURED"


def test_tls_is_verified_unless_switched_off_and_the_binding_builds_the_url(monkeypatch):
    session = use([FakeResponse(200, {"value": []}), FakeResponse(200, {"value": []})])
    sap_client.get("zfs_sd_lasweb", "LasWebTP", binding="zfs_sb_lasweb_o4_api")
    url, kwargs = session.calls[0][1], session.calls[0][2]
    assert url == "https://sap.test/sap/opu/odata4/sap/zfs_sb_lasweb_o4_api/srvd_a2x/sap/zfs_sd_lasweb/0001/LasWebTP"
    assert kwargs["verify"] is True
    monkeypatch.setenv("SAP_VERIFY_SSL", "false")
    sap_client.get("zfs_sd_lasweb", "LasWebTP", binding="zfs_sb_lasweb_o4_api")
    assert session.calls[1][2]["verify"] is False


def test_a_code_at_the_start_of_the_message_text_is_recognised():
    use([FakeResponse(409, {"error": {"code": "ZFS/001", "message": "UNANSWERED_ITEMS 2"}})])
    with pytest.raises(sap_client.SapError) as caught:
        sap_client.get("S", "E")
    assert (caught.value.code, caught.value.status) == ("UNANSWERED_ITEMS", 409)
    use([FakeResponse(400, {"error": {"code": "ZFS/002", "message": "INVALID_TRANSITION 00>05"}})])
    with pytest.raises(sap_client.SapError) as caught:
        sap_client.get("S", "E")
    assert (caught.value.code, caught.value.status) == ("INVALID_TRANSITION", 409)


def test_a_known_code_anywhere_in_the_message_is_recognised():
    use([FakeResponse(400, {"error": {"code": "ZFS/009", "message": "Action RegisterCode failed: RESEND_TOO_SOON (wait 60 s)"}})])
    with pytest.raises(sap_client.SapError) as caught:
        sap_client.get("S", "E")
    assert (caught.value.code, caught.value.status) == ("RESEND_TOO_SOON", 429)
    use([FakeResponse(400, {"error": {"code": "ZFS/010", "message": "Something else entirely"}})])
    with pytest.raises(sap_client.SapError) as caught:
        sap_client.get("S", "E")
    assert caught.value.code == "ZFS/010"          # no known code in the text: SAP's own code stays
