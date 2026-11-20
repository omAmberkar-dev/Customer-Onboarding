// Whether LAS holds the Demat and Bank details the customer needs before they apply (customer_readiness.py), and how they send them.
import { agreementCall, authFetch, jsonRequest } from './client'

// { demat: { ready, missing: [{ key, label }], request }, bank: { ... }, unavailable }. `request` is null or LAS's latest request for that
// kind: { id, status: Requested | Applied | Declined, requestedAt, remark }. unavailable = LAS could not say; then both kinds read as ready.
export const getReadiness = () => agreementCall('/vendors/me/readiness', undefined, 'Your details can’t be checked right now. Please try again.')

// kind: 'demat' | 'bank'; values: { <LAS key>: text }. Resolves { request }. LAS's own refusal words (400 / 409) are the thrown error's message.
export const submitDetailsRequest = ({ kind, values }) => agreementCall('/vendors/me/details-requests', jsonRequest('POST', { kind, values }), 'Your details could not be sent right now. Please try again in a little while.')

const VERIFY_DOWN = 'Verification is unavailable right now. Please try again shortly.'

// The Demat ID's Verify in the Update Your Demat Details dialog: the onboarding form's lookup (verifyIdentity('DEMAT', ...)) on the route an
// ACTIVE customer may call. Resolves { verified, message, fill?: { dp_id, bo_id, depository } }; a bad ID (400) or a service that is down (503, or
// no answer) rejects with the plain message, and `unavailable` true on the error when the service could not be reached.
export async function verifyDematId(value) {
  let response
  try {
    response = await authFetch('/vendors/me/readiness/verify-demat', jsonRequest('POST', { value }))
  } catch {
    throw Object.assign(new Error(VERIFY_DOWN), { unavailable: true })
  }
  const body = await response.json().catch(() => null)
  if (response.status === 400) throw Object.assign(new Error(body?.message || body?.error || VERIFY_DOWN), { status: 400 })
  if (!response.ok || typeof body?.verified !== 'boolean') throw Object.assign(new Error(body?.message || body?.error || VERIFY_DOWN), { status: response.status, unavailable: true })
  return body
}
