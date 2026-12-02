import { useEffect, useRef, useState } from 'react'
import { verifyIdentity } from '../api/vendorApi'
import { DEMAT_RULES, dematText } from '../utils/demat'

const IDLE = { loading: false, dematId: '', verified: false, failed: false, unavailable: false, message: '' }
const NOT_FOUND = 'No Demat Details Found for This Demat ID.'
// The form's field names, and the backend's fill (column names) -> the form's fields.
const FORM_NAMES = { dematId: 'dematId', dpId: 'dpId', boId: 'boId', depository: 'depository' }
const lookupOnboarding = (dematId, { cachedOnly = false } = {}) => verifyIdentity('DEMAT', dematId, cachedOnly ? { cached_only: true } : {})

// The Verify beside the Demat ID: the backend looks the Demat ID up with the demat service and, when an account is found under
// exactly that ID, fills its DP ID, BO ID and depository (all still editable). Verifying is optional: it only saves typing.
// One lookup at a time; an answer for a Demat ID that has since been edited is dropped, and editing a verified Demat ID undoes
// the check (not the values it filled). Lives on the page so the result survives moving between steps.
// The Update Your Demat Details dialog (components/readiness) uses it too, with its own `lookup` (the route an active customer may call)
// and `names` (its fields are LAS's keys); `unavailable` says the service itself could not be reached (a lookup's error carries it).
export default function useDematVerification({ watch, setValue, clearErrors, lookup = lookupOnboarding, names = FORM_NAMES }) {
  const filled = { dp_id: names.dpId, bo_id: names.boId, depository: names.depository }
  const dematId = dematText(watch(names.dematId))
  const [check, setCheck] = useState(IDLE)
  const inFlight = useRef(false)
  const current = useRef(dematId)
  current.current = dematId

  const verify = async () => {
    if (inFlight.current || !dematId) return
    const [pattern, invalid] = DEMAT_RULES.dematId
    if (!pattern.test(dematId)) {
      setCheck({ ...IDLE, dematId, failed: true, message: `${invalid}.` })
      return
    }
    inFlight.current = true
    setCheck({ ...IDLE, dematId, loading: true })
    clearErrors(names.dematId)
    try {
      const result = await lookup(dematId)
      if (current.current !== dematId) return setCheck(IDLE)
      if (!result.verified) return setCheck({ ...IDLE, dematId, failed: true, message: result.message || NOT_FOUND })
      const options = { shouldDirty: true, shouldValidate: true }
      setValue(names.dematId, dematId, options)
      Object.entries(filled).forEach(([key, name]) => result.fill?.[key] && setValue(name, result.fill[key], options))
      setCheck({ ...IDLE, dematId, verified: true, message: result.message })
    } catch (err) {
      setCheck(current.current === dematId ? { ...IDLE, dematId, failed: true, unavailable: Boolean(err.unavailable), message: err.message || 'The Demat ID could not be verified. Please try again.' } : IDLE)
    } finally {
      inFlight.current = false
    }
  }

  // A reloaded form: a Demat ID this customer already verified (kept in SAP) shows as verified again without a new lookup; with nothing
  // kept it stays unverified until Verify is pressed. The values in the form are left as they are.
  useEffect(() => {
    if (lookup !== lookupOnboarding || !dematId || !DEMAT_RULES.dematId[0].test(dematId)) return
    let live = true
    lookup(dematId, { cachedOnly: true })
      .then((result) => live && result?.verified && current.current === dematId && setCheck({ ...IDLE, dematId, verified: true, message: result.message }))
      .catch(() => {})
    return () => { live = false }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  // The Demat ID was edited after a check: that check no longer stands.
  useEffect(() => {
    setCheck((c) => (!c.loading && c.dematId && c.dematId !== dematId ? IDLE : c))
  }, [dematId])

  return { ...check, verified: check.verified && check.dematId === dematId, verify }
}
