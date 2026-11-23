// Signing in (with the server's security code), the customer's profile, and changing the password.
import { API_BASE_URL, agreementCall, authFetch, jsonRequest } from './client'

export async function getLoginCaptcha() {
  const response = await fetch(`${API_BASE_URL}/vendors/captcha`, { cache: 'no-store' })
  const body = await response.json().catch(() => null)
  if (!response.ok || !body?.captcha_id || !body?.image) throw new Error('The security code could not be loaded. Please try again.')
  return body
}

// Signs in with the security code as read from the image (`captcha`) and its id: the server refuses a sign-in without
// them (400, code "captcha_invalid").
export async function loginVendor(email, password, captchaId, captcha) {
  const response = await fetch(`${API_BASE_URL}/vendors/login`, jsonRequest('POST', { email, password, captcha_id: captchaId, captcha }))

  const body = await response.json().catch(() => null)

  if (response.status !== 200) {
    const error = new Error(
      response.status === 401
        ? 'Invalid email or password.'
        : response.status === 429
          ? 'Too many failed attempts. Please wait a few minutes and try again.'
          : body?.error || body?.message || 'Unable to sign in. Please try again.',
    )
    error.status = response.status
    error.code = body?.code
    error.body = body
    throw error
  }

  const session = body?.data ?? body

  if (!session?.vendor_id || !session?.token) {
    const error = new Error('The login response did not include a session.')
    error.status = 502
    throw error
  }

  return session
}

// The signed-in vendor's own record, with their lifecycle `stage` and, if the application was returned, the
// open `rejection` (reasons and flagged fields).
export async function getVendorProfile() {
  const response = await authFetch('/vendors/me')
  const body = await response.json().catch(() => null)

  if (!response.ok) {
    throw new Error(body?.error || 'Unable to load customer details.')
  }

  return body
}

// Signup: a verified email and a phone number. The backend emails the login credentials.

export const changePassword = (currentPassword, newPassword) => agreementCall('/vendors/me/password', jsonRequest('POST', { current_password: currentPassword, new_password: newPassword }), 'Unable to change your password. Please try again.')
