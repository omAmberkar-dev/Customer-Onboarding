"""Agreement signing, customer side (SAP-SCHEMA-PLAN §6.1, §6.2, §17.4).

The agreement is authoritative in SAP (central_agreements.py reads T015 / T001 / T047 / T048); the portal stores nothing about it. These
routes read the customer's agreements and PDFs from SAP, run the WhatsApp code in T031 (services/agreement_signing.py), stamp the
signature and the certificate page in memory (services/agreement_stamp.py) and create the signing evidence T047 with the signed copy in
ONE call. SAP does the rest in that step (it claims the code's proof once, moves the customer to Active, writes the history row and the
portal.agreement.signed event for LAS Central); the portal sends no event and updates no status itself.

    GET  /vendors/me/agreements                                   the customer's agreements, shaped for the UI
    GET  /vendors/me/agreements/<id>/document | /signed-document   PDFs read from SAP DMS
    POST /vendors/me/agreements/<id>/signing/otp                   send a code      -> otp_token
    POST /vendors/me/agreements/<id>/signing/otp/verify            {otp, otp_token} -> proof_token
    POST /vendors/me/agreements/<id>/signing/preview               {signature, method} -> stamped PDF (nothing kept)
    POST /vendors/me/agreements/<id>/sign                          {signature, method, details_confirmed, proof_token}
    GET / POST / DELETE /vendors/me/renewal(-request)              renewal request, T048

Every lookup is scoped to the signed-in customer: an agreement SAP does not list for them is a 404.
PROVISIONAL: the T047/T048 property names and the signed copy's carriage (SignedContentBase64, to be stored in DMS by SAP) are
assumptions until the SAP action is built.
"""
import base64
import hashlib
import os
import logging
from datetime import datetime, timezone

from flask import Blueprint, Response, g, jsonify, request

from portal.core import auth
from portal.integrations import sap_client
from portal.services import sap_dms, agreement_hold, agreement_signing, central_agreements, pledging, sap_loans
from portal.services import agreement_stamp as stamp
from portal.services.agreement_signing import SigningError

log = logging.getLogger(__name__)
bp = Blueprint("agreements", __name__)

AGREEMENT_DOC_TYPE = "agreement"  # documents.py keeps documents of this type out of the supporting documents (older files)
SIGNATURE_METHODS = tuple(stamp.SIGNATURE_METHODS)
VIEW_STAGES = (auth.STAGE_APPROVED, auth.STAGE_AGREEMENT, auth.STAGE_AGREEMENT_SIGNED, auth.STAGE_ACTIVE, auth.STAGE_CHANGE_REQUESTED)
SIGN_STAGES = (auth.STAGE_AGREEMENT, auth.STAGE_ACTIVE, auth.STAGE_CHANGE_REQUESTED)
NOTE_MAX = 500
UNAVAILABLE = "Your agreement can't be loaded right now. Please try again in a few minutes."
deps = {}


def configure(**kwargs):
    """Kept for the application factory's wiring; this module needs none of the old helpers."""
    deps.update(kwargs)


# --- helpers ---------------------------------------------------------------------------------------------------------
def _err(status, code, message, **extra):
    return jsonify({"code": code, "error": message, **extra}), status


def _signing_error(err):
    return _err(err.status, err.code, err.message, **err.extra)


def _sign_failed(step, err):
    """The 503 for a signed copy SAP did not take. Outside production the message also names the step and SAP's own reason, so a refusal can be
    read straight off the screen (it was only a generic line before, and the cause lived in a console nobody could see)."""
    message = "Your signature was not recorded. Please try again."
    if (os.getenv("APP_ENV") or "development").strip().lower() != "production":
        message += f" [{step}: {getattr(err, 'code', '')} {str(getattr(err, 'detail', '') or err)[:300]}]"
    return _err(503, "sap_unavailable", message)


def _sap_down(err=None):
    if err is not None:
        log.warning("Agreements unavailable for customer %s: %s", g.vendor["vendor_id"], getattr(err, "code", err))
    return _err(503, "sap_unavailable", UNAVAILABLE)


def _client_ip():
    """The caller's address. Behind App Service ProxyFix (TRUST_PROXY) has already put the client's address here."""
    return (request.remote_addr or "")[:64]


def _now_utc():
    return datetime.now(timezone.utc)


def _iso_z(moment):
    return moment.isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _find(agreement_id, fresh=True):
    """The agreement of the signed-in customer, or None (raises sap_client.SapError)."""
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
    """The agreement awaiting the customer's signature, for the session payload, or None (also when SAP cannot be read)."""
    item = central_agreements.pending(vendor_id)
    if item is None:
        return None
    return {"id": str(item.get("agreement_id")), "reference": item.get("reference"), "version": item.get("version"),
            "issued_at": item.get("issued_at"), "blocking": stage == auth.STAGE_AGREEMENT}


def _issued_pdf(item):
    doc = item.get("document") or {}
    content, _, _ = sap_loans.dms_content("sanction_doc", doc.get("doc_number"), doc.get("doc_version") or "00")
    return content


def _signed_pdf(item):
    doc = item.get("signed") or {}
    content, _, _ = sap_loans.dms_content("sanction_doc", doc.get("doc_number"), doc.get("doc_version") or "00")
    return content


# --- reading ---------------------------------------------------------------------------------------------------------
@bp.get("/vendors/me/agreements")
@auth.vendor_required(*VIEW_STAGES)
def list_my_agreements():
    try:
        items = central_agreements.items(g.vendor["vendor_id"], fresh=True)
    except sap_client.SapError as err:
        return _sap_down(err)
    stage = g.vendor["stage"]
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
        if not signed and (item.get("signed") or item.get("status") == "signed"):
            return _err(403, "unsigned_copy_unavailable", "The original unsigned copy is no longer available. Open the signed copy instead.")
        content = _signed_pdf(item) if signed else _issued_pdf(item)
    except sap_client.SapError as err:
        if err.code == "NOT_FOUND":
            return _err(404, "agreement_not_found", "This agreement was not found.")
        return _sap_down(err)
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
        code, token, verification_id = agreement_signing.issue_code(vid, item["agreement_id"], item["issued_sha256"], who["phone"])
    except SigningError as err:
        return _signing_error(err)
    except sap_client.SapError as err:
        return _sap_down(err)
    from portal.api.onboarding import phone_verification  # the shared WhatsApp sender (template fsverifyphone)
    import uuid
    try:
        phone_verification._send_whatsapp(who["phone"], code, f"agr-{uuid.uuid4().hex[:12]}")
    except phone_verification.CodeNotSent as err:
        # The one line that says why the signing code did not go out (the provider's own reason is logged just above it by the sender).
        log.warning("AGREEMENT_OTP_NOT_SENT vendor=%s agreement=%s to=%s status=%s: %s", vid, item["agreement_id"], agreement_signing.mask(who["phone"]), err.status, err.message)
        agreement_signing.release_resend_wait(verification_id)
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
    try:
        if not agreement_signing.allow("agr-preview", vid, agreement_signing.PREVIEWS_PER_HOUR):
            return _err(429, "rate_limited", "Too many previews. Please try again later.")
        png, _ = _signature(_body())
        item, who = _signable(agreement_id)
        issued = _issued_pdf(item)
        result = stamp.AgreementPdfSigner().sign(issued, block=stamp.block_from((item.get("signature_blocks") or {}).get("customer")),
                                                 signature_png=png, caption=_caption(who, _now_utc()), certificate=None)
    except SigningError as err:
        return _signing_error(err)
    except sap_client.SapError as err:
        return _sap_down(err)
    except ValueError as err:
        log.warning("Preview failed for agreement %s: %s", agreement_id, err)
        return _err(422, "agreement_file_unusable", "This agreement file cannot be signed online. Please contact support.")
    return _pdf_response(result.content, "preview.pdf", False)


@bp.post("/vendors/me/agreements/<agreement_id>/sign")
@auth.vendor_required(*SIGN_STAGES)
def sign(agreement_id):
    vid = g.vendor["vendor_id"]
    body = _body()
    try:
        if not agreement_signing.allow("agr-sign", vid, agreement_signing.SIGNS_PER_HOUR):
            return _err(429, "rate_limited", "Too many signing attempts. Please try again later.")
        # Cheap checks first, so a bad signature never costs the customer a new code.
        if body.get("details_confirmed") is not True:
            raise SigningError("details_not_confirmed", "Confirm the signer's details to sign.", 400)
        png, method = _signature(body)
        item, who = _signable(agreement_id)
        proof = agreement_signing.check_proof(vid, item["agreement_id"], body.get("proof_token"), item["issued_sha256"], who["phone"])
        issued = _issued_pdf(item)
        if hashlib.sha256(issued).hexdigest() != item["issued_sha256"]:
            log.error("Issued PDF of %s does not match the SHA-256 held in SAP", item["agreement_id"])
            raise SigningError("agreement_file_corrupt", "The agreement file could not be verified. Please try again later.", 502)
        customer = sap_loans.customer(vid) or {}
        signed_at = _now_utc()
        certificate = stamp.Certificate(
            reference=str(item.get("reference") or item["agreement_id"]), version=int(item.get("version") or 1),
            organisation=str(customer.get("vendor_legal_name") or ""), signer_name=who["name"], signer_designation=who["designation"],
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
    except sap_client.SapError as err:
        return _sap_down(err)
    except ValueError as err:
        log.warning("Signing failed for agreement %s: %s", agreement_id, err)
        return _err(422, "agreement_file_unusable", "This agreement file cannot be signed online. Please contact support.")

    signed_sha256 = hashlib.sha256(result.content).hexdigest()
    # The portal files the signed PDF in SAP DMS itself (category C65, type D05), once; SAP's T047 step then records it. An upload is never retried:
    # if the upload fails nothing was recorded, and if T047 is refused afterwards the filed document is orphaned and gets the DMS deletion flag.
    file_name = f"{item.get('reference') or item['agreement_id']}_signed.pdf".replace("/", "-")
    try:
        doc_number = sap_dms.upload_signed_agreement(file_name, result.content, description=str(item.get("reference") or item["agreement_id"]))
    except sap_client.SapError as err:
        log.warning("The signed copy of %s was not filed in DMS: %s %s", item["agreement_id"], err.code, err.detail)
        return _sign_failed("filing the signed PDF", err)
    evidence = build_evidence(vid, item, who, method, proof, signed_at, customer.get("email"), signed_sha256, doc_number, result.block_applied)
    try:
        sap_loans.post("agr_evidence", evidence)
    except sap_client.SapError as err:
        sap_dms.flag_for_deletion(doc_number)
        central_agreements.forget(vid)
        if err.code in ("OTP_PROOF_USED", "DUPLICATE_KEY"):
            code = "otp_required" if err.code == "OTP_PROOF_USED" else "agreement_already_signed"
            return _err(409, code, "This agreement changed while you were signing. Please review it again.")
        log.warning("The signed copy of %s was not recorded: %s %s", item["agreement_id"], err.code, err.detail)
        return _sign_failed("saving the signing record", err)
    # The signed copy is also filed in T015 (type D05): that row is what says "signed" to the Agreements page, the hold and the notices
    # (central_agreements). It follows the T047 row, never precedes it, so a refused signature leaves no D05 row behind. The signature is already
    # recorded, so a T015 failure does not undo it: it is logged for repair, and a row SAP already wrote (DUPLICATE_KEY) is fine.
    try:
        sap_loans.post("sanction_doc", signed_document_row(item, file_name, doc_number, signed_at, signed_sha256, len(result.content)))
    except sap_client.SapError as err:
        if err.code != "DUPLICATE_KEY":
            log.error("AGREEMENT_T015_NOT_WRITTEN agreement=%s doc=%s: %s %s", item["agreement_id"], doc_number, err.code, err.detail)
    # Then, as LAS Central did once a signature was recorded and now without it: the sanction goes to stage 20 (agreement signed) and the
    # collateral is sent to TPI for pledging, automatically. Best effort and never raises: the signature stands, a failure is logged
    # (PLEDGING_NOT_INITIATED) and the pledging request can be sent again (services/pledging.initiate checks TPI first).
    pledging.after_signature(vid, item["agreement_id"], signed_at.date().isoformat())
    log.info("Agreement %s signed by customer %s", item["agreement_id"], vid)
    central_agreements.forget(vid)
    signed = {"signed_at": evidence["SignedAt"], "signed_sha256": signed_sha256, "filename": file_name, "byte_size": len(result.content)}
    return jsonify(shape({**item, "status": "signed", "signed": signed}, auth.STAGE_ACTIVE)), 200


def signed_document_row(item, file_name, doc_number, signed_at, signed_sha256, size):
    """The T015 row (LasSanctionDocument) for the signed copy, shaped like the rows LAS and the portal wrote for earlier signed agreements
    (live SAP 2026-12-01): key company code + sr no + DMS document number, category C65, and Comments `type=D05 v<version> sha256=<hex>`,
    which is how central_agreements tells a signed copy from an offered one (D04)."""
    company_code, _, rest = str(item["agreement_id"]).partition("-")
    sr_no, _, version = rest.rpartition("-")
    return {
        "CompanyCode": company_code, "SrNo": sr_no, "DocNumber": str(doc_number), "DocVersion": "00", "DocCategory": "C65",
        "Description": "Loan Agreement (signed)", "FileName": str(file_name)[:200], "MimeType": "application/pdf", "FileSize": int(size),
        "DocDate": signed_at.date().isoformat(), "Comments": f"type={central_agreements.TYPE_SIGNED} v{item.get('version') or version} sha256={signed_sha256}",
    }


def build_evidence(vid, item, who, method, proof, signed_at, signed_by, signed_sha256, doc_number, block_applied):
    """The T047 row for one signature (plan §6.1). The signed copy is already in DMS (`doc_number`, no leading zeros): the row links it
    (SignedDocNumber); SAP then claims the code's proof once, moves the customer to Active and writes the agreement.signed event."""
    at = _iso_z(signed_at)
    company_code, _, rest = str(item["agreement_id"]).partition("-")
    sr_no, _, version = rest.rpartition("-")
    return {
        "AgreementId": item["agreement_id"], "CompanyCode": company_code, "SrNo": sr_no, "Version": str(item.get("version") or version),
        "CustomerId": str(vid), "SignedAt": at, "ReceivedAt": at, "SignedByUser": signed_by or "", "ClientIp": _client_ip(),
        "UserAgent": (request.headers.get("User-Agent") or "")[:400], "IssuedSha256": item["issued_sha256"], "SignedSha256": signed_sha256,
        "SignerName": who["name"], "SignerDesignation": who["designation"], "SignerMobileMasked": agreement_signing.mask(who["phone"]),
        "OtpChannel": "whatsapp", "OtpVerifiedAt": proof["verified_at"], "OtpProofId": proof["proof_id"], "SignatureMethod": method,
        # Edm.Boolean in SAP ($metadata 2026-12-01): the text "X" / "" was refused as a type error.
        "SignatureBlockApplied": bool(block_applied),
        # These two were swallowed by the comment above (so the T047 row had neither, and SAP did not move the sanction on after signing).
        "DetailsConfirmedAt": at, "SignedDocNumber": doc_number,
    }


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
        _, expiry = agreement_hold.state_for(g.vendor["vendor_id"], g.vendor.get("status"))
    except sap_client.SapError as err:
        return _sap_down(err)
    current = _current_signed(items)
    pending = next((i for i in items if i.get("status") == "sent"), None)
    renewal = (current or {}).get("renewal") or {"state": "none"}
    return jsonify({
        "agreement_id": (current or {}).get("agreement_id"), "reference": (current or {}).get("reference"),
        "end_date": (current or {}).get("end_date"), "expiry": expiry, "renewal": renewal,
        "can_request": bool(current) and pending is None and renewal.get("state") != "requested",
        "pending_agreement_id": (pending or {}).get("agreement_id"),
    }), 200


def _set_renewal(state, note=None):
    """Create or update the T048 row of the customer's current signed agreement (one open request per agreement)."""
    vid = g.vendor["vendor_id"]
    try:
        current = _current_signed(central_agreements.items(vid, fresh=True))
        if current is None:
            return _err(404, "agreement_not_found", "You have no signed agreement to renew.")
        agreement_id = current["agreement_id"]
        existing = sap_loans.rows("agr_renewal", f"AgreementId eq {sap_loans.q(agreement_id)}", top=1)
        at = _iso_z(_now_utc())
        if state == "requested":
            if existing and str(existing[0].get("State") or "").lower() == "requested":
                return jsonify({"accepted": True, "ignored": "already_requested"}), 200
            row = {"State": "requested", "RequestedAt": at, "Note": note or "", "WithdrawnAt": ""}
        else:
            if not existing or str(existing[0].get("State") or "").lower() != "requested":
                return jsonify({"accepted": True, "ignored": "not_requested"}), 200
            row = {"State": "WITHDRAWN", "WithdrawnAt": at}  # SAP writes agreement.renewal_withdrawn when it sees this
        if existing:
            sap_loans.patch("agr_renewal", f"(AgreementId={sap_loans.q(agreement_id)})", row, existing[0].get("@odata.etag") or "*")
        else:
            sap_loans.post("agr_renewal", {"AgreementId": agreement_id, **row})  # T048 has no customer column; SAP writes agreement.renewal_requested
    except sap_client.SapError as err:
        if err.code in ("DUPLICATE_KEY", "STALE_VERSION"):
            return _err(409, err.code.lower(), "This request changed. Please reload and try again.")
        return _sap_down(err)
    central_agreements.forget(vid)
    return jsonify({"accepted": True, "ignored": None}), 200


@bp.post("/vendors/me/renewal-request")
@auth.vendor_required(auth.STAGE_ACTIVE)
def request_renewal():
    return _set_renewal("requested", str(_body().get("note") or "").strip()[:NOTE_MAX])


@bp.delete("/vendors/me/renewal-request")
@auth.vendor_required(auth.STAGE_ACTIVE)
def cancel_renewal_request():
    return _set_renewal("withdrawn")
