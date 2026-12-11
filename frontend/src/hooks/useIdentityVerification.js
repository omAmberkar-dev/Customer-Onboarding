import { useCallback, useEffect, useRef, useState } from 'react'
import { getVerificationServices, verifyIdentity } from '../api/vendorApi'
import { aadhaarDigits } from '../utils/formatters'
import { isoDate, panOptional, udyamApplies } from '../data/vendorTypes'

// 'new' verifies PAN, GSTIN and Aadhaar through our backend (the third-party verification API) and blocks the form
// until they pass. 'legacy' goes back to the old GSTIN lookup against the shared service with no PAN / Aadhaar checks.
// Switch with VITE_VERIFICATION_MODE=legacy.
export const VERIFICATION_MODE = import.meta.env.VITE_VERIFICATION_MODE === 'legacy' ? 'legacy' : 'new'

const SHAPES = {
  PAN: { label: 'PAN', normalise: (value) => String(value ?? '').trim().toUpperCase(), pattern: /^[A-Z]{5}[0-9]{4}[A-Z]$/ },
  GSTIN: { label: 'GSTIN', normalise: (value) => String(value ?? '').trim().toUpperCase(), pattern: /^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z]$/ },
  AADHAAR: { label: 'Aadhaar Number', normalise: aadhaarDigits, pattern: /^[2-9]\d{11}$/ },
  // A registered MSME's Udyam number, verified with FS TPI (2026-11-19): UDYAM-<state>-<district>-<7 digits>, spaces dropped.
  UDYAM: { label: 'Udyam Registration Number', normalise: (value) => String(value ?? '').replace(/\s/g, '').toUpperCase(), pattern: /^UDYAM-[A-Z]{2}-\d{2}-\d{7}$/, example: 'UDYAM-MH-26-0012345' },
  // The bank account number (2026-11-23), verified with FS TPI. Optional on the form (it is only needed for a drawdown): checked only when filled in.
  BANK: { label: 'Bank Account Number', normalise: (value) => String(value ?? '').replace(/\D/g, ''), pattern: /^\d{6,17}$/ },
}
const FORM_FIELD = { PAN: 'pan', GSTIN: 'gstin', AADHAAR: 'aadhaar', UDYAM: 'udyamNumber', BANK: 'accountNumber' }
// A bank account is verified against the holder name, IFSC and PAN entered with it, so changing any of them drops the verification too.
const bankKey = (form) => [SHAPES.BANK.normalise(form.accountNumber), String(form.ifsc ?? '').trim().toUpperCase(), String(form.accountHolderName ?? '').trim().toUpperCase(), String(form.pan ?? '').trim().toUpperCase()].join('|')
const keyOf = (service, form) => (service === 'BANK' ? (SHAPES.BANK.normalise(form.accountNumber) ? bankKey(form) : '') : SHAPES[service].normalise(form[FORM_FIELD[service]]))
// Whether the value in the form is complete enough to be sent for checking: its own shape. A bank account needs nothing else: sent alone it is
// looked up, and FS TPI answers with the IFSC, holder name, bank and branch that go with it. Nothing is sent, and nothing is said, for a value
// that is still being typed.
const isComplete = (service, form) => SHAPES[service].pattern.test(SHAPES[service].normalise(form[FORM_FIELD[service]]))
// Which services are asked for on which step of the form: the bank account is on the bank step, the rest on the customer information step.
const STEP_SERVICES = { 1: ['PAN', 'GSTIN', 'AADHAAR', 'UDYAM'], 2: ['BANK'] }
// Verified only once the server says it can be (GET /vendors/verify): FS TPI has no Udyam endpoint until its URL is configured,
// and until then the Udyam number is neither verified nor waited on.
const OPTIONAL = ['UDYAM', 'BANK']
const SERVICES = Object.keys(SHAPES)

const EMPTY = { PAN: '', GSTIN: '', AADHAAR: '', UDYAM: '', BANK: '' }

// Tracks which PAN / GSTIN / Aadhaar values have passed verification. A value counts as verified only while the field
// still holds exactly that value, so editing a verified field drops it back to unverified. `values` is the form's
// current values. Lives on the page (not on step 1) so the verified state survives moving between steps.
// `trusted` is the values of an application that was already submitted and sent back for correction: they passed
// verification when it was submitted, so whatever the vendor does not change stays verified.
// `restore` is for a saved draft: the values saved in it are checked again once, in the background, so the form comes back as it
// was left (what was verified stays verified) without pressing Verify again. Nothing in the form is changed by that check.
export default function useIdentityVerification(values, trusted = null, restore = false) {
  const enabled = VERIFICATION_MODE === 'new'
  const [verified, setVerified] = useState(() => {
    if (!trusted) return EMPTY
    return Object.fromEntries(SERVICES.map((service) => {
      const value = SHAPES[service].normalise(trusted[FORM_FIELD[service]])
      return [service, SHAPES[service].pattern.test(value) ? keyOf(service, trusted) : '']
    }))
  })
  const [busy, setBusy] = useState({})
  const [failures, setFailures] = useState({}) // service -> { value, message }, shown while the field still holds that value
  // What the last Aadhaar check said about the date of birth sent with it: { aadhaar, dob, match } (match true / false, or null
  // when the record gives no date of birth to compare). The recorded date itself never reaches the browser.
  const [birth, setBirth] = useState(null)
  // The optional services the server can verify now (UDYAM once configured); none until it has said so.
  const [optional, setOptional] = useState([])
  // The list is read once; the restore below waits for it too (it needs to know whether Udyam and the bank account can be checked).
  const servicesRead = useRef(Promise.resolve(null))
  useEffect(() => {
    if (!enabled) return undefined
    let live = true
    // Unreadable (an older backend, a network fault): no optional service, so nothing extra is shown or waited on.
    servicesRead.current = Promise.resolve()
      .then(() => getVerificationServices())
      .then((services) => (Array.isArray(services) ? services : null))
      .catch(() => null)
    servicesRead.current.then((services) => live && services && setOptional(OPTIONAL.filter((s) => services.includes(s))))
    return () => { live = false }
  }, [enabled])
  const available = (service) => !OPTIONAL.includes(service) || optional.includes(service)
  const latest = useRef(values)
  latest.current = values

  const current = (service) => keyOf(service, values)
  const isVerified = (service) => Boolean(verified[service]) && verified[service] === current(service)
  const failure = (service) => (failures[service]?.value === current(service) ? failures[service].message : '')

  // The services whose field still has to be verified. PAN is mandatory; GSTIN and Aadhaar only once filled in; the Udyam
  // number once filled in by a registered MSME, and only while FS TPI's Udyam verification is configured.
  const applies = (service) => service !== 'UDYAM' || udyamApplies(values.msmeStatus)
  const pending = enabled ? SERVICES.filter((service) => available(service) && applies(service) && ((service === 'PAN' && !panOptional(values.vendorType, values.legalEntityType)) || current(service)) && !isVerified(service)) : []
  // The same, for the services asked on one step: moving on from the bank step waits only on the bank account, not on the customer information.
  const pendingOn = (step) => pending.filter((service) => (STEP_SERVICES[step] || []).includes(service))

  // Runs one value through the backend. With `silent` nothing is shown on failure (used to re-check saved values).
  // Resolves to the response ({ verified, message, fill?, pan_verified? }), or null if it was not verified.
  const verify = useCallback(async (service, { silent = false, cachedOnly = false } = {}) => {
    const { label, normalise, pattern } = SHAPES[service]
    const form = latest.current
    const value = normalise(form[FORM_FIELD[service]])
    const key = keyOf(service, form)
    const fail = (message) => {
      if (!silent) setFailures((all) => ({ ...all, [service]: { value: key, message } }))
      return null
    }
    if (!value) return fail(`Enter a ${label} first.`)
    if (!pattern.test(value)) return fail(`Enter a valid ${label}.${SHAPES[service].example ? ` Format: ${SHAPES[service].example}.` : ''}`)

    setBusy((all) => ({ ...all, [service]: true }))
    // An Aadhaar check also says whether the date of birth entered matches the record (LAS, 2026-11-02).
    const dob = service === 'AADHAAR' ? isoDate(form.dateOfBirth) : ''
    try {
      const result = await verifyIdentity(service, value, {
        pan: SHAPES.PAN.normalise(form.pan),
        gstin: SHAPES.GSTIN.normalise(form.gstin),
        ...(dob ? { date_of_birth: dob } : {}),
        // A reloaded form only asks what was already verified (kept in SAP): nothing goes to the provider until Verify is pressed.
        ...(cachedOnly ? { cached_only: true } : {}),
        // The bank's record must be this customer's: the holder name and IFSC entered are checked against it by the server.
        ...(service === 'BANK' ? { ifsc: String(form.ifsc ?? '').trim().toUpperCase(), account_holder_name: String(form.accountHolderName ?? '').trim() } : {}),
      })
      // The field was edited while this was in flight: the answer belongs to a value that is no longer there.
      if (keyOf(service, latest.current) !== key) return null
      if (!result.verified) return fail(result.message || `This ${label} could not be verified.`)
      if (service === 'AADHAAR') setBirth({ aadhaar: value, dob, match: typeof result.birth_date_match === 'boolean' ? result.birth_date_match : null })
      // A verified GSTIN fills in the PAN written inside it. When that PAN could not be verified automatically, the reason
      // belongs under the PAN field (never the GSTIN) and lasts as long as the field holds that PAN.
      const filledPan = service === 'GSTIN' ? SHAPES.PAN.normalise(result.fill?.pan) : ''
      setFailures((all) => ({
        ...all,
        [service]: undefined,
        ...(service === 'GSTIN' ? { PAN: !result.pan_verified && result.pan_message && filledPan ? { value: filledPan, message: result.pan_message } : undefined } : {}),
      }))
      // A bank lookup fills the IFSC and holder name in: what counts as verified is the form as it reads once they are filled.
      const filled = service === 'BANK' && result.fill ? bankKey({ ...form, ifsc: result.fill.ifsc_code ?? form.ifsc, accountHolderName: result.fill.account_holder_name ?? form.accountHolderName }) : key
      setVerified((all) => ({
        ...all,
        [service]: filled,
        ...(service === 'GSTIN' && result.pan_verified && result.fill?.pan ? { PAN: result.fill.pan } : {}),
      }))
      return result
    } catch (err) {
      return fail(err.message || 'Verification Is Unavailable Right Now. Please Try Again Shortly.')
    } finally {
      setBusy((all) => ({ ...all, [service]: false }))
    }
  }, [])

  // Verified means "this value was verified by pressing Verify", nothing more: the moment a field changes, its
  // verification is dropped, so typing the same value back in (or reopening a saved application) needs a fresh Verify.
  // The one exception is the PAN a verified GSTIN fills in, which arrives already verified.
  const previous = useRef({ PAN: current('PAN'), GSTIN: current('GSTIN'), AADHAAR: current('AADHAAR'), UDYAM: current('UDYAM'), BANK: current('BANK') })
  const now = { PAN: current('PAN'), GSTIN: current('GSTIN'), AADHAAR: current('AADHAAR'), UDYAM: current('UDYAM'), BANK: current('BANK') }
  useEffect(() => {
    const changed = SERVICES.filter((service) => previous.current[service] !== now[service] && verified[service] !== now[service])
    previous.current = now
    if (changed.length) setVerified((all) => ({ ...all, ...Object.fromEntries(changed.map((service) => [service, ''])) }))
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [now.PAN, now.GSTIN, now.AADHAAR, now.UDYAM, now.BANK])

  const verifiedNow = useRef(verified)
  verifiedNow.current = verified
  // A saved draft: what it holds is checked again once, in the background (cached answers only), before anything starts on its own.
  // `settled` turns true when that is over (at once when there is no draft to restore), so a value is never sent twice at the start.
  const [settled, setSettled] = useState(!restore || !enabled)
  useEffect(() => {
    if (!restore || !enabled) return undefined
    let cancelled = false
    ;(async () => {
      // GSTIN first: verifying it also verifies the PAN written inside it, which then needs no check of its own.
      for (const service of ['GSTIN', 'PAN', 'AADHAAR']) {
        if (cancelled) return
        const value = SHAPES[service].normalise(latest.current[FORM_FIELD[service]])
        if (!value || !SHAPES[service].pattern.test(value) || verifiedNow.current[service] === value) continue
        await verify(service, { silent: true, cachedOnly: true })
      }
      // A saved Udyam number and bank account number are re-checked the same way once the server says they can be verified. The PAN the
      // bank account is checked against may only just have filled in from a verified GSTIN, so a mismatch found here shows nothing and is
      // judged when the account is verified for real.
      const services = await servicesRead.current
      for (const service of ['UDYAM', 'BANK']) {
        if (cancelled) return
        if (!services?.includes(service)) continue
        const value = SHAPES[service].normalise(latest.current[FORM_FIELD[service]])
        if (!value || !SHAPES[service].pattern.test(value) || verifiedNow.current[service] === keyOf(service, latest.current)) continue
        await verify(service, { silent: true, cachedOnly: true })
      }
      if (!cancelled) setSettled(true)
    })()
    return () => { cancelled = true }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  // The date of birth against the verified Aadhaar record: 'unverified' (the Aadhaar is not verified), 'unknown' (not checked with
  // this date yet: verify the Aadhaar again, silently, to find out), 'match', 'mismatch', or 'none' (the record gives no date).
  const birthDateCheck = (dateOfBirth) => {
    if (!isVerified('AADHAAR')) return 'unverified'
    if (!birth || birth.aadhaar !== current('AADHAAR') || birth.dob !== isoDate(dateOfBirth)) return 'unknown'
    return birth.match === true ? 'match' : birth.match === false ? 'mismatch' : 'none'
  }

  // A saved Udyam number is re-checked silently, as the others are, once the server says Udyam can be verified.
  const udyamAvailable = optional.includes('UDYAM')
  useEffect(() => {
    if (!restore || !enabled || !udyamAvailable) return
    const value = current('UDYAM')
    if (value && SHAPES.UDYAM.pattern.test(value) && verifiedNow.current.UDYAM !== value) verify('UDYAM', { silent: true, cachedOnly: true })
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [udyamAvailable])

  // A saved bank account number is re-checked silently in the same way, once the server says the bank account can be verified. The PAN
  // it is checked against may still be filling in from a verified GSTIN, so a mismatch found here shows nothing and is judged on Verify / submit.
  const bankAvailable = optional.includes('BANK')
  useEffect(() => {
    if (!restore || !enabled || !bankAvailable) return
    const number = SHAPES.BANK.normalise(latest.current.accountNumber)
    if (number && SHAPES.BANK.pattern.test(number) && verifiedNow.current.BANK !== current('BANK')) verify('BANK', { silent: true, cachedOnly: true })
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [bankAvailable])

  // A value that should be sent for checking now (see useAutoVerify): this service is checked here, its value is complete, and it is not
  // verified, being verified or already refused.
  const due = (service) => enabled && settled && available(service) && applies(service) && isComplete(service, values) && !isVerified(service) && !busy[service] && !failure(service)

  return { enabled, settled, available: (service) => enabled && available(service), isVerified, isBusy: (service) => Boolean(busy[service]), failure, pending, pendingOn, blocked: pending.length > 0, verify, birthDateCheck, due, keyOf: current, complete: (service) => isComplete(service, values) }
}
