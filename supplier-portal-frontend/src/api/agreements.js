// Agreement signing: the agreements, their PDFs, signing codes, signing / declining and renewals.
import { API_BASE_URL, agreementCall, agreementError, authFetch, jsonRequest, savePdf } from './client'

export async function getMyAgreements() {
  const body = await agreementCall('/vendors/me/agreements', undefined, 'Unable to load your agreements.')
  return Array.isArray(body) ? body : []
}

async function agreementPdfBlob(id, download) {
  let response
  try {
    response = await authFetch(`/vendors/me/agreements/${id}/pdf${download ? '?download=1' : ''}`)
  } catch {
    throw new Error('Unable to load the agreement. Please try again.')
  }
  if (!response.ok) throw await agreementError(response, 'Unable to load the agreement. Please try again.')
  return response.blob()
}

// A blob: URL for the PDF (the caller revokes it with URL.revokeObjectURL when done).
export async function fetchAgreementPdfUrl(id) {
  const blob = await agreementPdfBlob(id, false)
  return URL.createObjectURL(new Blob([blob], { type: 'application/pdf' }))
}

// Saves a PDF Blob under `fileName` through a temporary link.

export async function downloadAgreement(id, agreementNo) {
  savePdf(await agreementPdfBlob(id, true), `${agreementNo || `agreement-${id}`}.pdf`)
}

// The agreement as it will look once signed, built from what is filled in so far (nothing is saved). `final` adds the
// certificate page. Returns the PDF as a Blob.
export async function previewSignedAgreement(id, payload) {
  let response
  try {
    response = await authFetch(`/vendors/me/agreements/${id}/preview`, jsonRequest('POST', payload))
  } catch {
    throw new Error('Unable to load the preview. Please try again.')
  }
  if (!response.ok) throw await agreementError(response, 'Unable to load the preview. Please try again.')
  return response.blob()
}

export const sendAgreementCode =(id) => agreementCall(`/vendors/me/agreements/${id}/send-code`, { method: 'POST' }, 'Unable to send the code. Please try again.')

// Whether the emailed code was confirmed - by typing it, or by opening the link in the same email. Polled while the code is pending.
export const getAgreementCodeStatus = (id) => agreementCall(`/vendors/me/agreements/${id}/code-status`, undefined, 'Unable to check the verification status.')

export const verifyAgreementCode = (id, otp) => agreementCall(`/vendors/me/agreements/${id}/verify-code`, jsonRequest('POST', { otp }), 'Unable to verify the code. Please try again.')

export const signAgreement = (id, payload) => agreementCall(`/vendors/me/agreements/${id}/sign`, jsonRequest('POST', payload), 'Unable to sign the agreement. Please try again.')

// `fields` (the details to change) goes with atStep 'review': that is a change request for the checker, not a plain decline.
export const declineAgreement = (id, reason, atStep = 'sign', fields = undefined) => agreementCall(`/vendors/me/agreements/${id}/decline`, jsonRequest('POST', { reason, at_step: atStep, ...(fields ? { fields } : {}) }), 'Unable to send your response. Please try again.')

// Public (no login): is this agreement number and fingerprint a genuine signed agreement?
export async function verifyAgreementPublic(no, h) {
  const params = new URLSearchParams({ no: no || '', h: h || '' })
  let response
  try {
    response = await fetch(`${API_BASE_URL}/agreements/verify?${params}`)
  } catch {
    throw new Error('Unable to reach the verification service. Please try again.')
  }
  const body = await response.json().catch(() => null)
  if (!response.ok) {
    const error = new Error(body?.error || 'Unable to verify the agreement. Please try again.')
    error.status = response.status
    error.body = body
    throw error
  }
  return body || { valid: false }
}

// Renewal request (an ending or ended agreement): the window and any open request / last outcome, asking, and cancelling.
export const getRenewal = () => agreementCall('/vendors/me/renewal', undefined, 'Unable to load your renewal details.')
export const requestRenewal = (payload) => agreementCall('/vendors/me/renewal-request', jsonRequest('POST', payload), 'Unable to send your request. Please try again.')
export const cancelRenewal = () => agreementCall('/vendors/me/renewal-request', { method: 'DELETE' }, 'Unable to cancel your request. Please try again.')

// The agreement PDF as a Blob (the reading view makes its own blob: URL and reads the page count from it).
export const fetchAgreementPdfBlob = (id) => agreementPdfBlob(id, false)

// ---- My loans -------------------------------------------------------------------------------------------------------
// The customer's loan journey as LAS carries it out (the backend reads it from LAS): steps, sanctions, drawdowns and
// invoices. Before onboarding is approved it is an empty journey ({ onboarded: false }).
