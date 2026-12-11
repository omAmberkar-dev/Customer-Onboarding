import { useEffect, useMemo, useRef, useState } from 'react'
import { AlertCircle, Send, ShieldAlert, X } from 'lucide-react'
import { createUpdateRequest, getUpdateEligibility } from '../../api/vendorApi'
import Button from '../common/Button'
import Loader from '../common/Loader'
import PhoneField from '../common/PhoneField'
import { joinPhone, phoneRuleFor, splitPhone } from '../../data/countryCodes'
import usePincodeAutofill from '../../hooks/usePincodeAutofill'
import { aadhaarDigits, maskAadhaarInput } from '../../utils/formatters'
import { conflictMessage } from '../../utils/conflictMessage'
import { CIN_PATTERN, cinApplies, udyamApplies } from '../../data/vendorTypes'
import { changeRequestLockedSet } from '../../utils/changeRequestLocks'
import { LOCKED_KEYS, displayProfileValue, isRegisteredMsme, requiredKeys, sameValue, sections, toDraft, toUpdatePayload } from './profileFields'
import useDialogFocus from '../../hooks/useDialogFocus'
import useIdentityVerification from '../../hooks/useIdentityVerification'
import { VerifyMark } from '../vendor-request/VerifyControls'
import { AutoVerify } from '../../hooks/useAutoVerify'
import '../vendor-request/vendorRequest.css'
import { FIELD_SERVICE, servicesToCheck, verificationValues, verifyMessage } from './profileVerification'

// 40px tall everywhere (the read-only copy too, so both halves stay level), as the rest of the portal's forms.
const fieldBox = 'h-10 min-h-10 w-full rounded-lg px-3 py-1 text-[13px] leading-5'
const wideKeys = new Set(['vendor_legal_name', 'street', 'account_holder_name'])
const labelClass = 'flex h-4 items-center gap-1.5 text-[10.5px] font-bold uppercase tracking-[0.04em] text-slate-500'

function SectionHeading({ icon: Icon, title }) {
  return (
    <h3 className="flex items-center gap-2.5 border-b border-[#dce5ef] bg-[#f7fafd] px-4 py-2.5 text-[13px] font-extrabold text-navy-950">
      <span className="grid size-6 place-items-center rounded-md bg-[#e8f1fc] text-brand-600"><Icon size={14} aria-hidden="true" /></span> {title}
    </h3>
  )
}

// Edit details: the vendor's current details sit read-only on the left and an editable copy on the
// right, laid out as the same sections and the same two-field rows on both sides so each change can
// be checked against what it replaces. Every field has the same height on both sides, which keeps the
// two halves level as you scroll. A changed field is highlighted.
export default function EditDetailsModal({ open, profile, onClose, onSent }) {
  const dialogRef = useRef(null)
  const sendingRef = useRef(false) // set at once, unlike `saving` state, so a double click cannot send two requests
  const [draft, setDraft] = useState(() => toDraft(profile))
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState('')
  const [fieldErrors, setFieldErrors] = useState({})
  // The phone number is kept in the draft as one value ("+919998832823"); the code is also held on its own so
  // choosing a code before typing a number is not forgotten.
  const [phoneCode, setPhoneCode] = useState(() => splitPhone(profile?.contact_no).code)
  // Change requests are allowed at any time, also after a loan is disbursed, so there is no whole-form lock; only the fields below are read-only.
  // Details a change request may not touch (utils/changeRequestLocks.js, plus any more the server names): read-only here, empty or not.
  const [serverLocked, setServerLocked] = useState([])
  const requestLocked = useMemo(() => changeRequestLockedSet(serverLocked), [serverLocked])

  useEffect(() => {
    if (!open) return undefined
    let ignore = false
    Promise.resolve()
      .then(() => getUpdateEligibility())
      .then((body) => {
        if (!ignore && Array.isArray(body?.locked_fields)) setServerLocked(body.locked_fields)
      })
      .catch(() => {}) // only the extra read-only fields come from here; the frontend list applies anyway
    return () => { ignore = true }
  }, [open])

  useEffect(() => {
    if (!open) return undefined
    setDraft(toDraft(profile))
    setPhoneCode(splitPhone(profile?.contact_no).code)
    setError('')
    setFieldErrors({})
    return undefined
    // Reset only when the popup opens; a background profile refresh must not wipe what is being typed.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open])
  useDialogFocus({ open, dialogRef, onClose, busy: saving })

  const changedKeys = useMemo(
    () => new Set(Object.keys(draft).filter((key) => !sameValue(draft[key], profile?.[key], key))),
    [draft, profile],
  )

  // The details that can be verified (PAN, GSTIN, Aadhaar, Udyam, bank account) are checked with FS TPI when changed: each is
  // verified on its own once the new value is complete (the state shows inside its box), and the request is sent once they pass (the server checks them again). A blank or an untouched value is never checked.
  const identity = useIdentityVerification(verificationValues(draft))
  const toCheck = servicesToCheck(draft, changedKeys).filter((service) => identity.available(service))
  const unverified = toCheck.filter((service) => !identity.isVerified(service))

  // City and District follow the PIN code. A PIN that is already on record is locked, so this only matters
  // for a profile that never had one.
  usePincodeAutofill({
    pincode: String(draft.postal_code ?? '').trim(),
    enabled: open && !requestLocked.has('postal_code') && !(LOCKED_KEYS.has('postal_code') && String(profile?.postal_code ?? '').trim() !== ''),
    getCurrent: () => ({ city: draft.city, district: draft.district }),
    apply: (fill) => setDraft((current) => ({ ...current, ...fill })),
  })

  if (!open || !profile) return null

  const phoneNumber = draft.contact_no.startsWith(phoneCode) ? draft.contact_no.slice(phoneCode.length) : ''

  const setValue = (key, value) => {
    setDraft((current) => ({ ...current, [key]: value }))
    setFieldErrors((current) => (current[key] ? { ...current, [key]: '' } : current))
  }
  const setPhone = (code, number) => {
    setPhoneCode(code)
    setValue('contact_no', joinPhone(code, number))
  }

  // Only a phone, Aadhaar, MSME status, CIN or Udyam number the vendor actually changed is checked, so an old record is never
  // blocked by itself. The MSME status decides which of the CIN and Udyam number is required, for every customer type (2026-11-16).
  const validate = () => {
    const problems = {}
    const cin = String(draft.cin ?? '').trim()
    if (cinApplies(draft.msme_status) && (changedKeys.has('msme_status') || changedKeys.has('cin'))) {
      if (!cin) problems.cin = 'CIN Is Required'
      else if (!CIN_PATTERN.test(cin)) problems.cin = 'Enter a Valid 21-Character CIN'
    }
    if (udyamApplies(draft.msme_status) && (changedKeys.has('msme_status') || changedKeys.has('udyam_number')) && !String(draft.udyam_number ?? '').trim()) {
      problems.udyam_number = 'Udyam Registration Number Is Required'
    }
    if (changedKeys.has('contact_no') && !phoneRuleFor(phoneCode).pattern.test(phoneNumber)) problems.contact_no = phoneRuleFor(phoneCode).message
    if (changedKeys.has('aadhaar_no') && aadhaarDigits(draft.aadhaar_no) && !/^[2-9]\d{11}$/.test(aadhaarDigits(draft.aadhaar_no))) problems.aadhaar_no = 'Enter a valid 12-digit Aadhaar number'
    return problems
  }

  // A verified GSTIN fills in the PAN written inside it, for a customer whose PAN was never captured.
  const verify = async (service) => {
    const result = await identity.verify(service)
    if (service === 'GSTIN' && result?.fill?.pan && !String(draft.pan ?? '').trim() && !String(profile.pan ?? '').trim()) setValue('pan', result.fill.pan)
  }

  const submit = async (event) => {
    event.preventDefault()
    if (sendingRef.current) return
    if (changedKeys.size === 0) {
      setError('Change at Least One Detail to Send a Request.')
      return
    }
    const problems = validate()
    if (Object.keys(problems).length > 0) {
      setFieldErrors(problems)
      setError(Object.values(problems)[0])
      return
    }
    if (unverified.length > 0) {
      setError(verifyMessage(unverified))
      return
    }
    sendingRef.current = true
    setSaving(true)
    setError('')
    try {
      // A changed MSME status drops the field it no longer calls for (as the backend does); an unchanged one leaves both as stored.
      const statusChanged = changedKeys.has('msme_status')
      const sent = !statusChanged ? draft : isRegisteredMsme(draft) ? { ...draft, cin: '' } : { ...draft, udyam_number: '' }
      const payload = toUpdatePayload(sent, profile)
      await createUpdateRequest(profile.vendor_id, payload)
      onSent()
    } catch (saveError) {
      setError(conflictMessage(saveError, 'Unable to Send the Update Request.'))
    } finally {
      sendingRef.current = false
      setSaving(false)
    }
  }

  return (
    <div className="fixed inset-0 z-[60] flex items-center justify-center bg-slate-950/50 p-2 sm:p-4" role="presentation">
      <form ref={dialogRef} tabIndex={-1} onSubmit={submit} className="flex h-[90dvh] max-h-[calc(100dvh-1rem)] w-full max-w-6xl flex-col overflow-hidden rounded-xl bg-white shadow-2xl outline-none" role="dialog" aria-modal="true" aria-label="Edit Details">
        <header className="flex shrink-0 items-start justify-between gap-3 border-b-2 border-[#3f8fe0] bg-[#e8f1fc] px-4 py-3.5">
          <div>
            <h2 className="text-[17px] font-extrabold text-navy-950">Edit Details</h2>
            <p className="mt-1 max-w-3xl text-xs leading-5 text-[#5b708c]">Update the Details on the Right. Your Changes Are Sent for Approval, and Your Current Details Stay Active Until Then. A PAN, Aadhaar, Udyam or Bank Account Number You Change Is Verified First.</p>
          </div>
          <button type="button" onClick={onClose} disabled={saving} aria-label="Close" className="grid size-10 shrink-0 place-items-center rounded-full bg-white/80 text-[#5b708c] transition hover:bg-white hover:text-[#243e58] sm:size-8"><X size={18} /></button>
        </header>

        {/* Each changed value that is checked with FS TPI starts its check by itself once it is complete (no Verify buttons). */}
        {toCheck.map((service) => <AutoVerify key={service} valueKey={identity.keyOf(service)} ready={identity.due(service)} run={() => verify(service)} delay={service === 'BANK' ? 1000 : 250} />)}
        <div className="min-h-0 flex-1 overflow-y-auto text-[13px]">
          <div className="sticky top-0 z-10 hidden grid-cols-2 border-b border-[#dce5ef] bg-white md:grid">
            <div className="bg-white px-4 py-2.5 text-[11px] font-bold uppercase tracking-[0.06em] text-[#5b708c]">
              Current details <span className="ml-1 font-medium normal-case tracking-normal text-[#8a94a6]">(read only)</span>
            </div>
            <div className="border-l-2 border-[#b7d4f5] px-4 py-2.5 text-[11px] font-bold uppercase tracking-[0.06em] text-[#1769e8]">
              New details <span className="ml-1 font-medium normal-case tracking-normal text-[#8a94a6]">(<span className="text-red-600">*</span> required)</span>
            </div>
          </div>

          {sections.map(({ title, icon: Icon, fields }) => {
            const visible = fields.filter(
              ([key]) =>
                // Only the field the MSME status calls for; a value already on record stays in view until the status is changed.
                (key !== 'udyam_number' || udyamApplies(draft.msme_status) || (String(profile.udyam_number ?? '').trim() !== '' && !changedKeys.has('msme_status'))) &&
                (key !== 'cin' || cinApplies(draft.msme_status) || (String(profile.cin ?? '').trim() !== '' && !changedKeys.has('msme_status'))),
            )
            return (
              <section key={title}>
                <div className="grid md:grid-cols-2">
                  <div>
                    <SectionHeading icon={Icon} title={title} />
                    <div className="grid grid-cols-2 content-start gap-x-3 gap-y-2.5 px-4 py-3.5">
                    {visible.map(([key, label]) => {
                      const changed = changedKeys.has(key)
                      return (
                        <div key={key} className={wideKeys.has(key) ? 'col-span-2' : ''} data-changed={changed || undefined}>
                          <p className={labelClass}>{label}</p>
                          <p title={displayProfileValue(key, profile[key])} className="mt-1 flex h-10 items-center truncate rounded-lg border border-[#dce5ef] bg-[#f6f8fb] px-3 text-[13px] font-semibold leading-5 text-navy-900">
                            <span className="truncate">{displayProfileValue(key, profile[key]) || '—'}</span>
                          </p>
                        </div>
                      )
                    })}
                    </div>
                  </div>
                  <div className="border-t border-[#dce5ef] md:border-l-2 md:border-t-0 md:border-[#b7d4f5]">
                    <SectionHeading icon={Icon} title={title} />
                    <div className="grid grid-cols-2 content-start gap-x-3 gap-y-2.5 px-4 py-3.5">
                    {visible.map(([key, label, type = 'text', options]) => {
                      const changed = changedKeys.has(key)
                      // Read-only: a detail a change request may not touch (always), or one filled in from the registration (once it is on record).
                      const requestBlocked = requestLocked.has(key)
                      const locked = requestBlocked || (LOCKED_KEYS.has(key) && String(profile[key] ?? '').trim() !== '')
                      const required = requiredKeys.has(key) || (key === 'udyam_number' && udyamApplies(draft.msme_status)) || (key === 'cin' && cinApplies(draft.msme_status))
                      const highlight = changed ? ' border-[#1769e8]! bg-[#e8f1fc]! ring-2 ring-[#1769e8]/15' : ''
                      const service = FIELD_SERVICE[key]
                      const check = !locked && service && toCheck.includes(service)
                      const checked = check && identity.isVerified(service)
                      const why = check ? identity.failure(service) : ''
                      let control
                      if (locked) {
                        control = <input id={`edit-${key}`} className={`app-field app-field--locked ${fieldBox}`} value={displayProfileValue(key, profile[key])} readOnly disabled aria-readonly="true" title={requestBlocked ? 'This detail can’t be changed through a change request' : 'This Detail Can’t be changed'} />
                      } else if (key === 'contact_no') {
                        control = (
                          <PhoneField
                            id={`edit-${key}`}
                            codeId={`edit-${key}-code`}
                            code={phoneCode}
                            onCodeChange={(code) => setPhone(code, phoneNumber.slice(0, phoneRuleFor(code).max))}
                            inputProps={{ value: phoneNumber, onChange: (event) => setPhone(phoneCode, event.target.value) }}
                            onNumberReplace={(digits) => setPhone(phoneCode, digits)}
                            invalid={Boolean(fieldErrors[key])}
                            required={required}
                            controlClassName={`${fieldBox}${highlight}`}
                          />
                        )
                      } else if (key === 'aadhaar_no') {
                        control = (
                          <input
                            id={`edit-${key}`}
                            className={`app-field tabular-nums tracking-wider ${fieldBox}${highlight}`}
                            type="text"
                            inputMode="numeric"
                            autoComplete="off"
                            placeholder="XXXX XXXX XXXX"
                            maxLength={14}
                            aria-invalid={Boolean(fieldErrors[key] || why)}
                            value={draft[key]}
                            onChange={(event) => setValue(key, maskAadhaarInput(event.target))}
                          />
                        )
                      } else if (type === 'select') {
                        control = (
                          <select id={`edit-${key}`} className={`app-field ${fieldBox}${highlight}`} value={draft[key]} onChange={(event) => setValue(key, event.target.value)} required={required}>
                            <option value="">Select an Option</option>
                            {(draft[key] && !options.includes(draft[key]) ? [draft[key], ...options] : options).map((option) => <option key={option} value={option}>{option}</option>)}
                          </select>
                        )
                      } else {
                        control = <input id={`edit-${key}`} type={type} className={`app-field ${fieldBox}${highlight}`} value={draft[key]} onChange={(event) => setValue(key, event.target.value)} required={required} aria-invalid={Boolean(why)} />
                      }
                      return (
                        <div key={key} className={wideKeys.has(key) ? 'col-span-2' : ''}>
                          <label htmlFor={`edit-${key}`} className={labelClass}>
                            <span>{label}{required && <span className="ml-1 text-red-600" aria-hidden="true">*</span>}</span>
                            {changed && <span className="rounded-full bg-[#1769e8] px-1.5 text-[9px] font-bold normal-case leading-4 tracking-normal text-white">Changed</span>}
                          </label>
                          <div className="mt-1 flex items-center gap-2" style={{ '--vr-control-h': '40px' }}>
                            <div className={`min-w-0 flex-1${check ? ' relative has-vmark' : ''}`}>
                              {control}
                              {check && <VerifyMark state={checked ? 'verified' : identity.isBusy(service) ? 'busy' : undefined} />}
                            </div>
                          </div>
                          {why && <p role="alert" className="mt-1 flex items-start gap-1 text-[12px] font-medium leading-4 text-red-600"><AlertCircle size={13} className="mt-px shrink-0" aria-hidden="true" /> {why}</p>}
                        </div>
                      )
                    })}
                    </div>
                  </div>
                </div>
              </section>
            )
          })}
        </div>

        <footer className="flex shrink-0 flex-wrap items-center justify-between gap-3 border-t border-slate-200 bg-white px-4 py-3 text-[13px]">
          <div className="min-w-0 text-xs">
            {error ? (
              <p role="alert" className="flex items-center gap-1.5 font-semibold text-red-700"><AlertCircle size={14} /> {error}</p>
            ) : unverified.length > 0 ? (
              <p role="status" className="flex items-center gap-1.5 font-semibold text-amber-800"><ShieldAlert size={14} aria-hidden="true" /> {verifyMessage(unverified)}</p>
            ) : (
              <p className="text-[#5b708c]">{changedKeys.size === 0 ? 'No changes yet.' : `${changedKeys.size} detail${changedKeys.size === 1 ? '' : 's'} changed.`}</p>
            )}
          </div>
          <div className="flex gap-2">
            <Button className="min-h-10! px-5! py-1.5!" type="button" variant="secondary" onClick={onClose} disabled={saving}>Cancel</Button>
            <Button className="min-h-10! px-5! py-1.5!" type="submit" disabled={saving || changedKeys.size === 0}>
              {saving ? <><Loader /> Sending...</> : <><Send size={16} /> Send request</>}
            </Button>
          </div>
        </footer>
      </form>
    </div>
  )
}
