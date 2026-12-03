import { AlertCircle, CircleCheck } from 'lucide-react'

// What shows inside a field that is checked with an outside service (PAN, GSTIN, Aadhaar, Udyam, bank account, Demat ID, a phone number).
// There is no Verify button: the check starts on its own once the value passes the form's own checks (hooks/useAutoVerify.js).
//   'busy'       a plain spinner, while the answer is awaited
//   'verified'   a green tick in a circle
//   'unverified' an amber alert (a phone number that is not the one that was verified)
// The mark is pinned to the right edge inside the box (.vr-vmark, vendorRequest.css) and takes no width of its own: the field is as wide as
// it always was. Put it inside the box's `.relative` wrapper with the `has-vmark` class, which keeps the typed text clear of it.
export function VerifyMark({ state, shifted = false }) {
  if (!state) return null
  const className = `vr-vmark vr-vmark--${state}${shifted ? ' vr-vmark--shifted' : ''}`
  if (state === 'busy') return <span className={className} role="status" aria-label="Verifying" title="Verifying…"><i className="vr-spinner" aria-hidden="true" /></span>
  if (state === 'verified') return <span className={className} role="img" aria-label="Verified" title="Verified"><CircleCheck size={18} aria-hidden="true" /></span>
  return <span className={className} role="status" aria-label="Not verified" title="Not verified"><AlertCircle size={18} aria-hidden="true" /></span>
}

// The mark for a value that is verified before the form opens (the sign-up e-mail).
export const VERIFIED_MARK = <VerifyMark state="verified" />
