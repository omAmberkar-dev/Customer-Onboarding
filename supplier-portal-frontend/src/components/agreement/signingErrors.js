// Plain-language messages for every error code the agreement endpoints return (supplier-portal-backend/portal/api/agreements.py).
const plural = (count, unit) => `${count} ${unit}${Number(count) === 1 ? '' : 's'}`

// After these the agreement on screen is out of date and the list is reloaded.
export const STALE_CODES = ['agreement_superseded', 'agreement_reissued', 'agreement_not_found']

// Why an agreement cannot be signed online (signing.reason).
export const SIGNING_REASONS = {
  signatory_details_missing: 'The signatory’s name or designation is missing on this agreement. Please contact support so we can correct it.',
  signatory_mobile_missing: 'There is no mobile number for the signatory on this agreement. Please contact support to add it.',
  document_unavailable: 'This agreement document is not available for signing yet. Please try again later or contact support.',
  not_awaiting_signature: 'This agreement is not waiting for your signature.',
}

const MESSAGES = {
  otp_resend_wait: (body) => (body?.retry_after_seconds ? `Please wait ${plural(body.retry_after_seconds, 'second')} before asking for another code.` : 'Please wait a moment before asking for another code.'),
  mobile_verification_unavailable: () => 'We couldn’t send a code by WhatsApp right now. Please try again in a minute.',
  signatory_mobile_missing: () => SIGNING_REASONS.signatory_mobile_missing,
  signatory_details_missing: () => SIGNING_REASONS.signatory_details_missing,
  agreement_already_signed: () => 'This agreement has already been signed.',
  agreement_superseded: () => 'A newer version of this agreement has replaced this one. Please review the latest version.',
  agreement_reissued: () => 'This agreement was updated while you were signing. Please review it again.',
  invalid_otp: (body) => (typeof body?.attempts_remaining === 'number' ? `That code is not correct. ${plural(body.attempts_remaining, 'attempt')} left.` : 'That code is not correct.'),
  otp_expired: () => 'That code has expired. Please request a new one.',
  otp_attempts_exceeded: () => 'Too many incorrect attempts. Please request a new code.',
  otp_required: () => 'Your verification has expired. Please verify your mobile number again to sign.',
  invalid_signature: () => 'We couldn’t use that signature. Please draw, type or upload it again.',
  invalid_signature_method: () => 'Choose how to sign: draw, type or upload.',
  details_not_confirmed: () => 'Please confirm the statement above to sign.',
  rate_limited: () => 'Too many attempts. Please try again later.',
  las_unavailable: () => 'LAS is not reachable right now, so nothing was recorded. Please try again.',
  temporarily_unavailable: () => 'Signing is unavailable right now. Please try again.',
  las_refused: () => 'LAS could not record your signature. Please contact support.',
  agreement_file_unusable: () => 'This agreement file cannot be signed online. Please contact support.',
  agreement_not_found: () => 'This agreement was not found. It may have been replaced.',
}

export function signingMessage(error) {
  const make = MESSAGES[error?.code]
  if (make) return make(error.body)
  return error?.message || 'Something went wrong. Please try again.'
}
