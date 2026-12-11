import { useState } from 'react'
import { AlertTriangle, Check, Send } from 'lucide-react'
import Button from '../common/Button'
import Loader from '../common/Loader'
import { resubmitLoanApplication } from '../../api/vendorApi'
import { formatLoanDate, formatMoney } from '../../utils/loans'
import { formatServerDate } from '../../utils/serverTime'
import { PUSHBACK_RETURNED, PUSHBACK_RESUBMITTED, applicationNo, pushbackOf } from '../../utils/loanApplications'
import { isWholePushback, returnedByText } from '../../utils/pushback'

// Pushback to Customer (LAS maker or checker returned a loan application): the remarks, the fields LAS asked to correct (its Required Changes, the
// only fields that can be edited), and the correction sent back to LAS as the same application. Everything LAS did not ask about is shown
// read-only and is never sent. `app.pushback` is { status, round, returnedAt, remarks, items: [{ field_key, label, remark }] } as LAS sends it.

// The six fields LAS can ask about, as the portal's loan form names them.
const FIELDS = [
  { key: 'requestedAmount', label: 'Loan amount', type: 'amount' },
  { key: 'tenureMonths', label: 'Tenure (months)', type: 'number' },
  { key: 'startDate', label: 'Start date', type: 'date' },
  { key: 'purpose', label: 'Purpose', type: 'text' },
  { key: 'collateral', label: 'Securities offered', type: 'collateral' },
  { key: 'remarks', label: 'Remarks', type: 'text' },
  { key: 'penalInterest', label: 'Penal interest', type: 'number', wholeOnly: true },
]
// What a whole-record return may correct (the backend's list for it: requestedAmount, startDate, penalInterest, remarks).
const WHOLE_EDITABLE = ['requestedAmount', 'startDate', 'penalInterest', 'remarks']

const INPUT = 'app-field min-w-0 w-full'
const asText = (app, key) => (app[key] === null || app[key] === undefined ? '' : String(app[key]))
const securities = (app) => (Array.isArray(app.collateral) ? app.collateral : []).map((c) => ({ security_name: c.security_name || '', isin: c.isin || '', quantity: String(c.quantity ?? '') }))
const sameSecurities = (a, b) => JSON.stringify(a.map((c) => [c.security_name.trim(), c.isin.trim().toUpperCase(), c.quantity.replace(/,/g, '').trim()]))
  === JSON.stringify(b.map((c) => [c.security_name.trim(), c.isin.trim().toUpperCase(), c.quantity.replace(/,/g, '').trim()]))

const dateOf = (value) => (value ? formatServerDate(value, { day: 'numeric', month: 'short', year: 'numeric' }) : '')

// The returned panel shown with the application: why it came back and what to correct, with the button that opens the form.
// `row` is any record with a `pushback` (loan application, drawdown, closure or refund request); `noun` names it ("application", "request").
// With no `onCorrect` there is no button (a record whose resubmit route is not there yet). A whole-record return says so, and who returned it.
export function PushbackNotice({ app, row = app, noun = 'application', onCorrect, done }) {
  const pushback = pushbackOf(row)
  if (!pushback) return null
  const returned = pushback.status === PUSHBACK_RETURNED
  if (!returned && pushback.status !== PUSHBACK_RESUBMITTED) return null
  if (!returned) {
    return (
      <p role="status" className="mt-2 flex items-center gap-1.5 rounded-lg border border-emerald-200 bg-emerald-50 px-3 py-2 text-xs font-semibold text-emerald-800">
        <Check size={14} aria-hidden="true" /> {done || `Resubmitted to LAS. Your corrected ${noun} is with our team again.`}
      </p>
    )
  }
  const whole = isWholePushback(pushback)
  return (
    <section aria-label="Returned for correction" className="mt-2 rounded-lg border border-red-200 bg-red-50/60 px-3 py-2.5">
      <h4 className="flex flex-wrap items-center gap-x-2 gap-y-0.5 text-[12.5px] font-extrabold text-red-800">
        <AlertTriangle size={15} aria-hidden="true" /> Action Required: Your LAS {noun} has been returned for corrections.
        <span className="text-[11px] font-semibold text-red-700/80">
          {[pushback.returnedBy && `Returned by the ${returnedByText(pushback)}`, pushback.returnedAt && `on ${dateOf(pushback.returnedAt)}`, pushback.round && `Round ${pushback.round}`].filter(Boolean).join(' · ')}
        </span>
      </h4>
      {pushback.remarks && <p className="mt-1.5 break-words text-[12px] leading-5 text-red-900"><span className="font-bold">Remarks from LAS:</span> {pushback.remarks}</p>}
      {pushback.items?.length > 0 && (
        <ul aria-label="Requested changes" className="mt-1.5 grid gap-1">
          {pushback.items.map((item) => (
            <li key={item.field_key} className="rounded-md border border-red-200 bg-white px-2.5 py-1.5 text-[12px] text-red-900">
              <b>{item.label || item.field_key}</b>{item.remark ? <span className="text-red-800/90">: {item.remark}</span> : null}
            </li>
          ))}
        </ul>
      )}
      <p className="mt-1.5 text-[11.5px] text-slate-600">
        {whole ? `Your whole ${noun} was returned. You can edit any detail, then resubmit it.` : 'Review the remarks and update the requested information. Only the fields listed above can be changed.'}
      </p>
      {onCorrect && <Button className="mt-2 min-h-8! px-3! py-1! text-[12.5px]!" onClick={onCorrect}>Correct and Resubmit</Button>}
    </section>
  )
}

// The correction form: every field is shown, only the ones LAS asked about can be edited (marked, with a red border and asterisk). Resubmit stays off
// until each of those is corrected, or confirmed as right as it is.
export default function PushbackCorrection({ app, onClose, onResubmitted }) {
  const pushback = pushbackOf(app)
  // A whole-record return (no items) opens every field the backend accepts on it; otherwise only the fields LAS asked about.
  const whole = isWholePushback(pushback)
  const asked = whole
    ? new Map(WHOLE_EDITABLE.map((key) => [key, { field_key: key, label: FIELDS.find((f) => f.key === key)?.label }]))
    : new Map((pushback?.items || []).map((item) => [item.field_key, item]))
  const initial = {
    requestedAmount: asText(app, 'requestedAmount'), tenureMonths: asText(app, 'tenureMonths'), startDate: asText(app, 'startDate'),
    purpose: asText(app, 'purpose'), remarks: asText(app, 'remarks'), penalInterest: asText(app, 'penalInterest'), collateral: securities(app),
  }
  const [values, setValues] = useState(initial)
  const [confirmed, setConfirmed] = useState(() => new Set())
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')

  const changed = (key) => (key === 'collateral'
    ? !sameSecurities(values.collateral, initial.collateral)
    : String(values[key]).replace(/,/g, '').trim() !== String(initial[key]).replace(/,/g, '').trim())
  // 'editable' is a field of a whole-record return: nothing is flagged, so nothing has to be corrected or confirmed before resubmitting.
  const state = (key) => (!asked.has(key) ? 'locked' : changed(key) ? 'changed' : whole ? 'editable' : confirmed.has(key) ? 'confirmed' : 'open')
  const open = [...asked.keys()].filter((key) => FIELDS.some((f) => f.key === key) && state(key) === 'open')
  const set = (key, value) => { setValues((current) => ({ ...current, [key]: value })); setConfirmed((c) => { const next = new Set(c); next.delete(key); return next }) }
  const setSecurity = (index, patch) => set('collateral', values.collateral.map((row, i) => (i === index ? { ...row, ...patch } : row)))

  const send = async (event) => {
    event.preventDefault()
    if (open.length || busy) return
    setBusy(true)
    setError('')
    // Only what LAS asked about and the customer changed goes back; the rest of the application is LAS's own, untouched.
    const changes = {}
    for (const key of asked.keys()) {
      if (!FIELDS.some((f) => f.key === key) || state(key) !== 'changed') continue
      changes[key] = key === 'requestedAmount' ? Number(String(values[key]).replace(/,/g, '')) : key === 'tenureMonths' ? (values[key] === '' ? null : Number(values[key])) : key === 'penalInterest' ? (values[key] === '' ? null : Number(values[key])) : values[key]
    }
    try {
      await resubmitLoanApplication(app.id, { changes, confirmed: [...asked.keys()].filter((key) => state(key) === 'confirmed') })
      onResubmitted()
    } catch (err) {
      setError(err?.message || 'Your corrected application could not be sent. Please try again.')
    } finally {
      setBusy(false)
    }
  }

  return (
    <form onSubmit={send} aria-label={`Correct application ${app.id}`} className="mt-2 rounded-lg border border-[#dce5ef] bg-white p-3">
      <h4 className="text-[13px] font-extrabold text-navy-950">Correct Application {applicationNo(app.id)}</h4>
      <p className="mt-0.5 text-[11.5px] text-slate-500">
        {whole ? 'Your whole application was returned: change what needs correcting, then resubmit. Fields that cannot be changed here are read-only.'
          : <>Fields marked <span className="font-bold text-red-600">*</span> were returned by LAS. All other fields are read-only.</>}
      </p>
      <div className="mt-2 grid gap-3 sm:grid-cols-2">
        {FIELDS.filter((field) => !field.wholeOnly || whole).map((field) => {
          const status = state(field.key)
          const editable = status !== 'locked'
          const id = `pushback-${app.id}-${field.key}`
          const flag = asked.get(field.key)
          const common = {
            id, readOnly: !editable, 'aria-readonly': !editable || undefined,
            className: `${INPUT} ${editable ? (status === 'open' ? 'app-field--flagged' : '') : 'app-field--locked'}`,
          }
          return (
            <div key={field.key} className={field.type === 'collateral' ? 'sm:col-span-2' : ''}>
              <label htmlFor={id} className={`mb-1 block text-[12.5px] font-semibold ${editable && status === 'open' ? 'text-red-700' : 'text-navy-900'}`}>
                {field.label}{editable && !whole && <span className="ml-1 text-red-600" aria-hidden="true">*</span>}
              </label>
              {field.type === 'collateral' ? (
                <div className="grid gap-1.5">
                  {values.collateral.length === 0 && <p className="text-[12px] text-slate-500">None listed.</p>}
                  {values.collateral.map((row, index) => (
                    <div key={index} className="grid grid-cols-[1fr_9rem_6rem_auto] gap-1.5 max-sm:grid-cols-2">
                      <input aria-label={`Security ${index + 1} name`} {...common} id={`${id}-${index}`} value={row.security_name} onChange={(e) => setSecurity(index, { security_name: e.target.value })} />
                      <input aria-label={`Security ${index + 1} ISIN`} {...common} id={`${id}-${index}-isin`} value={row.isin} onChange={(e) => setSecurity(index, { isin: e.target.value })} />
                      <input aria-label={`Security ${index + 1} quantity`} {...common} id={`${id}-${index}-qty`} inputMode="decimal" value={row.quantity} onChange={(e) => setSecurity(index, { quantity: e.target.value })} />
                      {editable && <button type="button" className="text-[12px] font-semibold text-red-700 hover:underline" onClick={() => set('collateral', values.collateral.filter((_, i) => i !== index))}>Remove</button>}
                    </div>
                  ))}
                  {editable && <button type="button" className="justify-self-start text-[12px] font-bold text-brand-700 hover:underline" onClick={() => set('collateral', [...values.collateral, { security_name: '', isin: '', quantity: '' }])}>Add a security</button>}
                </div>
              ) : (
                <input {...common} type={field.type === 'date' ? 'date' : 'text'} inputMode={field.type === 'amount' || field.type === 'number' ? 'decimal' : undefined}
                  value={values[field.key]} onChange={(e) => set(field.key, e.target.value)} />
              )}
              {field.key === 'requestedAmount' && !editable && values.requestedAmount && <p className="mt-0.5 text-[11px] text-slate-500">{formatMoney(Number(values.requestedAmount), app.currency || 'INR')}</p>}
              {field.key === 'startDate' && !editable && values.startDate && <p className="mt-0.5 text-[11px] text-slate-500">{formatLoanDate(values.startDate)}</p>}
              {flag && !whole && (
                <div className="mt-1 text-[11.5px]">
                  {flag.remark && status === 'open' && <p className="font-medium text-red-700">LAS: {flag.remark}</p>}
                  {status === 'open' && (
                    <label className="mt-0.5 inline-flex items-center gap-1.5 text-slate-600">
                      <input type="checkbox" className="size-3.5 accent-brand-600" checked={false} onChange={() => setConfirmed((c) => new Set(c).add(field.key))} /> This is correct as entered
                    </label>
                  )}
                  {status === 'changed' && <p className="font-medium text-emerald-700">Updated. It will be checked again by LAS.</p>}
                  {status === 'confirmed' && (
                    <p className="font-medium text-emerald-700">
                      Marked as correct as entered.{' '}
                      <button type="button" className="text-slate-500 underline" onClick={() => setConfirmed((c) => { const next = new Set(c); next.delete(field.key); return next })}>Undo</button>
                    </p>
                  )}
                </div>
              )}
            </div>
          )
        })}
      </div>
      {error && <p role="alert" className="mt-2 text-xs font-semibold text-red-700">{error}</p>}
      {open.length > 0 && <p className="mt-2 text-[11.5px] text-amber-800">Still to correct or confirm: {open.map((key) => asked.get(key)?.label || key).join(', ')}.</p>}
      <div className="mt-3 flex flex-wrap items-center gap-2">
        <Button type="submit" className="min-h-8! px-3! py-1! text-[12.5px]!" disabled={busy || open.length > 0}>
          {busy ? <><Loader /> Sending…</> : <><Send size={14} /> Resubmit to LAS</>}
        </Button>
        <Button type="button" variant="secondary" className="min-h-8! px-3! py-1! text-[12.5px]!" onClick={onClose} disabled={busy}>Cancel</Button>
      </div>
    </form>
  )
}
