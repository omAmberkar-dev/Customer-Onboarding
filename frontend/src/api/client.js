// The HTTP core every API module uses: the backend address, the session token, authenticated fetch, JSON
// bodies and one error shape (status, body, retryAfter).

// The backend's address (VITE_API_BASE_URL, set at build time). Without it the calls go to this site's own origin, which
// is right only when the backend is served under the same host; a production build says so in the console.
export const API_BASE_URL = String(import.meta.env.VITE_API_BASE_URL || '').replace(/\/+$/, '')
if (!API_BASE_URL && import.meta.env.PROD) console.error('VITE_API_BASE_URL was not set when this build was made: API calls go to this site itself.')
// Deployed shared-services API (GSTIN verification, invoice preview links; email and OCR are called by the backend).
export const SHARED_SERVICES_URL = (import.meta.env.VITE_SHARED_SERVICES_URL || 'https://fs-quad-shared.azurewebsites.net').replace(/\/+$/, '')

const AUTH_KEY = 'vendor-onboarding-auth'
// Fired when the server says the session is no longer valid, so the app can sign the vendor out.
export const AUTH_EXPIRED_EVENT = 'vendor-auth-expired'
const SESSION_EXPIRED_KEY = 'vendor-session-expired'

function sessionToken() {
  // This tab's session only (context/AuthContext.jsx keeps it in sessionStorage).
  try { return JSON.parse(sessionStorage.getItem(AUTH_KEY))?.token || '' } catch { return '' }
}

// fetch() against our backend with the vendor's session token attached.
export async function authFetch(path, options = {}) {
  const token = sessionToken()
  const response = await fetch(`${API_BASE_URL}${path}`, {
    ...options,
    credentials: 'include', // the remember-me cookie (HttpOnly) travels with the request
    headers: { ...options.headers, ...(token ? { Authorization: `Bearer ${token}` } : {}) },
  })
  if (response.status === 401 && token) {
    // Remembered for the login page, which says why the customer is back there (a session from before a cutover, an expired one).
    try { sessionStorage.setItem(SESSION_EXPIRED_KEY, '1') } catch { /* storage blocked: the notice is simply not shown */ }
    window.dispatchEvent(new Event(AUTH_EXPIRED_EVENT))
  }
  return response
}

// True after a session was ended by the server (401): the login page shows "please sign in again", then clears it. Reading
// does not clear it, so a double render (StrictMode) still shows the notice.
export function sessionExpiredNotice() {
  try { return sessionStorage.getItem(SESSION_EXPIRED_KEY) === '1' } catch { return false }
}
export function clearSessionExpiredNotice() {
  try { sessionStorage.removeItem(SESSION_EXPIRED_KEY) } catch { /* storage blocked */ }
}

export const jsonRequest = (method, payload) => ({
  method,
  headers: { 'Content-Type': 'application/json' },
  body: JSON.stringify(payload),
})

// Every failure throws Error(body.error) with `status`, `body`, `code` (the backend's error code) and, for a 429, `retryAfter` seconds.
export async function agreementError(response, fallback) {
  const body = await response.json().catch(() => null)
  const error = new Error(body?.error || body?.message || fallback)
  error.status = response.status
  error.body = body
  error.code = body?.code || ''
  error.retryAfter = Number(body?.retry_after ?? response.headers.get('Retry-After')) || 0
  return error
}

export async function agreementCall(path, options, fallback) {
  let response
  try {
    response = await authFetch(path, options)
  } catch {
    throw new Error(fallback)
  }
  if (!response.ok) throw await agreementError(response, fallback)
  return response.json().catch(() => ({}))
}

// A read from LAS (through the backend) that tries once more, after a short pause, when LAS could not be reached (503,
// or no answer at all) before giving up: a LAS that is restarting or slow for a moment then never shows the customer
// "can't be loaded". Only for reads; any other refusal (401, 404, 422 ...) is shown at once.
const LAS_RETRY_MS = 1500
export async function lasRead(path, fallback) {
  try {
    return await agreementCall(path, undefined, fallback)
  } catch (error) {
    if (error.status && error.status !== 503 && error.status !== 502 && error.status !== 504) throw error
    await new Promise((resolve) => setTimeout(resolve, LAS_RETRY_MS))
    return agreementCall(path, undefined, fallback)
  }
}

// The vendor's agreements (sent and signed only), newest first.

export function savePdf(blob, fileName) {
  const url = URL.createObjectURL(new Blob([blob], { type: 'application/pdf' }))
  const link = document.createElement('a')
  link.href = url
  link.download = fileName
  document.body.appendChild(link)
  link.click()
  link.remove()
  setTimeout(() => URL.revokeObjectURL(url), 10000)
}
