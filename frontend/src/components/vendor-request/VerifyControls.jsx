import { AlertCircle, BadgeCheck, Search } from 'lucide-react'
import Loader from '../common/Loader'

// The controls beside a field that is checked with an outside service: a Verify button, then a Verified chip once it passes.
export const VERIFIED_CHIP = (
  <span className="vr-verified">
    <BadgeCheck size={14} /> Verified
  </span>
)

// The phone number is not (or no longer) the one that was verified: a changed number has not been checked.
export const NOT_VERIFIED_CHIP = (
  <span className="vr-unverified" role="status">
    <AlertCircle size={14} /> Not verified
  </span>
)

export function VerifyButton({ onClick, busy, disabled, label }) {
  return (
    <>
      <button type="button" onClick={onClick} disabled={busy || disabled} className="vr-verify-btn" aria-label={label}>
        <Search size={14} />
        Verify
      </button>
      {busy && <Loader />}
    </>
  )
}
