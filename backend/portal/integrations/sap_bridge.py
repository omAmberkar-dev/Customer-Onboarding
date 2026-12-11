"""SAP Bridge, the portal's side of SAP_CONNECTION_MODE=bridge (a Python port of the registry in LAS's connectors/bridge/sapBridge.mjs,
protocol v1; docs/SAP-CONNECTION-MODES.md in the LAS repo).

The portal backend runs where it cannot reach SAP (App Service). The SAP Bridge desktop app on a teammate's machine, which can (its VPN),
keeps an outbound WebSocket open to /bridge/connect and says who it is (an email). The portal's SAP calls are then sent down that socket
and made from that machine.

Who a call is for: the portal has no per-user bridge (its callers are customers, not LAS users), so a call goes to the machine named by
SAP_BRIDGE_USER if that is set, otherwise to the bridge connected longest (stable, so one flow does not hop machines). Nobody connected:
the call fails as "SAP unreachable" and the customer is asked to try again.

The registry is in memory: it is connection state, not data, and it needs ONE process (gunicorn.conf.py: one worker, many threads). One
connection holds one thread for as long as the desktop app stays connected.

Frames (JSON text): hello {type, email, client, sapReachable} -> welcome {type, v, email}; ping {type, t}; request {type, id, method, url,
headers, bodyB64, timeoutMs} -> response {type, id, status, headers, bodyB64} or error {type, id, code, message}; reject {type, code, message}.
"""
import base64
import json
import logging
import os
import re
import threading
import time
import uuid

log = logging.getLogger(__name__)

PROTOCOL_VERSION = 1
BRIDGE_PATH = "/bridge/connect"
STATUS_PATH = "/bridge/status"
MAX_FRAME_BYTES = 64 * 1024 * 1024
REPLACED_CLOSE_CODE = 4000   # sent to a connection that a newer one for the same email replaced
PING_INTERVAL_S = 20
HELLO_TIMEOUT_S = 15
TIMEOUT_GRACE_S = 5          # the machine enforces the call's timeout itself; this covers the round trip

_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def normalize_email(email):
    return email.strip().lower() if isinstance(email, str) else ""


class BridgeError(Exception):
    """The bridge could not carry a call. `code` is machine readable; `message` says what to do (for the log, never for a customer)."""
    code = "bridge_error"

    def __init__(self, message, code=None):
        super().__init__(message)
        self.message = message
        if code:
            self.code = code


class BridgeNotConnected(BridgeError):
    code = "bridge_not_connected"

    def __init__(self, message="Connect your machine in SAP Bridge to use SAP from this app."):
        super().__init__(message)


class NoBridgeConnected(BridgeNotConnected):
    code = "no_bridge_connected"

    def __init__(self):
        super().__init__("Nobody is connected in SAP Bridge, so the portal cannot reach SAP right now.")


class BridgeDisconnected(BridgeError):
    code = "bridge_disconnected"


class BridgeTimeout(BridgeError):
    code = "bridge_timeout"


class BridgeRemoteError(BridgeError):
    """The desktop app could not perform the call (host_not_allowed, sap_unreachable, timeout, ...)."""


class _Call:
    def __init__(self):
        self.event = threading.Event()
        self.result = None
        self.error = None

    def finish(self, result=None, error=None):
        if not self.event.is_set():
            self.result, self.error = result, error
            self.event.set()


class _Connection:
    def __init__(self, email, ws):
        self.email, self.ws = email, ws
        self.since = time.monotonic()    # for "connected longest"
        self.lock = threading.Lock()     # one writer on the socket at a time
        self.pending = {}                # call id -> _Call
        self.alive = True

    def send(self, text):
        with self.lock:
            self.ws.send(text)

    def fail_all(self, error):
        calls, self.pending = list(self.pending.values()), {}
        for call in calls:
            call.finish(error=error)


class BridgeRegistry:
    def __init__(self, *, ping_interval=PING_INTERVAL_S, hello_timeout=HELLO_TIMEOUT_S, timeout_grace=TIMEOUT_GRACE_S):
        self._connections = {}
        self._guard = threading.Lock()
        self.ping_interval, self.hello_timeout, self.timeout_grace = ping_interval, hello_timeout, timeout_grace

    # ---- who is connected -------------------------------------------------------------------------------------------------------
    def is_connected(self, email):
        with self._guard:
            return normalize_email(email) in self._connections

    def connected_emails(self):
        with self._guard:
            return sorted(self._connections)

    def longest_connected(self):
        with self._guard:
            if not self._connections:
                return ""
            return min(self._connections.values(), key=lambda conn: conn.since).email

    def target(self):
        """The email whose machine makes the next call: SAP_BRIDGE_USER if set, else the one connected longest."""
        pinned = normalize_email(os.getenv("SAP_BRIDGE_USER") or "")
        if pinned:
            return pinned
        email = self.longest_connected()
        if not email:
            raise NoBridgeConnected()
        return email

    # ---- the socket (runs on the request thread of /bridge/connect until the desktop app leaves) -------------------------------
    def serve(self, ws):
        from simple_websocket import ConnectionClosed
        conn = None
        try:
            first = ws.receive(timeout=self.hello_timeout)
            hello = _parse_hello(first)
            if not hello:
                self._reject(ws, "bad_hello", "Expected a hello frame with a valid email.")
                return
            conn = _Connection(hello["email"], ws)
            with self._guard:
                previous = self._connections.get(conn.email)
                self._connections[conn.email] = conn
            if previous:
                previous.fail_all(BridgeDisconnected("Replaced by a newer connection."))
                try:
                    previous.ws.close(REPLACED_CLOSE_CODE, "replaced")
                except Exception:  # noqa: BLE001 - it may be gone already
                    pass
            conn.send(json.dumps({"type": "welcome", "v": PROTOCOL_VERSION, "email": conn.email}))
            log.info("SAP_BRIDGE_CONNECTED a machine joined (%d connected)", len(self.connected_emails()))
            while True:
                data = ws.receive(timeout=self.ping_interval)
                if data is None:  # quiet: keep the line warm (proxies drop idle sockets)
                    conn.send(json.dumps({"type": "ping", "t": int(time.time() * 1000)}))
                    continue
                if isinstance(data, str):
                    self._dispatch(conn, data)
        except ConnectionClosed:
            pass
        except Exception:  # noqa: BLE001 - never let one socket's failure escape into the server
            log.exception("SAP_BRIDGE_SOCKET_FAILED")
        finally:
            if conn:
                with self._guard:
                    if self._connections.get(conn.email) is conn:
                        del self._connections[conn.email]
                conn.fail_all(BridgeDisconnected("The SAP Bridge connection closed."))
                log.info("SAP_BRIDGE_DISCONNECTED a machine left (%d connected)", len(self.connected_emails()))

    @staticmethod
    def _reject(ws, code, message):
        try:
            ws.send(json.dumps({"type": "reject", "code": code, "message": message}))
            ws.close(1008)
        except Exception:  # noqa: BLE001
            pass

    @staticmethod
    def _dispatch(conn, raw):
        try:
            frame = json.loads(raw)
        except ValueError:
            return
        if not isinstance(frame, dict):
            return
        call = conn.pending.get(str(frame.get("id") or ""))
        if call is None:  # a pong, or a late answer to a call already given up on
            return
        if frame.get("type") == "response":
            headers = {str(k): str(v) for k, v in (frame.get("headers") or {}).items()} if isinstance(frame.get("headers"), dict) else {}
            try:
                status = int(frame.get("status"))
            except (TypeError, ValueError):
                status = 502
            try:
                body = base64.b64decode(frame.get("bodyB64") or "")
            except ValueError:
                body = b""
            call.finish(result=(status, headers, body))
        elif frame.get("type") == "error":
            call.finish(error=BridgeRemoteError(str(frame.get("message") or ""), str(frame.get("code") or "internal")))

    # ---- sending SAP calls ------------------------------------------------------------------------------------------------------
    def request(self, email, method, url, headers=None, body=None, timeout_s=30):
        """One HTTP call made from the machine connected as `email`: (status, headers, body bytes). Raises a BridgeError."""
        with self._guard:
            conn = self._connections.get(normalize_email(email))
        if conn is None:
            raise BridgeNotConnected()
        call_id, call = str(uuid.uuid4()), _Call()
        conn.pending[call_id] = call
        frame = json.dumps({"type": "request", "id": call_id, "method": method.upper(), "url": url, "headers": headers or {},
                            "bodyB64": base64.b64encode(body or b"").decode("ascii"), "timeoutMs": int(timeout_s * 1000)})
        try:
            try:
                conn.send(frame)
            except Exception as err:  # noqa: BLE001 - a closed socket
                raise BridgeDisconnected("The SAP Bridge connection closed.") from err
            if not call.event.wait(timeout_s + self.timeout_grace):
                raise BridgeTimeout("The machine did not answer in time.")
            if call.error:
                raise call.error
            return call.result
        finally:
            conn.pending.pop(call_id, None)


def _parse_hello(raw):
    try:
        hello = json.loads(raw) if isinstance(raw, str) else None
    except ValueError:
        return None
    if not isinstance(hello, dict):
        return None
    email = normalize_email(hello.get("email"))
    if hello.get("type") != "hello" or not _EMAIL_RE.match(email):
        return None
    return {"email": email, "client": str(hello.get("client") or ""), "sapReachable": bool(hello.get("sapReachable"))}


registry = BridgeRegistry()


def install(app):
    """Adds the WebSocket /bridge/connect and GET /bridge/status?email= to the app. Only in bridge mode (create_app)."""
    from flask import jsonify, request
    from flask_sock import Sock

    app.config.setdefault("SOCK_SERVER_OPTIONS", {"max_message_size": MAX_FRAME_BYTES, "ping_interval": None})
    sock = Sock(app)

    @sock.route(BRIDGE_PATH)
    def connect(ws):
        registry.serve(ws)

    @app.get(STATUS_PATH)
    def status():
        """The chip's poll: only a yes or no, never who is connected."""
        email = request.args.get("email") or request.headers.get("X-Bridge-User") or ""
        response = jsonify({"connected": registry.is_connected(email)})
        response.headers["Cache-Control"] = "no-store"
        return response
