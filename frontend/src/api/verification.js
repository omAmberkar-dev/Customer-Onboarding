// Identity and contact checks: GSTIN / PAN / Aadhaar verification, PIN code lookup, email and PAN availability,
// email and phone verification codes.
import { API_BASE_URL, SHARED_SERVICES_URL, authFetch, jsonRequest } from './client'

const GST_VERIFY_API_URL = `${SHARED_SERVICES_URL}/api/verify`
export const INVOICE_PREVIEW_API_URL = `${SHARED_SERVICES_URL}/api/invoice/preview-url`

// Legacy GSTIN lookup straight against the shared service. Only used when VITE_VERIFICATION_MODE=legacy; otherwise
// verifyIdentity() below is used.
export async function verifyGstin(gstin) {
  const params = new URLSearchParams({ gstin })
  const response = await fetch(`${GST_VERIFY_API_URL}?${params}`)
  const body = await response.json().catch(() => null)

  if (!response.ok || !body?.success || !body?.valid || !body?.data) {
    throw new Error(body?.message || body?.error || 'GSTIN could not be verified.')
  }

  return body
}

// The services the onboarding form can verify right now (['PAN', 'GSTIN', 'AADHAAR', 'DEMAT', 'UDYAM'?]): Udyam is listed only
// once FS TPI's Udyam URL is configured on the server.
export async function getVerificationServices() {
  const response = await authFetch('/vendors/verify', { method: 'GET' })
  const body = await response.json().catch(() => null)
  if (!response.ok || !Array.isArray(body?.services)) throw new Error('Verification services could not be read.')
  return body.services.map((s) => String(s).toUpperCase())
}

// Verifies a PAN, GSTIN, Aadhaar number, Udyam number or Demat ID through our backend (service is 'PAN', 'GSTIN', 'AADHAAR', 'UDYAM' or 'DEMAT'). `context` is the
// other tax ids in the form ({ pan, gstin }) so the backend can check the PAN belongs to the GSTIN. Resolves to
// { verified, message, fill?, pan_verified? }; a verification that is down or times out rejects, which blocks the form.
export async function verifyIdentity(service, value, context = {}) {
  let response
  try {
    response = await authFetch(`/vendors/verify/${service.toLowerCase()}`, jsonRequest('POST', { value, ...context }))
  } catch {
    throw new Error('Verification is unavailable right now. Please try again shortly.')
  }
  const body = await response.json().catch(() => null)
  if (response.status === 400 || response.status === 503) throw new Error(body?.message || body?.error || 'Verification is unavailable right now. Please try again shortly.')
  if (!response.ok || typeof body?.verified !== 'boolean') throw new Error(body?.error || 'Verification is unavailable right now. Please try again shortly.')
  return body
}

// "Request changes" while the application is under review: the fields a vendor can ask to change ([{ field_key,
// field_label, section }]), sending the request (which tells the maker or checker), and withdrawing it again.

const PINCODE_API_URL = 'https://api.postalpincode.in/pincode'
const pincodeCache = new Map()

// Resolves to { city, district, state, country }, or null when the PIN code is not in the directory. Throws if the lookup
// itself fails (offline, timeout), so the caller can tell "unknown PIN" from "could not check".
export async function lookupPincode(pincode) {
  if (pincodeCache.has(pincode)) return pincodeCache.get(pincode)

  const response = await fetch(`${PINCODE_API_URL}/${pincode}`, { signal: AbortSignal.timeout(8000) })
  if (!response.ok) throw new Error('PIN code lookup failed.')
  const body = await response.json().catch(() => null)
  const entry = Array.isArray(body) ? body[0] : null
  if (!entry) throw new Error('PIN code lookup failed.')

  const office = entry.Status === 'Success' ? entry.PostOffice?.find((item) => item?.District) : null
  const district = String(office?.District || '').trim()
  const result = district ? { city: district, district, state: String(office.State || '').trim(), country: String(office.Country || '').trim() } : null
  pincodeCache.set(pincode, result)
  return result
}

// documents is { [typeKey]: File[] }; each type goes up under its own form field name.
// `append` adds to what is uploaded for a type that takes several files; by default a type's new files replace its earlier ones.

async function checkExists(path, payload, errorMessage) {
  const response = await authFetch(`/vendors/${path}`, jsonRequest('POST', payload))

  const body = await response.json().catch(() => null)
  // A 503 for the PAN means SAP could not be asked (pan_registry): its own words say so, and the form stays stopped.
  if (!response.ok) {
    // `fromServer`: the backend's own words (the PAN check names why it could not ask SAP); the form shows them, not a generic line.
    throw Object.assign(new Error(body?.error || errorMessage), { fromServer: Boolean(body?.error) })
  }
  return Boolean(body?.exists)
}

export async function checkEmailExists(email) {
  return checkExists('check-email', { email: email.trim().toLowerCase() }, 'Failed to verify email address')
}

export async function checkPanExists(pan) {
  return checkExists('check-pan', { pan: pan.trim().toUpperCase() }, 'Failed to verify PAN')
}

// Email verification goes through our backend, which relays to the shared service; phone verification is run by
// our backend itself (the code goes out over WhatsApp). Failures carry `status`, `body` (the JSON answer) and, for
// a 429, `retryAfter` seconds.
async function emailVerificationRequest(path, options, fallbackMessage, kind = 'email-verification') {
  let response
  try {
    response = await fetch(`${API_BASE_URL}/vendors/${kind}${path}`, options)
  } catch {
    throw new Error(fallbackMessage)
  }

  const body = await response.json().catch(() => null)
  if (!response.ok) {
    const error = new Error(body?.message || body?.error || fallbackMessage)
    error.status = response.status
    error.body = body
    error.retryAfter = Number(body?.retry_after ?? response.headers.get('Retry-After')) || 0
    throw error
  }
  return body
}

const jsonPost = (payload) => jsonRequest('POST', payload)

export function sendEmailVerification(email, recipientName) {
  return emailVerificationRequest('/send', jsonPost({ email: email.trim().toLowerCase(), recipient_name: recipientName || undefined }), 'Unable to send the verification email. Please try again.')
}

export function verifyEmailOtp(verificationId, otp) {
  return emailVerificationRequest('/verify-otp', jsonPost({ verification_id: verificationId, otp }), 'Unable to verify the code. Please try again.')
}

export function getEmailVerificationStatus(verificationId) {
  return emailVerificationRequest(`/${encodeURIComponent(verificationId)}/status`, undefined, 'Unable to check the verification status.')
}

// `phone` is the full number with its country code, e.g. "+919998832823".
export function sendPhoneVerification(phone) {
  return emailVerificationRequest('/send', jsonPost({ phone }), 'Unable to send the verification code. Please try again.', 'phone-verification')
}

export function verifyPhoneOtp(verificationId, otp) {
  return emailVerificationRequest('/verify-otp', jsonPost({ verification_id: verificationId, otp }), 'Unable to verify the code. Please try again.', 'phone-verification')
}

// ---- Vendor agreement signing -------------------------------------------------------------------------------------
