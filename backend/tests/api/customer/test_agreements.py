"""Agreement signing against LAS Central (docs/LAS-AGREEMENT-INTEGRATION.md): the inbound notice, the stateless OTP, the
in-memory stamping and the synchronous hand-back of the signed copy. LAS Central is faked in conftest (env.central*)."""
import base64
import hashlib
import hmac
import io
import json
import uuid

import pytest
from pypdf import PdfReader
from reportlab.pdfgen import canvas

from conftest import signature_data_url
from portal.api.onboarding import phone_verification
from portal.integrations import las_central
from portal.services import agreement_signing, central_agreements

SECRET = "test-callback-secret"


def issued_pdf(text="LAS Customer Agreement"):
    buffer = io.BytesIO()
    page = canvas.Canvas(buffer, pagesize=(595, 842))
    page.drawString(72, 760, text)
    page.save()
    return buffer.getvalue()


@pytest.fixture
def ag(env, monkeypatch):
    """Customer 7 in the signing gate with one agreement LAS Central issued."""
    env.state.vendors[7]["status"] = "agreement_sent"
    env.db.commit_now()
    pdf = issued_pdf()
    env.pdf = pdf
    env.item = {
        "agreement_id": "LASAGR-1", "version": 1, "reference": "LAS/AGR/2026/1", "status": "sent",
        "issued_at": "2026-11-18T05:00:00Z", "effective_date": "2026-11-18", "end_date": "2028-11-17",
        "tenure": {"years": 2, "months": 0}, "issued_sha256": hashlib.sha256(pdf).hexdigest(),
        "document": {"filename": "agreement.pdf", "byte_size": len(pdf)},
        "signatory": {"name": "Asha Rao", "designation": "Director", "mobile": {"dialCode": "+91", "number": "9876543210"}},
        "signature_blocks": {"customer": {"page": 1, "x": 72, "y": 90, "width": 200, "height": 70}},
        "signed": None, "renewal": None,
    }
    env.central[7] = {"items": [env.item]}
    env.central_pdfs[(7, "LASAGR-1", "issued")] = pdf
    env.whatsapp = []
    monkeypatch.setattr(phone_verification, "_send_whatsapp", lambda phone, code, ref: env.whatsapp.append((phone, code)))
    return env


def post(env, path, body=None):
    return env.client.post(f"/vendors/me/agreements/LASAGR-1{path}", headers=env.headers, json=body or {})


def verified(env):
    """Send a code, verify it, and return the proof token."""
    token = post(env, "/signing/otp").get_json()["otp_token"]
    _, code = env.whatsapp[-1]
    r = post(env, "/signing/otp/verify", {"otp": code, "otp_token": token})
    assert r.status_code == 200, r.get_json()
    return r.get_json()["proof_token"]


def sign_body(proof, **over):
    return {"signature": signature_data_url(), "method": "draw", "details_confirmed": True, "proof_token": proof, **over}


# --- reading -----------------------------------------------------------------------------------------------------------

def test_list_is_centrals_agreements_shaped_for_signing(ag):
    r = ag.client.get("/vendors/me/agreements", headers=ag.headers)
    assert r.status_code == 200
    (item,) = r.get_json()["items"]
    assert item["id"] == "LASAGR-1" and item["status"] == "sent" and item["can_sign"] is True
    assert item["document"]["url"] == "/vendors/me/agreements/LASAGR-1/document"
    assert item["signing"]["signatory"] == {"name": "Asha Rao", "designation": "Director", "mobile_masked": "+91 ******3210"}
    assert item["signing"]["otp"] == {"length": 6, "expires_in_seconds": 600, "resend_after_seconds": 60, "max_attempts": 5}
    assert "9876543210" not in r.get_data(as_text=True)  # the full mobile never reaches the browser


def test_missing_signatory_mobile_cannot_sign(ag):
    ag.item["signatory"]["mobile"] = None
    (item,) = ag.client.get("/vendors/me/agreements", headers=ag.headers).get_json()["items"]
    assert item["can_sign"] is False and item["signing"]["reason"] == "signatory_mobile_missing"
    assert post(ag, "/signing/otp").get_json()["code"] == "signatory_mobile_missing"


def test_documents_are_proxied_and_scoped_to_the_customer(ag):
    r = ag.client.get("/vendors/me/agreements/LASAGR-1/document", headers=ag.headers)
    assert r.status_code == 200 and r.data == ag.pdf and r.headers["Cache-Control"] == "no-store"
    assert ag.client.get("/vendors/me/agreements/OTHER/document", headers=ag.headers).status_code == 404
    assert ag.client.get("/vendors/me/agreements/LASAGR-1/signed-document", headers=ag.headers).status_code == 404


def test_after_signing_only_the_signed_copy_is_served(ag):
    """Once signed (2026-11-25), the original unsigned PDF is no longer handed out, to view or download; before signing it still is, and the signed
    copy is unaffected. Central keeps both, so nothing of the record is changed."""
    from portal.services import central_agreements
    before = ag.client.get("/vendors/me/agreements/LASAGR-1/document", headers=ag.headers)
    assert before.status_code == 200 and before.data == ag.pdf
    ag.item.update({"status": "signed", "signed": {"filename": "agreement_signed.pdf", "signed_at": "2026-11-19T05:00:00Z"}})
    ag.central_pdfs[(7, "LASAGR-1", "signed")] = ag.pdf
    central_agreements._cache.clear()
    for query in ("", "?download=1"):
        refused = ag.client.get(f"/vendors/me/agreements/LASAGR-1/document{query}", headers=ag.headers)
        assert refused.status_code == 403 and refused.get_json()["code"] == "unsigned_copy_unavailable"
    signed = ag.client.get("/vendors/me/agreements/LASAGR-1/signed-document", headers=ag.headers)
    assert signed.status_code == 200 and signed.data == ag.pdf


def test_central_down_is_a_503_in_plain_words(ag):
    ag.central_down = True
    r = ag.client.get("/vendors/me/agreements", headers=ag.headers)
    assert r.status_code == 503 and r.get_json()["code"] == "las_unavailable"


# --- the code ----------------------------------------------------------------------------------------------------------

def test_code_goes_to_centrals_signatory_mobile(ag):
    r = post(ag, "/signing/otp")
    assert r.status_code == 200 and r.get_json()["sent_to"] == "+91 ******3210" and r.get_json()["otp_token"]
    assert ag.whatsapp[-1][0] == "+919876543210" and len(ag.whatsapp[-1][1]) == 6


def test_resend_waits_and_a_failed_send_does_not_make_the_customer_wait(ag, monkeypatch):
    assert post(ag, "/signing/otp").status_code == 200
    r = post(ag, "/signing/otp")
    assert r.status_code == 429 and r.get_json()["code"] == "otp_resend_wait" and r.get_json()["retry_after_seconds"] > 0
    agreement_signing.reset_limits()

    def down(phone, code, ref):
        raise phone_verification.CodeNotSent("unavailable", 503)
    monkeypatch.setattr(phone_verification, "_send_whatsapp", down)
    assert post(ag, "/signing/otp").get_json()["code"] == "mobile_verification_unavailable"
    monkeypatch.setattr(phone_verification, "_send_whatsapp", lambda phone, code, ref: ag.whatsapp.append((phone, code)))
    assert post(ag, "/signing/otp").status_code == 200  # no wait after a send that never went out


def test_wrong_codes_count_down_then_lock(ag):
    token = post(ag, "/signing/otp").get_json()["otp_token"]
    _, code = ag.whatsapp[-1]
    wrong = "000000" if code != "000000" else "111111"
    for left in (4, 3, 2, 1):
        r = post(ag, "/signing/otp/verify", {"otp": wrong, "otp_token": token})
        assert r.status_code == 400 and r.get_json()["attempts_remaining"] == left
    assert post(ag, "/signing/otp/verify", {"otp": wrong, "otp_token": token}).get_json()["code"] == "otp_attempts_exceeded"
    assert post(ag, "/signing/otp/verify", {"otp": code, "otp_token": token}).get_json()["code"] == "otp_attempts_exceeded"


def test_a_code_verifies_once_and_a_forged_token_is_refused(ag):
    token = post(ag, "/signing/otp").get_json()["otp_token"]
    _, code = ag.whatsapp[-1]
    assert post(ag, "/signing/otp/verify", {"otp": code, "otp_token": token}).status_code == 200
    assert post(ag, "/signing/otp/verify", {"otp": code, "otp_token": token}).status_code == 429
    assert post(ag, "/signing/otp/verify", {"otp": code, "otp_token": token + "x"}).get_json()["code"] == "otp_required"


# --- signing -----------------------------------------------------------------------------------------------------------

def test_sign_stamps_posts_to_central_and_moves_the_stage(ag):
    proof = verified(ag)
    r = post(ag, "/sign", sign_body(proof))
    assert r.status_code == 200, r.get_json()
    assert r.get_json()["status"] == "signed" and r.get_json()["signed"]["url"].endswith("/signed-document")
    assert ag.state.vendors[7]["status"] == "active"  # the first signature opens the portal (auth.STATUS_ACTIVE)

    (event,) = ag.central_events
    assert event["event_type"] == "portal.agreement.signed.v1" and event["customer_id"] == 7 and event["agreement_id"] == "LASAGR-1"
    assert event["source_system"] == "LAS-Customer-Portal" and event["contract_version"] == "1.0"
    pdf = base64.b64decode(event["document"]["base64"])
    evidence = event["signing"]["evidence"]
    assert hashlib.sha256(pdf).hexdigest() == event["document"]["sha256"] == evidence["signed_sha256"]
    assert evidence["issued_sha256"] == ag.item["issued_sha256"] and evidence["signature_block_applied"] is True
    assert evidence["signer_name"] == "Asha Rao" and evidence["signer_mobile_masked"] == "+91 ******3210" and evidence["otp_proof_id"]
    pages = PdfReader(io.BytesIO(pdf)).pages
    assert len(pages) == 2 and "Certificate of Electronic Signing" in pages[1].extract_text()
    assert "Signed electronically by Asha Rao, Director" in pages[0].extract_text()


def test_sign_needs_a_proof_but_a_bad_signature_is_refused_first(ag):
    assert post(ag, "/sign", sign_body(None)).get_json()["code"] == "otp_required"
    proof = verified(ag)
    assert post(ag, "/sign", sign_body(proof, details_confirmed="yes")).get_json()["code"] == "details_not_confirmed"
    assert post(ag, "/sign", sign_body(proof, method="stamp")).get_json()["code"] == "invalid_signature_method"
    assert post(ag, "/sign", sign_body(proof, signature="data:image/gif;base64,AAAA")).get_json()["code"] == "invalid_signature"
    assert post(ag, "/sign", sign_body(proof)).status_code == 200  # the same proof still works after those refusals


def test_a_reissue_invalidates_the_proof(ag):
    proof = verified(ag)
    reissued = issued_pdf("LAS Customer Agreement (corrected mobile)")
    ag.central_pdfs[(7, "LASAGR-1", "issued")] = reissued
    ag.item["issued_sha256"] = hashlib.sha256(reissued).hexdigest()
    r = post(ag, "/sign", sign_body(proof))
    assert r.status_code == 403 and r.get_json()["code"] == "otp_required" and not ag.central_events


@pytest.mark.parametrize("central_code,ui_code", [
    ("agreement_superseded", "agreement_superseded"), ("agreement_already_signed", "agreement_already_signed"),
    ("agreement_reissued", "otp_required"), ("otp_proof_used", "otp_required"),
])
def test_centrals_stale_refusals_send_the_customer_back(ag, central_code, ui_code):
    proof = verified(ag)
    ag.central_reply = las_central.CentralRefused(409, central_code, {})
    r = post(ag, "/sign", sign_body(proof))
    assert r.status_code == 409 and r.get_json()["code"] == ui_code
    assert ag.state.vendors[7]["status"] == "agreement_sent"


def test_central_unreachable_records_nothing(ag):
    proof = verified(ag)
    ag.central_reply = las_central.CentralUnavailable("timeout")
    r = post(ag, "/sign", sign_body(proof))
    assert r.status_code == 503 and r.get_json()["code"] == "las_unavailable"
    assert ag.state.vendors[7]["status"] == "agreement_sent"
    ag.central_reply = None
    assert post(ag, "/sign", sign_body(proof)).status_code == 200  # the customer simply tries again


def test_superseded_or_signed_agreements_cannot_be_signed(ag):
    proof = verified(ag)
    ag.item["status"] = "superseded"
    assert post(ag, "/sign", sign_body(proof)).get_json()["code"] == "agreement_superseded"
    ag.item.update(status="signed", signed={"signed_at": "2026-11-18T06:00:00Z"})
    assert post(ag, "/sign", sign_body(proof)).get_json()["code"] == "agreement_already_signed"


def test_preview_stamps_without_a_certificate_or_a_code(ag):
    r = post(ag, "/signing/preview", {"signature": signature_data_url(), "method": "type"})
    assert r.status_code == 200 and r.mimetype == "application/pdf"
    assert len(PdfReader(io.BytesIO(r.data)).pages) == 1 and not ag.central_events


def test_signing_routes_need_the_signing_stage(ag):
    # A vendor still in review has no agreement stage to sign from.
    ag.state.vendors[7]["status"] = "pending"
    ag.db.commit_now()
    assert post(ag, "/signing/otp").status_code == 403
    assert ag.client.get("/vendors/me/agreements", headers=ag.headers).status_code == 403
    # Once onboarding is approved the portal is open, and agreements are signed from /agreements (no gate).
    ag.state.vendors[7]["status"] = "approved"
    ag.db.commit_now()
    assert ag.client.get("/vendors/me/agreements", headers=ag.headers).status_code == 200
    assert post(ag, "/signing/otp").status_code == 200


# --- the inbound notice ------------------------------------------------------------------------------------------------

def notice(env, monkeypatch, customer_id=7, secret=SECRET, **over):
    monkeypatch.setenv("LAS_CALLBACK_SECRET", SECRET)
    body = {"contract_version": "1.0", "event_id": str(uuid.uuid4()), "event_type": "las.agreement.sent.v1",
            "occurred_at": "2026-11-18T05:00:00Z", "source_system": "LAS-Central", "customer_id": customer_id,
            "agreement_id": "LASAGR-1", "version": 1, "reissue": False, **over}
    raw = json.dumps(body).encode()
    sig = "sha256=" + hmac.new(secret.encode(), raw, hashlib.sha256).hexdigest()
    return env.client.post("/integrations/las/events", data=raw, headers={"X-LAS-Signature": sig, "Content-Type": "application/json"})


@pytest.mark.parametrize("status,code,gated,after", [
    ("approved", 200, True, "agreement_sent"),
    ("agreement_signed", 200, False, "agreement_signed"),  # a status that already counts as unlocked: no gate, status untouched
    ("active", 200, False, "active"),
    ("01", 409, None, "01"),
])
def test_notice_moves_only_onboarding_customers_into_the_gate(env, monkeypatch, status, code, gated, after):
    env.state.vendors[7]["status"] = status
    env.db.commit_now()
    r = notice(env, monkeypatch)
    assert r.status_code == code
    if gated is None:
        assert r.get_json()["code"] == "customer_not_ready"
    else:
        assert r.get_json() == {"accepted": True, "gated": gated}
    assert env.state.vendors[7]["status"] == after


def test_notice_needs_a_valid_signature_and_body(env, monkeypatch):
    assert notice(env, monkeypatch, secret="wrong").status_code == 401
    assert notice(env, monkeypatch, customer_id=999).get_json()["code"] == "customer_not_found"
    r = notice(env, monkeypatch, agreement_id="bad id!")
    assert r.status_code == 422 and r.get_json()["field"] == "agreement_id"
    assert notice(env, monkeypatch, event_type="las.other.v1").get_json()["code"] == "unsupported_event"
    monkeypatch.delenv("LAS_CALLBACK_SECRET")
    r = env.client.post("/integrations/las/events", data=b"{}", headers={"X-LAS-Signature": "sha256=00"})
    assert r.status_code == 503


def test_mask_and_normalise():
    assert agreement_signing.normalise_mobile({"dialCode": "+91", "number": "98765 43210"}) == "+919876543210"
    assert agreement_signing.normalise_mobile("9876543210") == "+919876543210"
    assert agreement_signing.normalise_mobile({"dialCode": "91", "number": "12"}) is None
    assert agreement_signing.mask("+919876543210") == "+91 ******3210"
    assert central_agreements.when("2026-11-18") is not None
