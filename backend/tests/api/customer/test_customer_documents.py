"""The customer's KYC documents held by LAS in SAP DMS (customer_documents.py), read from a stand-in for LAS's customer portal
documents API. The key goes in X-Portal-Key and never to the browser, the portal id is always the signed-in customer's,
nothing is asked of LAS before onboarding is approved, files stream through (inline only for PDF / PNG / JPEG), only the
fields the screen needs are passed on, and LAS's failures reach the customer only as plain words."""
import json
import sqlite3
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

import pytest

import app as portal
from portal.core import auth
from portal.api.customer import customer_documents
from portal.core import sqlite_db

KEY = "test-documents-key"
PDF = b"%PDF-1.4\n" + b"x" * 150_000 + b"\n%%EOF"
DOCS = {
    "84": [
        {"id": "10000004001", "docType": "D01", "typeLabel": "PAN card", "fileName": "pan.pdf", "mimeType": "application/pdf",
         "size": len(PDF), "version": "00", "uploadedOn": "2026-11-02", "changedOn": "", "heldBy": "LAS", "createdBy": "las_maker1"},
        {"id": "10000004009", "docType": "D06", "typeLabel": "Other supporting documents", "fileName": "notes.html",
         "mimeType": "text/html", "size": 18, "version": "01", "uploadedOn": "2026-11-02", "changedOn": "2026-11-03"},
        {"id": "../journey", "docType": "D06"},  # never passed on: not a DMS number
    ],
}
FILES = {("84", "10000004001"): ("application/pdf", PDF, "pan.pdf"), ("84", "10000004009"): ("text/html", b"<script>1</script>", "notes.html")}


class FakeLas(BaseHTTPRequestHandler):
    calls = []
    answer = None  # (status, content_type, body) overriding the default reply

    def do_GET(self):  # noqa: N802 - http.server's name
        url = urlparse(self.path)
        query = parse_qs(url.query)
        FakeLas.calls.append({"path": url.path, "query": query, "key": self.headers.get("X-Portal-Key")})
        if self.headers.get("X-Portal-Key") != KEY:
            return self._send(401, "application/json", json.dumps({"error": "Invalid or missing X-Portal-Key."}).encode())
        if FakeLas.answer:
            return self._send(*FakeLas.answer)
        portal_id = query.get("portalId", [""])[0]
        if url.path == "/api/customer-portal/kyc-documents":
            return self._send(200, "application/json", json.dumps({"onboarded": True, "documents": DOCS.get(portal_id, [])}).encode())
        if url.path == "/api/customer-portal/kyc-documents/content":
            found = FILES.get((portal_id, query.get("docNumber", [""])[0]))
            if found:
                mime, body, name = found
                kind = "inline" if query.get("disposition", [""])[0] == "inline" and mime == "application/pdf" else "attachment"
                served = mime if kind == "inline" else "application/octet-stream"
                return self._send(200, served, body, {"Content-Disposition": f'{kind}; filename="{name}"'})
        return self._send(404, "application/json", json.dumps({"error": "Document not found."}).encode())

    def _send(self, status, content_type, body, headers=None):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        for name, value in (headers or {}).items():
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


@pytest.fixture(scope="module")
def las():
    server = ThreadingHTTPServer(("127.0.0.1", 0), FakeLas)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_address[1]}"
    server.shutdown()


@pytest.fixture
def client(tmp_path, monkeypatch, las):
    path = tmp_path / "documents.db"
    db = sqlite3.connect(path)
    db.executescript("""
        CREATE TABLE vendor (vendor_id INTEGER PRIMARY KEY, email TEXT, status TEXT, submission_round INTEGER);
        INSERT INTO vendor VALUES (84, 'c@x.test', 'active', 1), (85, 'd@x.test', 'Pending', 1), (86, 'e@x.test', 'active', 1);
    """)
    db.close()
    monkeypatch.setattr(auth, "get_connection", lambda: sqlite_db.Connection(path))
    monkeypatch.setenv("LAS_API_URL", las + "/")
    # The .env's fallback LAS would be called for real when the stand-in answers 404 (a document it does not hold): only the stand-in.
    monkeypatch.setenv("LAS_API_URL_FALLBACK", "")
    monkeypatch.setenv("PORTAL_JOURNEY_KEY", KEY)
    FakeLas.calls.clear()
    FakeLas.answer = None
    return portal.app.test_client()


def signed_in(vendor_id):
    return {"Authorization": f"Bearer {auth.issue_token(vendor_id, 'c@x.test')}"}


def test_sign_in_is_required(client):
    assert client.get("/vendors/me/las-documents").status_code == 401
    assert client.get("/vendors/me/las-documents/10000004001/content").status_code == 401
    assert FakeLas.calls == []


def test_the_list_is_the_signed_in_customers_with_only_the_screens_fields(client):
    r = client.get("/vendors/me/las-documents?portalId=86", headers=signed_in(84))
    assert r.status_code == 200
    body = r.get_json()
    assert body["onboarded"] is True and body["stage"] == "active"
    assert [d["id"] for d in body["documents"]] == ["10000004001", "10000004009"]
    assert body["documents"][0] == {"id": "10000004001", "docType": "D01", "typeLabel": "PAN card", "fileName": "pan.pdf",
                                    "mimeType": "application/pdf", "size": len(PDF), "version": "00", "uploadedOn": "2026-11-02",
                                    "changedOn": "", "heldBy": "LAS"}
    text = r.get_data(as_text=True)
    assert "las_maker1" not in text and KEY not in text
    assert FakeLas.calls == [{"path": "/api/customer-portal/kyc-documents", "query": {"portalId": ["84"]}, "key": KEY}]


def test_before_onboarding_is_approved_nothing_is_asked(client):
    r = client.get("/vendors/me/las-documents", headers=signed_in(85))
    assert r.status_code == 200 and r.get_json() == {"onboarded": False, "documents": [], "stage": "maker_review"}
    assert client.get("/vendors/me/las-documents/10000004001/content", headers=signed_in(85)).status_code == 403
    assert FakeLas.calls == []


def test_a_pdf_streams_through_inline(client):
    r = client.get("/vendors/me/las-documents/10000004001/content", headers=signed_in(84))
    assert r.status_code == 200 and r.mimetype == "application/pdf"
    assert r.headers["Content-Disposition"] == 'inline; filename="pan.pdf"'
    assert r.headers["Cache-Control"] == "private, no-store" and r.headers["X-Content-Type-Options"] == "nosniff"
    assert r.get_data() == PDF
    assert FakeLas.calls[-1]["query"] == {"portalId": ["84"], "docNumber": ["10000004001"], "disposition": ["inline"]}


def test_download_and_unsafe_types_are_attachments(client):
    r = client.get("/vendors/me/las-documents/10000004001/content?disposition=attachment", headers=signed_in(84))
    assert r.status_code == 200 and r.headers["Content-Disposition"] == 'attachment; filename="pan.pdf"'
    assert r.mimetype == "application/octet-stream" and r.get_data() == PDF
    r = client.get("/vendors/me/las-documents/10000004009/content", headers=signed_in(84))
    assert r.status_code == 200 and r.mimetype == "application/octet-stream"
    assert r.headers["Content-Disposition"].startswith("attachment;")
    assert r.get_data() == b"<script>1</script>"


@pytest.mark.parametrize("doc_id", ["10000004001", "99999"])
def test_another_customers_or_a_missing_document_is_not_found(client, doc_id):
    # Portal 84's PAN: 86 asking for it is refused by LAS, which checks it against 86's own requests.
    r = client.get(f"/vendors/me/las-documents/{doc_id}/content?portalId=84", headers=signed_in(86))
    assert r.status_code == 404 and r.get_json() == {"error": customer_documents.NOT_FOUND}
    assert FakeLas.calls[-1]["query"]["portalId"] == ["86"]


@pytest.mark.parametrize("doc_id", ["abc", "1" * 26, "..%2Fjourney"])
def test_a_malformed_id_never_reaches_las(client, doc_id):
    assert client.get(f"/vendors/me/las-documents/{doc_id}/content", headers=signed_in(84)).status_code == 404
    assert FakeLas.calls == []


@pytest.mark.parametrize("setup", ["wrong_key", "no_url", "las_down", "las_failed", "not_json"])
def test_failures_reach_the_customer_in_plain_words(client, monkeypatch, setup):
    if setup == "wrong_key":
        monkeypatch.setenv("PORTAL_JOURNEY_KEY", "something-else")
    elif setup == "no_url":
        monkeypatch.delenv("LAS_API_URL")
    elif setup == "las_down":
        monkeypatch.setenv("LAS_API_URL", "http://127.0.0.1:9")
    elif setup == "las_failed":
        FakeLas.answer = (503, "application/json", json.dumps({"error": "SAP said: ZFS_LAS_WEB_T017 dump"}).encode())
    else:
        FakeLas.answer = (200, "text/html", b"<html>login</html>")
    r = client.get("/vendors/me/las-documents", headers=signed_in(84))
    assert r.status_code == 503 and r.get_json() == {"error": customer_documents.UNAVAILABLE}
    if setup != "not_json":  # a 200 file is streamed as LAS names it; only a refusal is a failure
        r = client.get("/vendors/me/las-documents/10000004001/content", headers=signed_in(84))
        assert r.status_code == 503 and r.get_json() == {"error": customer_documents.UNAVAILABLE}
