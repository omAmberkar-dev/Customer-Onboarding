"""How the portal backend reaches SAP: one setting, three roads (the portal's copy of LAS's SapConnector design).

    SAP_CONNECTION_MODE=direct   backend --https--> SAP                                   (backend inside SAP's network, or on the VPN)
    SAP_CONNECTION_MODE=relay    backend --http---> sap-relay.exe (same machine) --VPN--> SAP     (SAP_RELAY_URL, default http://localhost:3001)
    SAP_CONNECTION_MODE=bridge   backend --WebSocket (opened by the laptop)--> SAP Bridge app --VPN--> SAP     (portal/integrations/sap_bridge.py)

Every SAP call is Frontend -> Backend -> (this module) -> SAP. The browser never talks to SAP, the relay or the bridge and never holds an SAP
credential. sap_client.py stays the client (sessions, CSRF, OData errors, the 401 latch); it only asks `send()` to carry one request.

SAP_BASE_URL is the real SAP address in every mode (in relay mode only its path and query are used: the relay adds the host). Unset
SAP_CONNECTION_MODE means direct, so a deployment that points SAP_BASE_URL at the relay keeps working; an unknown value stops start-up.
"""
import os
from urllib.parse import urlsplit

import requests

MODES = ("direct", "relay", "bridge")
DEFAULT_RELAY_URL = "http://localhost:3001"


class TransportError(Exception):
    """The request never completed (no answer from SAP). Plays the part of requests.RequestException for the relay-less roads."""


class ConnectionModeError(Exception):
    pass


def connection_mode(env=None):
    env = os.environ if env is None else env
    mode = (env.get("SAP_CONNECTION_MODE") or "").strip().lower()
    if not mode:
        return "direct"
    if mode not in MODES:
        raise ConnectionModeError(f'SAP_CONNECTION_MODE="{env.get("SAP_CONNECTION_MODE")}" is not a connection mode. Use one of: {" | ".join(MODES)}.')
    return mode


def relay_url(env=None):
    env = os.environ if env is None else env
    url = (env.get("SAP_RELAY_URL") or "").strip().rstrip("/")
    if not url:
        return DEFAULT_RELAY_URL
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.netloc or parts.path:
        raise ConnectionModeError(f'SAP_RELAY_URL must be an http(s) origin such as {DEFAULT_RELAY_URL} (got "{url}").')
    return url


def assert_connection_mode(env=None):
    """Start-up check: the mode (raises on an unknown one or a bad SAP_RELAY_URL, so it fails at start-up, not on the first call)."""
    mode = connection_mode(env)
    if mode == "relay":
        relay_url(env)
    return mode


def describe():
    """What a status screen may show: the mode only, never a host, user or password."""
    return {"mode": connection_mode()}


def send(session, method, url, *, auth, headers, params, json, timeout, verify):
    """One request to SAP by the configured road. Returns a response with status_code / headers / content / text / url / json().
    Raises requests.RequestException (direct, relay) or TransportError (bridge) when the request never completed."""
    mode = connection_mode()
    if mode == "bridge":
        return _send_bridge(session, method, url, auth=auth, headers=headers, params=params, json=json, timeout=timeout)
    if mode == "relay":
        target = urlsplit(url)
        url = relay_url() + target.path + (f"?{target.query}" if target.query else "")
    return session.request(method, url, params=params, json=json, auth=auth, headers=headers, timeout=timeout, verify=verify)


# ---- bridge -------------------------------------------------------------------------------------------------------------------------

class BridgeResponse:
    """The bridge's answer shaped like requests.Response, for the parts sap_client reads."""

    def __init__(self, status, headers, content, url):
        self.status_code, self.content, self.url = status, content, url
        self.headers = requests.structures.CaseInsensitiveDict(headers)
        self.text = content.decode("utf-8", errors="replace")

    def json(self):
        import json as _json
        return _json.loads(self.text)


def _cookie_header(session):
    jar = getattr(session, "cookies", None)
    return "; ".join(f"{name}={value}" for name, value in jar.get_dict().items()) if jar is not None else ""


def _keep_cookies(session, set_cookie):
    """The bridge hands back Set-Cookie lines newline-joined; keep each name=value so SAP's CSRF token stays tied to its session."""
    from http.cookies import SimpleCookie
    jar = getattr(session, "cookies", None)
    if jar is None or not set_cookie:
        return
    for line in str(set_cookie).split("\n"):
        if line.strip():
            parsed = SimpleCookie()
            try:
                parsed.load(line)
            except Exception:  # noqa: BLE001 - one odd cookie must not fail the call
                continue
            for name, morsel in parsed.items():
                jar.set(name, morsel.value)


def _send_bridge(session, method, url, *, auth, headers, params, json, timeout):
    import json as _json
    from portal.integrations import sap_bridge

    prepared = requests.Request(method, url, params=params, auth=auth, headers=headers or {}, json=json).prepare()
    out_headers = {name.lower(): value for name, value in prepared.headers.items()}
    cookie = _cookie_header(session)
    if cookie:
        out_headers["cookie"] = cookie
    body = prepared.body
    if isinstance(body, str):
        body = body.encode("utf-8")
    try:
        status, answer, content = sap_bridge.registry.request(sap_bridge.registry.target(), method, prepared.url, out_headers, body, timeout)
    except sap_bridge.BridgeError as err:
        raise TransportError(f"{err.code}: {err.message}") from err
    lowered = {name.lower(): value for name, value in answer.items()}
    _keep_cookies(session, lowered.get("set-cookie"))
    return BridgeResponse(status, lowered, content, prepared.url)
