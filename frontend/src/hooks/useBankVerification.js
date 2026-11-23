import { useRef, useState } from 'react'

const ACCOUNT_RULE = /^\d{6,17}$/
const ACCOUNT_MESSAGE = 'Enter a valid 6–17 digit account number (digits only)'
const digits = (value) => String(value ?? '').replace(/\D/g, '')
const text = (value) => String(value ?? '').trim().toUpperCase()

// The Verify beside the bank account number of the Update Your Bank Details dialog. The server looks the account up with FS TPI and, when
// the account is the customer's own, sends back its IFSC, holder name, bank and branch, which are filled into the form (all still editable).
// For any other account nothing is filled in and the reason is shown; the customer then types the IFSC and holder name, and verifying
// again matches them against the bank's record. A check stands only while the account number, IFSC and holder name still hold exactly
// what was verified, so editing any of them asks for a fresh one. As with the Demat ID's Verify, the button is always there; `unavailable`
// says the service itself could not be reached (or is not set up yet), which does not hold the details back.
// `asked` is the form's field names (LAS's keys) this form has: only those are filled or compared.
export default function useBankVerification({ asked, watch, setValue, clearErrors, lookup }) {
  const has = (name) => asked.includes(name)
  const keyOf = (account, ifsc, holder) => [digits(account), has('ifsc_code') ? text(ifsc) : '', has('account_holder_name') ? text(holder) : ''].join('|')
  const current = keyOf(watch('bank_account_no'), watch('ifsc_code'), watch('account_holder_name'))
  const latest = useRef(current)
  latest.current = current

  const [loading, setLoading] = useState(false)
  const [verifiedKey, setVerifiedKey] = useState('')
  const [failure, setFailure] = useState(null) // { key, message, unavailable }
  const inFlight = useRef(false)

  const verify = async () => {
    const account = digits(watch('bank_account_no'))
    if (inFlight.current || !account) return
    const started = current
    if (!ACCOUNT_RULE.test(account)) {
      setFailure({ key: started, message: ACCOUNT_MESSAGE })
      return
    }
    inFlight.current = true
    setLoading(true)
    setFailure(null)
    clearErrors(asked)
    try {
      const result = await lookup(account, { ifsc: watch('ifsc_code'), holderName: watch('account_holder_name') })
      // The account number, IFSC or holder name was edited while this was in flight: the answer belongs to what is no longer there.
      if (latest.current !== started) return
      if (!result.verified) {
        setFailure({ key: started, message: result.message || 'This bank account could not be verified.' })
        return
      }
      const options = { shouldDirty: true, shouldValidate: true }
      const fill = result.fill || {}
      Object.entries(fill).forEach(([name, value]) => has(name) && value && setValue(name, value, options))
      // The check is for the form as it reads once the details are filled in.
      setVerifiedKey(keyOf(account, fill.ifsc_code ?? watch('ifsc_code'), fill.account_holder_name ?? watch('account_holder_name')))
    } catch (err) {
      if (latest.current === started) setFailure({ key: started, message: err.message || 'The bank account could not be verified. Please try again.', unavailable: Boolean(err.unavailable) })
    } finally {
      inFlight.current = false
      setLoading(false)
    }
  }

  const failed = failure?.key === current ? failure : null
  return { loading, verified: Boolean(verifiedKey) && verifiedKey === current, failure: failed?.message || '', unavailable: Boolean(failed?.unavailable), verify }
}
