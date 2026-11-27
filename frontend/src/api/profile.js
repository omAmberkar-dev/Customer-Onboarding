// Change requests during review and profile update requests once active.
import { agreementCall, authFetch, jsonRequest } from './client'

async function changeRequestCall(path, options, fallback) {
  const response = await authFetch(`/vendors/me/change-request${path}`, options)
  const body = await response.json().catch(() => null)
  if (!response.ok) throw new Error(body?.error || fallback)
  return body
}

export async function getChangeRequestFields() {
  const body = await changeRequestCall('/fields', undefined, 'Unable to load the fields you can change.')
  return Array.isArray(body?.fields) ? body.fields : []
}

export const requestChanges = (fields) => changeRequestCall('', jsonRequest('POST', { fields }), 'Unable to send your request. Please try again.')

export const cancelChangeRequest = () => changeRequestCall('/cancel', { method: 'POST' }, 'Unable to cancel your request. Please try again.')

// Public India Post directory. Only the 6-digit PIN code is sent. A PIN code resolves to one district, which
// is used for both City and District / County (the directory has no separate city), and both stay editable.

export const UPDATE_REQUESTS_CHANGED_EVENT = 'update-requests-changed'

export async function createUpdateRequest(vendorId, details) {
  const response = await authFetch('/vendors/update-requests', jsonRequest('POST', { vendor_id: vendorId, details }))
  const body = await response.json().catch(() => null)

  if (!response.ok) {
    // `code` is "details_locked" when details can no longer change (after disbursement, or LAS cannot confirm it).
    const error = new Error(body?.error || 'Unable to send the update request.')
    error.status = response.status
    error.code = body?.code
    throw error
  }

  window.dispatchEvent(new Event(UPDATE_REQUESTS_CHANGED_EVENT))
  return body
}

// The customer's field rules (T040 via the backend): [{ field_key, label, group, locked_for_customer, editable_by_customer }], or
// null when the route does not answer yet, so the screens fall back to their built-in field map.
export async function getFieldRules() {
  try {
    const response = await authFetch('/vendors/me/field-rules')
    if (!response.ok) return null
    const body = await response.json().catch(() => null)
    return Array.isArray(body) ? body : Array.isArray(body?.rules) ? body.rules : null
  } catch { return null }
}

export async function getUpdateRequests(vendorId) {
  const params = new URLSearchParams({ vendor_id: String(vendorId) })
  const response = await authFetch(`/vendors/update-requests?${params}`)
  const body = await response.json().catch(() => null)

  if (!response.ok) {
    throw new Error(body?.error || 'Unable to load update requests.')
  }

  return Array.isArray(body) ? body : []
}

// Whether the customer's details may be changed now: { allowed, reason }. Only before loan disbursement; when LAS cannot
// confirm that, not allowed (change_requests_review.py).
export const getUpdateEligibility = () =>
  agreementCall('/vendors/me/update-requests/eligibility', undefined, 'Unable to check whether your details can be changed right now.')
