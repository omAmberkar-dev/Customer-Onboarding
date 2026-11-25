"""Agreement signing, customer side (docs/LAS-AGREEMENT-INTEGRATION.md, section 4).

LAS Central issues the agreement and is its system of record; the portal stores nothing about it. These routes read the
customer's agreements and PDFs from Central, run the WhatsApp code with signed tokens (services/agreement_signing.py),
stamp the signature and the certificate page in memory (services/agreement_stamp.py) and POST the signed copy to Central
synchronously. The only local write is the customer's stage: agreement_sent -> active once Central accepts the first signature.

    GET  /vendors/me/agreements                                   Central's agreements, shaped for the UI
    GET  /vendors/me/agreements/<id>/document | /signed-document   PDFs proxied from Central
    POST /vendors/me/agreements/<id>/signing/otp                   send a code      -> otp_token
    POST /vendors/me/agreements/<id>/signing/otp/verify            {otp, otp_token} -> proof_token
    POST /vendors/me/agreements/<id>/signing/preview               {signature, method} -> stamped PDF (nothing kept)
    POST /vendors/me/agreements/<id>/sign                          {signature, method, details_confirmed, proof_token}
    GET / POST / DELETE /vendors/me/renewal(-request)              renewal request, forwarded to Central

Every lookup is scoped to the signed-in customer: an agreement Central does not list for them is a 404.
"""
import hashlib
import json
import logging
import uuid
from datetime import datetime, timezone

from flask import Blueprint, Response, g, jsonify, request
from mysql.connector import Error as MySQLError

from portal.core import auth
from portal.core.db import get_connection
from portal.integrations import las_central
from portal.services import agreement_hold, agreement_signing, central_agreements
from portal.services import agreement_stamp as stamp
from portal.services.agreement_signing import SigningError

log = logging.getLogger(__name__)
bp = Blueprint("agreements", __name__)

AGREEMENT_DOC_TYPE = "agreement"  # documents.py keeps blobs of this type out of the supporting documents (older files)
SIGNATURE_METHODS = tuple(stamp.SIGNATURE_METHODS)
VIEW_STAGES = (auth.STAGE_APPROVED, auth.STAGE_AGREEMENT, auth.STAGE_AGREEMENT_SIGNED, auth.STAGE_ACTIVE, auth.STAGE_CHANGE_REQUESTED)
SIGN_STAGES = (auth.STAGE_AGREEMENT, auth.STAGE_ACTIVE, auth.STAGE_CHANGE_REQUESTED)
NOTE_MAX = 500
SOURCE_SYSTEM = "LAS-Customer-Portal"
UNAVAILABLE = "LAS is not reachable right now. Please try again in a few minutes."
deps = {}


def configure(**kwargs):
    """Kept for the application factory's wiring; this module needs none of the old helpers."""
    deps.update(kwargs)


# --- helpers ---------------------------------------------------------------------------------------------------------
def _err(status, code, message, **extra):
    return jsonify({"code": code, "error": message, **extra}), status


def _signing_error(err):
    return _err(err.status, err.code, err.message, **err.extra)


def _client_ip():
    """The caller's address. Behind App Service ProxyFix (TRUST_PROXY) has already put the client's address here."""
    return (request.remote_addr or "")[:64]


def _now_utc():
    return datetime.now(timezone.utc)


def _iso_z(moment):
    return moment.isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _vendor_row():
    conn = cursor = None
    try:
        conn = get_connection()
        cursor = conn.cursor(dictionary=True)
        cursor.execute("SELECT vendor_id, vendor_legal_name, email, status FROM vendor WHERE vendor_id = %s", (g.vendor["vendor_id"],))
        return cursor.fetchone() or {}
    finally:
        if cursor is not None:
            cursor.close()
        if conn is not None:
            conn.close()


def _find(agreement_id, fresh=True):
    """Central's agreement of the signed-in customer, or None (raises CentralUnavailable)."""
    for item in central_agreements.items(g.vendor["vendor_id"], fresh=fresh):
        if str(item.get("agreement_id")) == str(agreement_id):
            return item
    return None


def _signatory(item):
    who = item.get("signatory") if isinstance(item.get("signatory"), dict) else {}
    return {
        "name": str(who.get("name") or "").strip(),
        "designation": str(who.get("designation") or "").strip(),
        "phone": agreement_signing.normalise_mobile(who.get("mobile")),
    }


def _signing_block(item):
    """Why this agreement cannot be signed here (a reason code), or None when it can."""
    if item.get("status") != "sent":
        return "not_awaiting_signature"
    who = _signatory(item)
    if not who["name"] or not who["designation"]:
        return "signatory_details_missing"
    if not who["phone"]:
        return "signatory_mobile_missing"
    if not item.get("issued_sha256"):
        return "document_unavailable"
    return None


def shape(item, stage):
    """One agreement for the UI (the DSA-SSP shape)."""
    agreement_id = str(item.get("agreement_id"))
    base = f"/vendors/me/agreements/{agreement_id}"
    document = item.get("document") if isinstance(item.get("document"), dict) else {}
    signed = item.get("signed") if isinstance(item.get("signed"), dict) else None
    reason = _signing_block(item)
    can_sign = reason is None and stage in SIGN_STAGES
    who = _signatory(item)
    signing = None
    if item.get("status") == "sent":
        signing = {
            "method": "esign",
            "available": reason is None,
            "reason": reason,
            "signatory": {"name": who["name"], "designation": who["designation"], "mobile_masked": agreement_signing.mask(who["phone"])},
            "signature_methods": list(SIGNATURE_METHODS),
            "otp": {"length": agreement_signing.CODE_LENGTH, "expires_in_seconds": agreement_signing.OTP_TTL,
                    "resend_after_seconds": agreement_signing.RESEND_AFTER, "max_attempts": agreement_signing.MAX_ATTEMPTS},
        }
    return {
        "id": agreement_id,
        "version": item.get("version"),
        "reference": item.get("reference") or agreement_id,
        "status": item.get("status"),
        "tenure": item.get("tenure"),
        "issued_at": item.get("issued_at"),
        "effective_date": item.get("effective_date"),
        "end_date": item.get("end_date"),
        "document": {"filename": document.get("filename") or f"{agreement_id}.pdf", "byte_size": document.get("byte_size"),
                     "sha256": item.get("issued_sha256"), "url": f"{base}/document"},
        "can_sign": can_sign,
        "signing": signing,
        "signed": None if not signed else {
            "signed_at": signed.get("signed_at"), "method": "esign", "filename": signed.get("filename") or f"{agreement_id}_signed.pdf",
            "byte_size": signed.get("byte_size"), "sha256": signed.get("signed_sha256"), "url": f"{base}/signed-document",
        },
        "renewal": item.get("renewal"),
    }


def open_agreement_summary(vendor_id, stage):
    """The agreement awaiting the customer's signature, for the session payload, or None (also when Central is down)."""
    item = central_agreements.pending(vendor_id)
    if item is None:
        return None
    return {"id": str(item.get("agreement_id")), "reference": item.get("reference"), "version": item.get("version"),
            "issued_at": item.get("issued_at"), "blocking": stage == auth.STAGE_AGREEMENT}


# --- reading ---------------------------------------------------------------------------------------------------------
@bp.get("/vendors/me/agreements")
@auth.vendor_required(*VIEW_STAGES)
def list_my_agreements():
    try:
        items = central_agreements.items(g.vendor["vendor_id"], fresh=True)
    except las_central.CentralUnavailable as err:
        log.warning("Agreements list unavailable for customer %s: %s", g.vendor["vendor_id"], err)
        return _err(503, "las_unavailable", UNAVAILABLE)
    stage = g.vendor["stage"]
    # A customer still gated although an agreement of theirs is signed (a later one was issued before they were unlocked): signing
    # the first is all the gate asks for, so unlock now.
    if stage == auth.STAGE_AGREEMENT and any(item.get("signed") for item in items):
        _advance_stage(g.vendor["vendor_id"])
        stage = auth.STAGE_ACTIVE
    return jsonify({"items": [shape(item, stage) for item in items], "stage": stage}), 200


def _pdf_response(content, filename, download):
    disposition = "attachment" if download else "inline"
    safe = "".join(ch for ch in filename if ch.isalnum() or ch in "._-") or "agreement.pdf"
    return Response(content, mimetype="application/pdf", headers={
        "Content-Disposition": f'{disposition}; filename="{safe}"', "Cache-Control": "no-store", "X-Content-Type-Options": "nosniff",
    })


def _document(agreement_id, signed):
    try:
        item = _find(agreement_id, fresh=False)
        if item is None or (signed and not item.get("signed")):
            return _err(404, "agreement_not_found", "This agreement was not found.")
        # Once an agreement is signed, only the signed copy is shown (2026-11-25): the original unsigned PDF is no longer served, to view or to download.
        # The record itself is untouched (Central keeps both copies and the audit trail); this only stops this portal handing the unsigned one out.
        if not signed and (item.get("signed") or item.get("status") == "signed"):
            return _err(403, "unsigned_copy_unavailable", "The original unsigned copy is no longer available. Open the signed copy instead.")
        fetch = las_central.signed_document if signed else las_central.issued_document
        content = fetch(g.vendor["vendor_id"], item["agreement_id"])
    except las_central.CentralUnavailable as err:
        log.warning("Agreement PDF unavailable for customer %s: %s", g.vendor["vendor_id"], err)
        return _err(503, "las_unavailable", UNAVAILABLE)
    except las_central.CentralRefused:
        return _err(404, "agreement_not_found", "This agreement was not found.")
    name = f"{item.get('reference') or item['agreement_id']}{'_signed' if signed else ''}.pdf"
    return _pdf_response(content, name, request.args.get("download") == "1")


@bp.get("/vendors/me/agreements/<agreement_id>/document")
@auth.vendor_required(*VIEW_STAGES)
def issued_document(agreement_id):
    return _document(agreement_id, signed=False)


@bp.get("/vendors/me/agreements/<agreement_id>/signed-document")
@auth.vendor_required(*VIEW_STAGES)
def signed_document(agreement_id):
    return _document(agreement_id, signed=True)


# --- signing ---------------------------------------------------------------------------------------------------------
def _signable(agreement_id):
    """(item, signatory) of an agreement the customer may sign now; raises SigningError otherwise."""
    item = _find(agreement_id)
    if item is None:
        raise SigningError("agreement_not_found", "This agreement was not found.", 404)
    if item.get("status") == "superseded":
        raise SigningError("agreement_superseded", "A newer version of this agreement was issued.", 409)
    if item.get("status") == "signed" or item.get("signed"):
        raise SigningError("agreement_already_signed", "This agreement is already signed.", 409)
    reason = _signing_block(item)
    if reason:
        raise SigningError(reason, "This agreement cannot be signed online. Please contact support.", 422)
    return item, _signatory(item)


def _body():
    body = request.get_json(silent=True)
    return body if isinstance(body, dict) else {}


@bp.post("/vendors/me/agreements/<agreement_id>/signing/otp")
@auth.vendor_required(*SIGN_STAGES)
def send_code(agreement_id):
    vid = g.vendor["vendor_id"]
    try:
        item, who = _signable(agreement_id)
        code, token = agreement_signing.issue_code(vid, item["agreement_id"], item["issued_sha256"], who["phone"])
    except SigningError as err:
        return _signing_error(err)
    except las_central.CentralUnavailable:
        return _err(503, "las_unavailable", UNAVAILABLE)
    from portal.api.onboarding import phone_verification  # the shared WhatsApp sender (template fsverifyphone)
    try:
        phone_verification._send_whatsapp(who["phone"], code, f"agr-{uuid.uuid4().hex[:12]}")
    except phone_verification.CodeNotSent as err:
        agreement_signing.release_resend_wait(vid, item["agreement_id"])
        return _err(503 if err.status >= 500 else err.status, "mobile_verification_unavailable", err.message)
    return jsonify({
        "sent_to": agreement_signing.mask(who["phone"]), "expires_in_seconds": agreement_signing.OTP_TTL,
        "resend_after_seconds": agreement_signing.RESEND_AFTER, "attempts_allowed": agreement_signing.MAX_ATTEMPTS, "otp_token": token,
    }), 200


@bp.post("/vendors/me/agreements/<agreement_id>/signing/otp/verify")
@auth.vendor_required(*SIGN_STAGES)
def verify_code(agreement_id):
    body = _body()
    try:
        proof, _ = agreement_signing.verify_code(g.vendor["vendor_id"], str(agreement_id), body.get("otp_token"), body.get("otp"))
    except SigningError as err:
        return _signing_error(err)
    return jsonify({"verified": True, "valid_for_seconds": agreement_signing.PROOF_TTL, "proof_token": proof}), 200


def _signature(body):
    """(png bytes, method) from the request, or SigningError (checked BEFORE the code proof is looked at)."""
    method = body.get("method")
    if method not in SIGNATURE_METHODS:
        raise SigningError("invalid_signature_method", "Choose how to sign: draw, type or upload.", 400)
    try:
        return stamp.decode_signature(body.get("signature")), method
    except ValueError as err:
        raise SigningError("invalid_signature", str(err), 400)


def _caption(who, at):
    return (f"Signed electronically by {who['name']}, {who['designation']}", agreement_signing.ist_text(at))


@bp.post("/vendors/me/agreements/<agreement_id>/signing/preview")
@auth.vendor_required(*SIGN_STAGES)
def preview(agreement_id):
    vid = g.vendor["vendor_id"]
    if not agreement_signing.allow(("preview", vid), agreement_signing.PREVIEWS_PER_HOUR):
        return _err(429, "rate_limited", "Too many previews. Please try again later.")
    try:
        png, _ = _signature(_body())
        item, who = _signable(agreement_id)
        issued = las_central.issued_document(vid, item["agreement_id"])
        result = stamp.AgreementPdfSigner().sign(issued, block=stamp.block_from((item.get("signature_blocks") or {}).get("customer")),
                                                 signature_png=png, caption=_caption(who, _now_utc()), certificate=None)
    except SigningError as err:
        return _signing_error(err)
    except las_central.CentralUnavailable:
        return _err(503, "las_unavailable", UNAVAILABLE)
    except ValueError as err:
        log.warning("Preview failed for agreement %s: %s", agreement_id, err)
        return _err(422, "agreement_file_unusable", "This agreement file cannot be signed online. Please contact support.")
    return _pdf_response(result.content, "preview.pdf", False)


@bp.post("/vendors/me/agreements/<agreement_id>/sign")
@auth.vendor_required(*SIGN_STAGES)
def sign(agreement_id):
    vid = g.vendor["vendor_id"]
    body = _body()
    if not agreement_signing.allow(("sign", vid), agreement_signing.SIGNS_PER_HOUR):
        return _err(429, "rate_limited", "Too many signing attempts. Please try again later.")
    try:
        # Cheap checks first, so a bad signature never costs the customer a new code.
        if body.get("details_confirmed") is not True:
            raise SigningError("details_not_confirmed", "Confirm the signer's details to sign.", 400)
        png, method = _signature(body)
        item, who = _signable(agreement_id)
        proof = agreement_signing.check_proof(vid, item["agreement_id"], body.get("proof_token"), item["issued_sha256"], who["phone"])
        issued = las_central.issued_document(vid, item["agreement_id"])
        if hashlib.sha256(issued).hexdigest() != item["issued_sha256"]:
            log.error("Issued PDF of %s does not match Central's issued_sha256", item["agreement_id"])
            raise SigningError("agreement_file_corrupt", "The agreement file could not be verified. Please try again later.", 502)
        vendor = _vendor_row()
        signed_at = _now_utc()
        certificate = stamp.Certificate(
            reference=str(item.get("reference") or item["agreement_id"]), version=int(item.get("version") or 1),
            organisation=str(vendor.get("vendor_legal_name") or ""), signer_name=who["name"], signer_designation=who["designation"],
            method=method, signed_at_text=agreement_signing.ist_text(signed_at), ip=_client_ip(),
            user_agent=(request.headers.get("User-Agent") or "")[:400],
            otp_text=f"Yes, one-time code sent by WhatsApp to {agreement_signing.mask(who['phone'])} and confirmed at "
                     f"{agreement_signing.ist_text(central_agreements.when(proof['verified_at']))}",
            confirmed_text=f"Yes, at {agreement_signing.ist_text(signed_at)}", issued_sha256=item["issued_sha256"],
        )
        block = stamp.block_from((item.get("signature_blocks") or {}).get("customer"))
        result = stamp.AgreementPdfSigner().sign(issued, block=block, signature_png=png, caption=_caption(who, signed_at), certificate=certificate)
    except SigningError as err:
        return _signing_error(err)
    except las_central.CentralUnavailable:
        return _err(503, "las_unavailable", UNAVAILABLE)
    except MySQLError:
        log.exception("Could not read customer %s for signing", vid)
        return _err(503, "temporarily_unavailable", "Signing is unavailable right now. Please try again.")
    except ValueError as err:
        log.warning("Signing failed for agreement %s: %s", agreement_id, err)
        return _err(422, "agreement_file_unusable", "This agreement file cannot be signed online. Please contact support.")

    signed_sha256 = hashlib.sha256(result.content).hexdigest()
    event = build_signed_event(vid, item, who, method, proof, signed_at, vendor.get("email"), result, signed_sha256)
    try:
        reply = las_central.post_event(json.dumps(event, separators=(",", ":"), sort_keys=True).encode())
    except las_central.CentralRefused as err:
        log.warning("Central refused the signed copy of %s: %s", item["agreement_id"], err.code)
        central_agreements.forget(vid)
        if err.code in ("agreement_superseded", "agreement_already_signed", "agreement_reissued", "otp_proof_used"):
            status_code = "otp_required" if err.code in ("agreement_reissued", "otp_proof_used") else err.code
            return _err(409, status_code, "This agreement changed while you were signing. Please review it again.")
        return _err(502, "las_refused", "LAS could not record your signature. Please contact support.")
    except las_central.CentralUnavailable as err:
        log.warning("Signed copy of %s not delivered: %s", item["agreement_id"], err)
        return _err(503, "las_unavailable", "Your signature was not recorded because LAS is not reachable. Please try again.")
    log.info("Agreement %s signed by customer %s (duplicate=%s)", item["agreement_id"], vid, bool(reply.get("duplicate")))
    _advance_stage(vid)
    central_agreements.forget(vid)
    try:
        fresh = _find(item["agreement_id"])
    except las_central.CentralUnavailable:
        fresh = None
    if fresh is None or fresh.get("status") == "sent":  # Central accepted it; its list may lag a moment behind
        fresh = {**(fresh or item), "status": "signed", "signed": {"signed_at": event["signed_at"], "signed_sha256": signed_sha256,
                                                        "filename": event["document"]["filename"], "byte_size": len(result.content)}}
    return jsonify(shape(fresh, auth.STAGE_ACTIVE)), 200


def build_signed_event(vid, item, who, method, proof, signed_at, signed_by, result, signed_sha256):
    """portal.agreement.signed.v1 (contract section 3)."""
    import base64
    filename = f"{item.get('reference') or item['agreement_id']}_signed.pdf".replace("/", "-")
    at = _iso_z(signed_at)
    return {
        "contract_version": "1.0", "event_id": str(uuid.uuid4()), "event_type": "portal.agreement.signed.v1", "occurred_at": at,
        "source_system": SOURCE_SYSTEM, "customer_id": int(vid), "agreement_id": item["agreement_id"], "version": item.get("version"),
        "signed_at": at, "signed_by": signed_by or "", "client_ip": _client_ip(),
        "signing": {"method": "esign", "evidence": {
            "issued_sha256": item["issued_sha256"], "signed_sha256": signed_sha256, "signer_name": who["name"],
            "signer_designation": who["designation"], "signer_mobile_masked": agreement_signing.mask(who["phone"]),
            "otp_channel": "whatsapp", "otp_verified_at": proof["verified_at"], "otp_proof_id": proof["proof_id"],
            "signature_method": method, "details_confirmed_at": at, "signed_at": at, "ip": _client_ip(),
            "user_agent": (request.headers.get("User-Agent") or "")[:300], "signature_block_applied": result.block_applied,
        }},
        "document": {"filename": filename, "mime_type": "application/pdf", "byte_size": len(result.content), "sha256": signed_sha256,
                     "base64": base64.b64encode(result.content).decode("ascii")},
    }


def _advance_stage(vid):
    """agreement_sent -> active (onboarding): signing the first agreement unlocks the portal. A later agreement leaves the status alone."""
    conn = cursor = None
    try:
        conn = get_connection()
        cursor = conn.cursor()
        # agreement_signed is the earlier flow's resting status: moved on too, so every check of the raw status sees an open account.
        cursor.execute("UPDATE vendor SET status = %s WHERE vendor_id = %s AND status IN (%s, %s)",
                       (auth.STATUS_ACTIVE, vid, auth.STATUS_AGREEMENT_SENT, auth.STATUS_AGREEMENT_SIGNED))
        conn.commit()
    except MySQLError:
        # Central has the signature (the record that matters); the stage follows on the next las.agreement notice or retry.
        log.exception("Signed agreement recorded at Central but customer %s's stage was not updated", vid)
    finally:
        if cursor is not None:
            cursor.close()
        if conn is not None:
            conn.close()


# --- renewal ---------------------------------------------------------------------------------------------------------
def _current_signed(items):
    """The newest agreement that was signed (the one a renewal is asked for), or None."""
    for item in items:
        if item.get("signed") and item.get("status") in ("signed", "superseded"):
            return item
    return None


@bp.get("/vendors/me/renewal")
@auth.vendor_required(auth.STAGE_ACTIVE)
def get_renewal():
    try:
        items = central_agreements.items(g.vendor["vendor_id"], fresh=True)
    except las_central.CentralUnavailable:
        return _err(503, "las_unavailable", UNAVAILABLE)
    current = _current_signed(items)
    _, expiry = agreement_hold.state_for(g.vendor["vendor_id"], g.vendor.get("status"))
    pending = next((i for i in items if i.get("status") == "sent"), None)
    renewal = (current or {}).get("renewal") or {"state": "none"}
    return jsonify({
        "agreement_id": (current or {}).get("agreement_id"), "reference": (current or {}).get("reference"),
        "end_date": (current or {}).get("end_date"), "expiry": expiry, "renewal": renewal,
        "can_request": bool(current) and pending is None and renewal.get("state") != "requested",
        "pending_agreement_id": (pending or {}).get("agreement_id"),
    }), 200


def _renewal_event(event_type, item, extra):
    at = _iso_z(_now_utc())
    return {"contract_version": "1.0", "event_id": str(uuid.uuid4()), "event_type": event_type, "occurred_at": at,
            "source_system": SOURCE_SYSTEM, "customer_id": int(g.vendor["vendor_id"]), "agreement_id": item["agreement_id"],
            "version": item.get("version"), **extra(at)}


def _send_renewal(event_type, extra):
    try:
        current = _current_signed(central_agreements.items(g.vendor["vendor_id"], fresh=True))
        if current is None:
            return _err(404, "agreement_not_found", "You have no signed agreement to renew.")
        reply = las_central.post_event(json.dumps(_renewal_event(event_type, current, extra), separators=(",", ":"), sort_keys=True).encode())
    except las_central.CentralUnavailable:
        return _err(503, "las_unavailable", UNAVAILABLE)
    except las_central.CentralRefused as err:
        return _err(409 if err.status == 409 else 422, err.code, "LAS could not take this request. Please contact support.")
    central_agreements.forget(g.vendor["vendor_id"])
    return jsonify({"accepted": True, "ignored": reply.get("ignored")}), 200


@bp.post("/vendors/me/renewal-request")
@auth.vendor_required(auth.STAGE_ACTIVE)
def request_renewal():
    note = str(_body().get("note") or "").strip()[:NOTE_MAX]
    return _send_renewal("portal.agreement.renewal_requested.v1", lambda at: {"requested_at": at, **({"note": note} if note else {})})


@bp.delete("/vendors/me/renewal-request")
@auth.vendor_required(auth.STAGE_ACTIVE)
def cancel_renewal_request():
    return _send_renewal("portal.agreement.renewal_withdrawn.v1", lambda at: {"withdrawn_at": at})

