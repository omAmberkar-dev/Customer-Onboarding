"""The road to SAP (portal/integrations/sap_transport.py): mode choice, the relay's address, the bridge's round trip. No network."""
import base64
import json
import threading

import pytest

from portal.integrations import sap_bridge, sap_transport


def test_unset_mode_is_direct_and_an_unknown_one_is_refused():
    assert sap_transport.connection_mode({}) == "direct"
    assert sap_transport.connection_mode({"SAP_CONNECTION_MODE": " Bridge "}) == "bridge"
    with pytest.raises(sap_transport.ConnectionModeError):
        sap_transport.assert_connection_mode({"SAP_CONNECTION_MODE": "tunnel"})
    with pytest.raises(sap_transport.ConnectionModeError):
        sap_transport.assert_connection_mode({"SAP_CONNECTION_MODE": "relay", "SAP_RELAY_URL": "localhost:3001/x"})


def test_relay_keeps_sap_path_and_query_and_swaps_the_host(monkeypatch):
    monkeypatch.setenv("SAP_CONNECTION_MODE", "relay")
    monkeypatch.setenv("SAP_RELAY_URL", "http://relay:3001/")

    class Session:
        def request(self, method, url, **kwargs):
            return method, url
    answer = sap_transport.send(Session(), "GET", "https://sap.test:44300/sap/x?a=1", auth=None, headers={}, params=None, json=None, timeout=1, verify=True)
    assert answer == ("GET", "http://relay:3001/sap/x?a=1")


class FakeSocket:
    """A desktop app's end of the line: answers every request frame with `status`."""
    def __init__(self, registry, status=200):
        self.registry, self.status = registry, status

    def send(self, text):
        frame = json.loads(text)
        if frame.get("type") == "request":
            reply = {"type": "response", "id": frame["id"], "status": self.status, "headers": {"set-cookie": "s=1; Path=/"},
                     "bodyB64": base64.b64encode(b'{"ok": true}').decode()}
            threading.Timer(0, self.registry._dispatch, (self.conn, json.dumps(reply))).start()


def test_bridge_round_trip_and_no_machine_means_unreachable(monkeypatch):
    monkeypatch.setenv("SAP_CONNECTION_MODE", "bridge")
    monkeypatch.delenv("SAP_BRIDGE_USER", raising=False)
    registry = sap_bridge.BridgeRegistry()
    monkeypatch.setattr(sap_bridge, "registry", registry)

    class Session:
        cookies = __import__("requests").cookies.RequestsCookieJar()

    with pytest.raises(sap_transport.TransportError, match="no_bridge_connected"):
        sap_transport.send(Session(), "GET", "https://sap.test/x", auth=("u", "p"), headers={}, params={"sap-client": "100"}, json=None, timeout=2, verify=True)

    ws = FakeSocket(registry)
    ws.conn = sap_bridge._Connection("a@b.co", ws)
    registry._connections["a@b.co"] = ws.conn
    session = Session()
    answer = sap_transport.send(session, "GET", "https://sap.test/x", auth=("u", "p"), headers={}, params={"sap-client": "100"}, json=None, timeout=2, verify=True)
    assert answer.status_code == 200 and answer.json() == {"ok": True}
    assert session.cookies.get_dict() == {"s": "1"}
