"""The portal's client for LAS Central's agreement API (docs/LAS-AGREEMENT-INTEGRATION.md, section 3).

LAS Central is the system of record for agreements: the portal keeps no copy. Every read (the customer's agreements, the
issued and signed PDFs) and every write (the signed copy, renewal requests) is one HTTP call to Central:

    GET  {base}/customers/{customer_id}/agreements
    GET  {base}/customers/{customer_id}/agreements/{agreement_id}/document          issued PDF (X-Content-SHA256)
    GET  {base}/customers/{customer_id}/agreements/{agreement_id}/signed-document   signed PDF
    POST {base}/agreement-events                                                    portal.agreement.*.v1

base = LAS_CENTRAL_URL (falls back to LAS_API_URL) + /api/integrations/customer-portal/v1, key in X-Integration-Key
(LAS_CENTRAL_INTEGRATION_KEY), mirroring DSA-SSP -> DSA Central. No fallback server: a write must land on exactly one Central.
"""
import json
import logging
import os
from urllib.parse import quote

import requests

log = logging.getLogger(__name__)

API_PREFIX = "/api/integrations/customer-portal/v1"
MAX_PDF_BYTES = 5 * 1024 * 1024


class CentralUnavailable(Exception):
    """Central is not set up, unreachable, timed out or answered 5xx / 401 / 429: nothing was decided, try again later."""


class CentralRefused(Exception):
    """Central answered a definite 4xx. `code` is its machine code (agreement_superseded, agreement_reissued ...)."""

    def __init__(self, status, code, body):
        super().__init__(f"HTTP {status} {code}")
        self.status, self.code, self.body = status, code, body


def _base():
    root = (os.getenv("LAS_CENTRAL_URL") or os.getenv("LAS_API_URL") or "").strip().rstrip("/")
    return f"{root}{API_PREFIX}" if root else ""


def _timeout():
    try:
        return float(os.getenv("LAS_CENTRAL_TIMEOUT_SECONDS") or 20)
    except ValueError:
        return 20.0


def _call(method, path, **kwargs):
    base, key = _base(), (os.getenv("LAS_CENTRAL_INTEGRATION_KEY") or "").strip()
    if not base or not key:
        raise CentralUnavailable("LAS_CENTRAL_URL / LAS_CENTRAL_INTEGRATION_KEY is not set")
    headers = {"X-Integration-Key": key, **kwargs.pop("headers", {})}
    try:
        response = requests.request(method, f"{base}{path}", headers=headers, timeout=_timeout(), **kwargs)
    except requests.RequestException as err:
        raise CentralUnavailable(f"{method} {path}: {type(err).__name__}") from err
    if response.status_code >= 500 or response.status_code in (401, 403, 429):
        raise CentralUnavailable(f"{method} {path}: HTTP {response.status_code}")
    if response.status_code >= 400:
        try:
            body = response.json()
        except ValueError:
            body = {}
        body = body if isinstance(body, dict) else {}
        raise CentralRefused(response.status_code, str(body.get("code") or body.get("error") or "refused"), body)
    return response


def _customer(customer_id):
    return f"/customers/{int(customer_id)}/agreements"


def list_agreements(customer_id):
    """The customer's agreements, newest first ({items: [...], hold_released_until?}). 404 = no agreements yet."""
    try:
        response = _call("GET", _customer(customer_id))
    except CentralRefused as err:
        if err.status == 404:
            return {"items": []}
        raise
    try:
        body = response.json()
    except ValueError as err:
        raise CentralUnavailable("agreements list is not JSON") from err
    if isinstance(body, list):
        body = {"items": body}
    if not isinstance(body, dict) or not isinstance(body.get("items"), list):
        raise CentralUnavailable("agreements list has no items")
    return body


def _pdf(path):
    response = _call("GET", path, stream=True)
    content = response.raw.read(MAX_PDF_BYTES + 1, decode_content=True)
    if len(content) > MAX_PDF_BYTES or not content.startswith(b"%PDF-"):
        raise CentralUnavailable(f"GET {path}: not a PDF within the size limit")
    return content


def issued_document(customer_id, agreement_id):
    return _pdf(f"{_customer(customer_id)}/{quote(str(agreement_id), safe='')}/document")


def signed_document(customer_id, agreement_id):
    return _pdf(f"{_customer(customer_id)}/{quote(str(agreement_id), safe='')}/signed-document")


def post_event(payload_bytes):
    """POST one portal.agreement.*.v1 event (bytes serialised once by the caller, so a retry resends the same bytes).

    Returns Central's JSON body for a 2xx. Raises CentralRefused (definite answer) or CentralUnavailable (try again).
    """
    response = _call("POST", "/agreement-events", data=payload_bytes, headers={"Content-Type": "application/json"})
    try:
        body = response.json()
    except ValueError:
        body = {}
    body = body if isinstance(body, dict) else {}
    if not (body.get("accepted") is True or body.get("ignored")):
        raise CentralUnavailable(f"agreement event not accepted: {json.dumps(body)[:200]}")
    return body
