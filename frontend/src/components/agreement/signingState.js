// The signing wizard's pure parts: which step is shown, and the OTP proof kept in sessionStorage so a refresh resumes at Sign.
export const STEPS = [
  { key: 'review', title: 'Review' },
  { key: 'verify', title: 'Verify' },
  { key: 'sign', title: 'Sign' },
]

// The step on screen is derived: asked for Sign but the proof has lapsed (or is missing) means Verify again.
export function displayedStep(step, proof, now) {
  if (step === 'sign' && !proofValid(proof, now)) return 'verify'
  return step
}

export const proofValid = (proof, now) => Boolean(proof?.token && proof.expiresAt > now)

// Whole seconds until `deadline` (ms), never negative.
export const secondsLeft = (deadline, now) => Math.max(0, Math.ceil(((deadline || 0) - now) / 1000))

export const formatCountdown = (seconds) => `${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, '0')}`

const proofKey = (id) => `agreement-signing-proof:${id}`

export function loadProof(id, now = Date.now()) {
  try {
    const stored = JSON.parse(sessionStorage.getItem(proofKey(id)))
    if (proofValid(stored, now)) return { token: stored.token, expiresAt: stored.expiresAt }
    sessionStorage.removeItem(proofKey(id))
  } catch { /* storage blocked or unreadable: no proof */ }
  return null
}

export function saveProof(id, proof) {
  try { sessionStorage.setItem(proofKey(id), JSON.stringify(proof)) } catch { /* storage blocked: kept in memory only */ }
}

export function clearProof(id) {
  try { sessionStorage.removeItem(proofKey(id)) } catch { /* storage blocked */ }
}
