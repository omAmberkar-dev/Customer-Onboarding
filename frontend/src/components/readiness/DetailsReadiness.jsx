import { useId, useRef, useState } from 'react'
import { useForm } from 'react-hook-form'
import { AlertCircle, AlertTriangle, BadgeCheck, Clock } from 'lucide-react'
import Button from '../common/Button'
import Input from '../common/Input'
import Loader from '../common/Loader'
import SelectMenu from '../common/SelectMenu'
import { Drawer } from '../finance/FinanceUi'
import { AutoVerify } from '../../hooks/useAutoVerify'
import { DEMAT_RULES, dematText } from '../../utils/demat'
import '../vendor-request/vendorRequest.css'
import { submitDetailsRequest, verifyBankAccount, verifyDematId } from '../../api/vendorApi'
import useDematVerification from '../../hooks/useDematVerification'
import useBankVerification from '../../hooks/useBankVerification'
import { KIND_TEXT, SENT_TO_LAS, checkDetails, fieldsToAsk, noticeId } from '../../utils/readiness'

const DEMAT_NAMES = { dematId: 'demat_id', dpId: 'dp_id', boId: 'bo_id', depository: 'depository' }
const FALLBACK_REFUSAL = 'Your details could not be sent right now. Please try again in a little while.'

// The Update Your Demat / Bank Details dialog: only the fields LAS says are missing. The details go to LAS (the portal keeps none), where
// its maker applies them; the Apply buttons open once LAS's record is complete. LAS's own refusal words are shown here, inline.
export function UpdateDetailsDialog({ kind, missing, onClose, onSent }) {
  const fields = fieldsToAsk(kind, missing)
  const text = KIND_TEXT[kind]
  const { register, handleSubmit, watch, setValue, setError, clearErrors, formState: { errors } } = useForm({
    defaultValues: Object.fromEntries(fields.map((f) => [f.key, ''])),
  })
  // The Demat ID is checked with the demat service, as on the onboarding form: a found account fills the DP ID, BO ID and depository.
  const verification = useDematVerification({ watch, setValue, clearErrors, lookup: verifyDematId, names: DEMAT_NAMES })
  // The bank account number is looked up with FS TPI: the Verify beside it fills in the holder, bank, branch and IFSC when the account is the
  // customer's own (the server tells by their PAN), so none of it needs typing. When all of the account number, IFSC and holder name are asked
  // for, the details go only once the account is verified (the server checks it again); when LAS already holds some of them, Verify only helps fill.
  const asked = fields.map((f) => f.key)
  const bank = useBankVerification({ asked, watch, setValue, clearErrors, lookup: verifyBankAccount })
  const showsBankVerify = kind === 'bank' && asked.includes('bank_account_no')
  // As with the Demat ID, a service that cannot be reached does not hold the details back (the server decides when they are sent).
  const waitsOnBank = showsBankVerify && ['ifsc_code', 'account_holder_name'].every((key) => asked.includes(key)) && !bank.verified && !bank.unavailable
  const asksDematId = fields.some((f) => f.key === 'demat_id')
  // Sent only once the Demat ID is verified. When the service itself cannot be reached the check cannot be made, and (as on the onboarding
  // form, where verifying is optional) the details can still go to LAS, whose maker checks them.
  // Both are looked up on their own once they pass the form's check (no Verify buttons); a value that can still grow waits a moment after the
  // last key, and one that was refused is not sent again until it is edited.
  const dematId = dematText(watch('demat_id'))
  const accountDigits = String(watch('bank_account_no') ?? '').replace(/\D/g, '')
  const bankKey = [accountDigits, String(watch('ifsc_code') ?? '').trim().toUpperCase(), String(watch('account_holder_name') ?? '').trim().toUpperCase()].join('|')
  const waitingToVerify = (asksDematId && !verification.verified && !verification.unavailable) || waitsOnBank
  const full = 'sm:col-span-3' // a field that takes the whole row
  const [busy, setBusy] = useState(false)
  // A ref, not the state: two submits in one tick (double click, Enter twice) both read busy=false from the state before it re-renders.
  const sending = useRef(false)
  const [refusal, setRefusal] = useState('')

  const send = handleSubmit(async (values) => {
    if (sending.current || busy || waitingToVerify) return // one send at a time, however the form is submitted
    setRefusal('')
    clearErrors()
    const { errors: problems, clean } = checkDetails(fields, values)
    const first = Object.keys(problems)
    if (first.length) {
      first.forEach((key) => setError(key, { type: 'validate', message: problems[key] }))
      return
    }
    sending.current = true
    setBusy(true)
    try {
      const result = await submitDetailsRequest({ kind, values: clean })
      onSent(result?.request || null)
    } catch (err) {
      setRefusal(err?.message || FALLBACK_REFUSAL)
      setBusy(false)
    } finally {
      sending.current = false
    }
  })

  return (
    <Drawer wide title={text.button} titleId={`details-request-${kind}-title`} onClose={() => { if (!busy) onClose() }}>
      <form onSubmit={send} noValidate aria-label={text.button}>
        {/* A plain line, not an alert box (2026-11-26). */}
        {kind === 'demat' && <p className="mb-3 text-[13px] text-slate-600">Enter Your Demat Details</p>}
        {asksDematId && <AutoVerify valueKey={dematId} ready={DEMAT_RULES.dematId[0].test(dematId) && !verification.verified && !verification.loading && !verification.failed} run={verification.verify} delay={1000} />}
        {showsBankVerify && <AutoVerify valueKey={bankKey} ready={/^\d{6,17}$/.test(accountDigits) && !bank.verified && !bank.loading && !bank.failure} run={bank.verify} delay={1000} />}
        {/* Compact: smaller fields. Demat: DP ID, BO ID and Depository share one row; Bank: Bank, Branch and IFSC do. */}
        <fieldset disabled={busy} className={`grid gap-x-3 gap-y-2.5 border-0 p-0 sm:grid-cols-3 [&_label]:mb-1! [&_label]:text-xs! [&_.app-field]:min-h-9! [&_.app-field]:py-1.5! [&_.app-field]:text-[13px]!`}>
          {fields.map((f) => (f.key === 'demat_id' ? (
            <Input key={f.key} label={f.label} name={f.key} register={register} maxLength={f.maxLength} autoComplete="off" className={full}
              error={errors[f.key] || (verification.failed ? { message: verification.message } : undefined)}
              verify={verification.verified ? 'verified' : verification.loading ? 'busy' : undefined} />
          ) : f.key === 'bank_account_no' && showsBankVerify ? (
            <Input key={f.key} label={f.label} name={f.key} register={register} maxLength={f.maxLength} autoComplete="off" inputMode="numeric" className={full}
              error={errors[f.key] || (bank.failure ? { message: bank.failure } : undefined)}
              verify={bank.verified ? 'verified' : bank.loading ? 'busy' : undefined} />
          ) : f.options ? (
            <SelectMenu key={f.key} label={f.label} name={f.key} register={register} watch={watch} setValue={setValue} error={errors[f.key]}
              options={f.options} placeholder={`Select ${f.label}`} />
          ) : (
            <Input key={f.key} label={f.label} name={f.key} register={register} error={errors[f.key]} maxLength={f.maxLength}
              inputMode={f.numeric ? 'numeric' : undefined} autoComplete="off" className={['account_holder_name', 'bank_account_no'].includes(f.key) ? full : ''} />
          )))}
        </fieldset>
        {asksDematId && verification.verified && <p role="status" className="mt-3 flex items-center gap-1.5 text-xs font-semibold text-emerald-700"><BadgeCheck size={14} aria-hidden="true" /> {verification.message}</p>}
        {asksDematId && verification.unavailable && <p role="status" className="mt-2 text-xs text-amber-800">The Demat ID could not be checked right now. You can still send it, and LAS will check it.</p>}
        {showsBankVerify && bank.verified && <p role="status" className="mt-3 flex items-center gap-1.5 text-xs font-semibold text-emerald-700"><BadgeCheck size={14} aria-hidden="true" /> Bank account number verified. Check the details filled in above.</p>}
        {showsBankVerify && bank.unavailable && <p role="status" className="mt-2 text-xs text-amber-800">The bank account could not be checked right now. Edit the number to try again in a moment, or send the details and the check is made when they are sent.</p>}
        {waitingToVerify && <p className="mt-3 text-xs text-slate-600">{waitsOnBank ? 'Your bank account number has to be verified before you can send your details.' : 'Your Demat ID has to be verified before you can send your details.'}</p>}
        {refusal && (
          <p role="alert" className="mt-3 flex items-start gap-1.5 rounded-lg border border-red-200 bg-red-50 px-3 py-2 text-xs font-semibold text-red-700">
            <AlertCircle size={14} className="mt-px shrink-0" aria-hidden="true" /> {refusal}
          </p>
        )}
        <div className="mt-3 flex justify-end gap-2 border-t border-[#edf0f4] pt-3">
          <Button type="button" variant="secondary" className="min-h-10!" onClick={onClose} disabled={busy}>Cancel</Button>
          <Button type="submit" className="min-h-10!" disabled={busy || waitingToVerify} aria-busy={busy}>{busy ? <><Loader /> Sending…</> : 'Submit'}</Button>
        </div>
      </form>
    </Drawer>
  )
}

// The panel above a Loans screen while LAS lacks the kind's details: what is missing, and the way to send it (or, once sent, that LAS has it
// and the customer is waiting; or why LAS declined, with the way to send again). Nothing when nothing is missing. `onSent` refreshes readiness.
export default function DetailsNotice({ kind, gate, onSent, className = '' }) {
  const [open, setOpen] = useState(false)
  const id = useId()
  const text = KIND_TEXT[kind]
  if (!gate?.blocked && !open) return null
  const names = (gate?.missing || []).map((m) => m.label)
  const listed = names.length > 1 ? `${names.slice(0, -1).join(', ')} and ${names[names.length - 1]}` : names[0]
  return (
    <>
      {gate?.blocked && (
        <section id={noticeId(kind)} aria-labelledby={id} className={`rounded-[10px] border border-amber-200 bg-amber-50 px-4 py-3 ${className}`}>
          <div className="flex flex-col gap-3 sm:flex-row sm:items-start sm:justify-between">
            <div className="min-w-0 flex-1">
              <h2 id={id} className="flex items-start gap-2 text-sm font-bold text-amber-950"><AlertTriangle size={16} className="mt-0.5 shrink-0" aria-hidden="true" /> <span className="min-w-0">{text.title}</span></h2>
              <p className="mt-1 text-xs leading-5 text-amber-900">
                {listed ? `LAS does not have your ${listed} yet. ` : `LAS does not have all your ${text.name} details yet. `}
                Send them to LAS to update your record, and this opens once LAS has updated it.
              </p>
              {gate.declined && (
                <p role="status" className="mt-1.5 rounded-md border border-red-200 bg-red-50 px-2.5 py-1 text-xs text-red-800">
                  <b>LAS Could Not Update Your Details.</b>{gate.remark ? ` Reason: ${gate.remark}` : ''} Please check them and send again.
                </p>
              )}
            </div>
            <div className="flex flex-col items-start gap-1.5 sm:items-end">
              {gate.pending && <p role="status" className="flex items-center gap-1.5 text-xs font-semibold text-amber-950"><Clock size={14} aria-hidden="true" /> {SENT_TO_LAS}</p>}
              <Button disabled={gate.pending} title={gate.pending ? SENT_TO_LAS : undefined} onClick={() => setOpen(true)}>{text.button}</Button>
            </div>
          </div>
        </section>
      )}
      {open && <UpdateDetailsDialog kind={kind} missing={gate?.missing} onClose={() => setOpen(false)} onSent={(request) => { setOpen(false); onSent?.(request) }} />}
    </>
  )
}
