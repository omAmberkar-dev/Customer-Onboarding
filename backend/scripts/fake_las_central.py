"""A stand-in for LAS Central's agreement API, for trying the signing flow locally (docs/LAS-AGREEMENT-INTEGRATION.md).

It holds agreements in memory, serves them to the portal (section 3), checks the signed copy the way Central must, and
pushes the HMAC-signed las.agreement.sent.v1 notice to the portal (section 2).

    # terminal 1 (port 3019; same key / secret values as the portal's .env)
    set LAS_CENTRAL_INTEGRATION_KEY=dev-key & set LAS_CALLBACK_SECRET=dev-secret
    python scripts/fake_las_central.py serve

    # portal .env: LAS_CENTRAL_URL=http://127.0.0.1:3019, LAS_CENTRAL_INTEGRATION_KEY=dev-key, LAS_CALLBACK_SECRET=dev-secret

    # issue an agreement to portal customer 7 (its vendor.status must be 'approved'), signatory mobile 9876543210
    python scripts/fake_las_central.py issue 7 --mobile 9876543210 --portal http://127.0.0.1:5000
    # re-issue the same agreement (e.g. corrected mobile), or issue a new version
    python scripts/fake_las_central.py issue 7 --mobile 9876500000 --reissue

Not for production: no persistence, no auth beyond the shared key.
"""
import argparse
import base64
import binascii
import hashlib
import hmac
import io
import json
import os
import sys
import threading
import uuid
from datetime import date, datetime, timezone

import requests
from flask import Flask, Response, jsonify, request
from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas

PREFIX = "/api/integrations/customer-portal/v1"
PORT = int(os.getenv("FAKE_CENTRAL_PORT") or 3019)
STATE_FILE = os.path.join(os.path.dirname(__file__), ".fake_las_central.json")
BLOCK = {"page": 1, "x": 340, "y": 110, "width": 200, "height": 70}
EVIDENCE_KEYS = {"issued_sha256", "signed_sha256", "signer_name", "signer_designation", "signer_mobile_masked", "otp_channel",
                 "otp_verified_at", "otp_proof_id", "signature_method", "details_confirmed_at", "signed_at", "ip", "user_agent",
                 "signature_block_applied"}

app = Flask(__name__)
_lock = threading.Lock()
agreements = {}  # customer_id (str) -> [agreement dict, newest first]; PDFs kept as base64
ledger = {}      # event_id -> digest of key-sorted JSON
used_proofs = set()


def _now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def _pdf(reference, version, mobile):
    buffer = io.BytesIO()
    page = canvas.Canvas(buffer, pagesize=A4)
    page.setFont("Helvetica-Bold", 16)
    page.drawString(72, 770, "LOAN AGAINST SECURITIES - CUSTOMER AGREEMENT")
    page.setFont("Helvetica", 10)
    for i, line in enumerate([f"Reference {reference}, version {version}, issued {date.today().isoformat()}",
                              "This is a sample agreement issued by the fake LAS Central for local testing.",
                              f"Authorised signatory mobile on file: {mobile}"]):
        page.drawString(72, 740 - i * 16, line)
    page.setStrokeColorRGB(0.6, 0.6, 0.6)
    page.rect(BLOCK["x"], BLOCK["y"], BLOCK["width"], BLOCK["height"])  # the reserved customer signature area
    page.drawString(BLOCK["x"], BLOCK["y"] - 14, "Customer signature")
    page.save()
    return buffer.getvalue()


def _public(item):
    return {k: v for k, v in item.items() if not k.startswith("_")}


def _key_ok():
    expected = os.getenv("LAS_CENTRAL_INTEGRATION_KEY", "")
    return expected and hmac.compare_digest(request.headers.get("X-Integration-Key", "").encode(), expected.encode())


@app.before_request
def _auth():
    if request.path.startswith(PREFIX) and not _key_ok():
        return jsonify({"code": "unauthorised"}), 401
    return None


def _find(customer_id, agreement_id):
    return next((a for a in agreements.get(str(customer_id), []) if a["agreement_id"] == agreement_id), None)


@app.get(f"{PREFIX}/customers/<customer_id>/agreements")
def list_agreements(customer_id):
    return jsonify({"items": [_public(a) for a in agreements.get(str(customer_id), [])]})


@app.get(f"{PREFIX}/customers/<customer_id>/agreements/<agreement_id>/<kind>")
def document(customer_id, agreement_id, kind):
    item = _find(customer_id, agreement_id)
    key = {"document": "_issued", "signed-document": "_signed"}.get(kind)
    if item is None or key is None or not item.get(key):
        return jsonify({"code": "agreement_not_found"}), 404
    content = base64.b64decode(item[key])
    return Response(content, mimetype="application/pdf", headers={"X-Content-SHA256": hashlib.sha256(content).hexdigest()})


def _refuse(status, code, **extra):
    return jsonify({"code": code, **extra}), status


@app.post(f"{PREFIX}/agreement-events")
def agreement_events():
    body = request.get_json(silent=True)
    if not isinstance(body, dict) or body.get("contract_version") != "1.0" or body.get("source_system") != "LAS-Customer-Portal":
        return _refuse(422, "invalid_event")
    digest = hashlib.sha256(json.dumps(body, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    with _lock:
        seen = ledger.get(body.get("event_id"))
        if seen is not None:
            return (jsonify({"accepted": True, "duplicate": True}), 200) if seen == digest else _refuse(409, "event_conflict")
        item = _find(body.get("customer_id"), body.get("agreement_id"))
        if item is None:
            return _refuse(404, "agreement_not_found")
        kind = body.get("event_type")
        if kind == "portal.agreement.signed.v1":
            reply = _signed(item, body)
        elif kind == "portal.agreement.renewal_requested.v1":
            if item["status"] == "superseded":
                reply = (jsonify({"ignored": "superseded"}), 200)
            elif (item.get("renewal") or {}).get("state") == "requested":
                reply = (jsonify({"ignored": "already_requested"}), 200)
            else:
                item["renewal"] = {"state": "requested", "requested_at": body.get("requested_at"), "note": body.get("note")}
                print(f"[central] renewal requested for {item['agreement_id']}: a task for a person", flush=True)
                reply = (jsonify({"accepted": True}), 200)
        elif kind == "portal.agreement.renewal_withdrawn.v1":
            item["renewal"] = {"state": "none"}
            reply = (jsonify({"accepted": True}), 200)
        else:
            return _refuse(422, "invalid_event", field="event_type")
        if reply[1] == 200:
            ledger[body["event_id"]] = digest
            _save()
        return reply


def _signed(item, body):
    document = body.get("document") or {}
    evidence = (body.get("signing") or {}).get("evidence") or {}
    raw = document.get("base64") or ""
    if len(raw) % 4 or not raw:
        return _refuse(422, "invalid_event", field="document.base64")
    try:
        content = base64.b64decode(raw, validate=True)
    except binascii.Error:
        return _refuse(422, "invalid_event", field="document.base64")
    if not content.startswith(b"%PDF-") or len(content) > 5 * 1024 * 1024:
        return _refuse(422, "invalid_event", field="document")
    sha = hashlib.sha256(content).hexdigest()
    if sha != document.get("sha256") or sha != evidence.get("signed_sha256"):
        return _refuse(422, "invalid_event", field="sha256")
    if item["status"] == "superseded":
        return jsonify({"ignored": "superseded"}), 200
    if item.get("signed"):
        same = item["signed"]["signed_sha256"] == sha
        return (jsonify({"accepted": True, "duplicate": True}), 200) if same else _refuse(409, "agreement_already_signed")
    if evidence.get("issued_sha256") != item["issued_sha256"]:
        return _refuse(409, "agreement_reissued")
    if evidence.get("otp_proof_id") in used_proofs:
        return _refuse(409, "otp_proof_used")
    used_proofs.add(evidence.get("otp_proof_id"))
    item.update(status="signed", _signed=raw, signed={"signed_at": body.get("signed_at"), "signed_sha256": sha,
                                                         "filename": document.get("filename"), "byte_size": len(content)})
    item["_evidence"] = {k: str(v)[:300] for k, v in evidence.items() if k in EVIDENCE_KEYS}
    print(f"[central] {item['agreement_id']} signed by customer {body.get('customer_id')} ({len(content)} bytes)", flush=True)
    return jsonify({"accepted": True, "duplicate": False, "agreement_id": item["agreement_id"]}), 200


def _save():
    with open(STATE_FILE, "w", encoding="utf-8") as handle:
        json.dump({"agreements": agreements, "ledger": ledger, "used_proofs": sorted(p for p in used_proofs if p)}, handle)


def _load():
    if os.path.exists(STATE_FILE):
        with open(STATE_FILE, encoding="utf-8") as handle:
            data = json.load(handle)
        agreements.update(data.get("agreements", {}))
        ledger.update(data.get("ledger", {}))
        used_proofs.update(data.get("used_proofs", []))


@app.post("/_dev/issue")
def dev_issue():
    """Issue / re-issue for the `issue` command (the serving process owns the state)."""
    body = request.get_json(force=True)
    customer, mobile = str(body["customer_id"]), str(body["mobile"])
    with _lock:
        items = agreements.setdefault(customer, [])
        current = items[0] if items else None
        if body.get("reissue") and current and current["status"] == "sent":
            item = current
        else:
            version = (current["version"] + 1) if current else 1
            item = {"agreement_id": f"LASAGR-{customer}-{version}", "version": version,
                    "reference": f"LAS/AGR/{date.today().year}/{customer}-{version}", "status": "sent", "signed": None,
                    "renewal": {"state": "none"}, "tenure": {"years": 2, "months": 0},
                    "supersedes_agreement_id": current["agreement_id"] if current else None}
            for older in items:
                if older["status"] in ("sent", "signed"):
                    older["status"] = "superseded"
            items.insert(0, item)
        today = date.today()
        content = _pdf(item["reference"], item["version"], mobile)
        item.update(issued_at=_now(), effective_date=today.isoformat(), end_date=today.replace(year=today.year + 2).isoformat(),
                    issued_sha256=hashlib.sha256(content).hexdigest(), document={"filename": f"{item['agreement_id']}.pdf", "byte_size": len(content)},
                    signatory={"name": body.get("name") or "Asha Rao", "designation": body.get("designation") or "Director",
                               "mobile": {"dialCode": "+91", "number": mobile}},
                    signature_blocks={"customer": BLOCK}, _issued=base64.b64encode(content).decode())
        _save()
        return jsonify(_public(item))


def _notice(portal, customer_id, item):
    secret = os.getenv("LAS_CALLBACK_SECRET", "")
    if not secret:
        sys.exit("Set LAS_CALLBACK_SECRET (same value as the portal's).")
    body = {"contract_version": "1.0", "event_id": str(uuid.uuid4()), "event_type": "las.agreement.sent.v1", "occurred_at": _now(),
            "source_system": "LAS-Central", "customer_id": int(customer_id), "agreement_id": item["agreement_id"],
            "version": item["version"], "reissue": False}
    raw = json.dumps(body).encode()
    signature = "sha256=" + hmac.new(secret.encode(), raw, hashlib.sha256).hexdigest()
    reply = requests.post(f"{portal.rstrip('/')}/integrations/las/events", data=raw, timeout=10,
                          headers={"Content-Type": "application/json", "X-LAS-Signature": signature})
    print(f"portal answered {reply.status_code}: {reply.text.strip()}")


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("serve")
    issue = sub.add_parser("issue")
    issue.add_argument("customer_id", type=int)
    issue.add_argument("--mobile", required=True, help="10-digit mobile that receives the WhatsApp code")
    issue.add_argument("--name")
    issue.add_argument("--designation")
    issue.add_argument("--reissue", action="store_true", help="re-issue the unsigned current agreement instead of a new version")
    issue.add_argument("--portal", default="http://127.0.0.1:5000")
    issue.add_argument("--central", default=f"http://127.0.0.1:{PORT}")
    args = parser.parse_args()
    if args.command == "serve":
        _load()
        app.run(host="127.0.0.1", port=PORT)
        return
    item = requests.post(f"{args.central}/_dev/issue", json={"customer_id": args.customer_id, "mobile": args.mobile, "name": args.name,
                                                             "designation": args.designation, "reissue": args.reissue}, timeout=10).json()
    print(f"issued {item['agreement_id']} v{item['version']} (sha256 {item['issued_sha256'][:12]}...)")
    _notice(args.portal, args.customer_id, item)


if __name__ == "__main__":
    main()
