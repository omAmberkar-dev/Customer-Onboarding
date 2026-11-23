"""End to end over real HTTP: the portal's LAS Central client (integrations/las_central.py) against
scripts/fake_las_central.py, which applies Central's checks on the signed copy (issued_sha256, proof reuse, hashes)."""
import importlib.util
import os
import threading

import pytest
from werkzeug.serving import make_server

from portal.api.onboarding import phone_verification
from portal.integrations import las_central
from portal.services import agreement_signing, central_agreements
from conftest import signature_data_url

HERE = os.path.dirname(os.path.abspath(__file__))


@pytest.fixture
def central(env, monkeypatch, tmp_path):
    spec = importlib.util.spec_from_file_location("fake_las_central", os.path.join(HERE, "..", "scripts", "fake_las_central.py"))
    fake = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(fake)
    monkeypatch.setattr(fake, "STATE_FILE", str(tmp_path / "central.json"))
    server = make_server("127.0.0.1", 0, fake.app, threaded=True)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{server.server_port}"
    monkeypatch.setenv("LAS_CENTRAL_URL", base)
    monkeypatch.setenv("LAS_CENTRAL_INTEGRATION_KEY", "dev-key")
    for name, real in REAL.items():  # undo conftest's in-memory fake: these calls go over HTTP
        monkeypatch.setattr(las_central, name, real)
    central_agreements._cache.clear()
    env.whatsapp = []
    monkeypatch.setattr(phone_verification, "_send_whatsapp", lambda phone, code, ref: env.whatsapp.append((phone, code)))
    env.state.vendors[7]["status"] = "agreement_sent"
    env.db.commit_now()
    env.fake, env.base = fake, base
    yield env
    server.shutdown()


REAL = {name: getattr(las_central, name) for name in ("list_agreements", "issued_document", "signed_document", "post_event")}


def issue(env, mobile="9876543210", reissue=False):
    with env.fake.app.test_client() as c:
        return c.post("/_dev/issue", json={"customer_id": 7, "mobile": mobile, "reissue": reissue}).get_json()


def proof_for(env, agreement_id):
    token = env.client.post(f"/vendors/me/agreements/{agreement_id}/signing/otp", headers=env.headers).get_json()["otp_token"]
    code = env.whatsapp[-1][1]
    return env.client.post(f"/vendors/me/agreements/{agreement_id}/signing/otp/verify", headers=env.headers,
                           json={"otp": code, "otp_token": token}).get_json()["proof_token"]


def test_issue_sign_and_central_records_it(central):
    item = issue(central)
    agreement_id = item["agreement_id"]
    (listed,) = central.client.get("/vendors/me/agreements", headers=central.headers).get_json()["items"]
    assert listed["id"] == agreement_id and listed["can_sign"] is True
    pdf = central.client.get(f"/vendors/me/agreements/{agreement_id}/document", headers=central.headers)
    assert pdf.status_code == 200 and pdf.data.startswith(b"%PDF-")

    proof = proof_for(central, agreement_id)
    body = {"signature": signature_data_url(), "method": "draw", "details_confirmed": True, "proof_token": proof}
    r = central.client.post(f"/vendors/me/agreements/{agreement_id}/sign", headers=central.headers, json=body)
    assert r.status_code == 200, r.get_json()
    # Signing the first agreement opens the portal: the customer moves straight to active (agreements._advance_stage).
    assert r.get_json()["status"] == "signed" and central.state.vendors[7]["status"] == "active"
    stored = central.fake.agreements["7"][0]
    assert stored["status"] == "signed" and stored["_evidence"]["signature_block_applied"] == "True"
    signed = central.client.get(f"/vendors/me/agreements/{agreement_id}/signed-document", headers=central.headers)
    assert signed.status_code == 200 and b"Certificate of Electronic Signing" not in signed.data[:10]

    # Signed: signing it again is refused as already signed (agreements.py, agreement_already_signed; signing is no longer
    # tied to an onboarding stage, since renewals are signed later), and Central has spent the proof id.
    again = central.client.post(f"/vendors/me/agreements/{agreement_id}/sign", headers=central.headers, json=body)
    assert again.status_code == 409 and again.get_json()["code"] == "agreement_already_signed"
    assert stored["_evidence"]["otp_proof_id"] in central.fake.used_proofs


def test_a_reissue_at_central_stops_a_signing_in_progress(central):
    item = issue(central)
    proof = proof_for(central, item["agreement_id"])
    issue(central, mobile="9876500000", reissue=True)  # Central corrects the mobile: same agreement_id, new document
    central_agreements._cache.clear()
    body = {"signature": signature_data_url(), "method": "draw", "details_confirmed": True, "proof_token": proof}
    r = central.client.post(f"/vendors/me/agreements/{item['agreement_id']}/sign", headers=central.headers, json=body)
    assert r.status_code == 403 and r.get_json()["code"] == "otp_required"
    agreement_signing.reset_limits()  # skip the 60 s resend wait
    assert proof_for(central, item["agreement_id"]) and central.whatsapp[-1][0] == "+919876500000"  # the corrected mobile
