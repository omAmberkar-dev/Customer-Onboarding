// Customer agreements, issued by LAS Central (the portal stores none): the list, their PDFs, the WhatsApp-OTP signing
// steps and renewal requests. Every failure throws the error from client.agreementError (`code`, `status`, `body`).
import { agreementCall, agreementError, authFetch, jsonRequest, savePdf } from './client'

const base = (id) => `/vendors/me/agreements/${encodeURIComponent(id)}`

// { items: [...], stage }: every agreement Central holds for the customer, newest first.
export async function listAgreements() {
  const body = await agreementCall('/vendors/me/agreements', undefined, 'Unable to load your agreements.')
  return { items: Array.isArray(body?.items) ? body.items : [], stage: body?.stage || null }
}

// Just the agreements (for screens that only check whether one is waiting to be signed).
export async function getMyAgreements() {
  return (await listAgreements()).items
}

async function pdfBlob(path, fallback, options) {
  let response
  try {
    response = await authFetch(path, options)
  } catch {
    throw new Error(fallback)
  }
  if (!response.ok) throw await agreementError(response, fallback)
  return new Blob([await response.blob()], { type: 'application/pdf' })
}

const documentPath = (id, signed, download) => `${base(id)}/${signed ? 'signed-document' : 'document'}${download ? '?download=1' : ''}`

// A blob: URL for the issued (or, with `signed`, the signed) PDF. The caller revokes it with URL.revokeObjectURL.
export async function fetchAgreementDocumentUrl(id, { signed = false } = {}) {
  return URL.createObjectURL(await pdfBlob(documentPath(id, signed, false), 'Unable to load the agreement. Please try again.'))
}

export async function downloadAgreementDocument(id, { signed = false, filename = '' } = {}) {
  const blob = await pdfBlob(documentPath(id, signed, true), 'Unable to download the agreement. Please try again.')
  savePdf(blob, filename || `${id}${signed ? '_signed' : ''}.pdf`)
}

// { sent_to, expires_in_seconds, resend_after_seconds, attempts_allowed, otp_token }
export const sendSigningOtp = (id) => agreementCall(`${base(id)}/signing/otp`, { method: 'POST' }, 'Unable to send the code. Please try again.')

// { verified, valid_for_seconds, proof_token }
export const verifySigningOtp = (id, { otp, otpToken }) => agreementCall(`${base(id)}/signing/otp/verify`, jsonRequest('POST', { otp, otp_token: otpToken }), 'Unable to verify the code. Please try again.')

// The agreement stamped with this signature (nothing is kept), as a PDF Blob.
export const previewSignedAgreement = (id, { signature, method }) => pdfBlob(`${base(id)}/signing/preview`, 'Unable to load the preview. Please try again.', jsonRequest('POST', { signature, method }))

// The updated agreement once LAS has recorded the signature.
export const signAgreement = (id, { signature, method, proofToken }) => agreementCall(`${base(id)}/sign`, jsonRequest('POST', { signature, method, details_confirmed: true, proof_token: proofToken }), 'Unable to sign the agreement. Please try again.')

// Renewal (active customers): { agreement_id, reference, end_date, expiry, renewal: {state, requested_at}, can_request, pending_agreement_id }.
export const getRenewal = () => agreementCall('/vendors/me/renewal', undefined, 'Unable to load your renewal details.')
export const requestRenewal = ({ note = '' } = {}) => agreementCall('/vendors/me/renewal-request', jsonRequest('POST', note.trim() ? { note: note.trim() } : {}), 'Unable to send your request. Please try again.')
export const cancelRenewal = () => agreementCall('/vendors/me/renewal-request', { method: 'DELETE' }, 'Unable to withdraw your request. Please try again.')
