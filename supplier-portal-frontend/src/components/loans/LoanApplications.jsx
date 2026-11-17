import { useCallback, useEffect, useState } from 'react'
import { AlertCircle, Check, CheckCircle2, ClipboardList, Clock, FilePlus2, RefreshCw, Wrench, X } from 'lucide-react'
import Button from '../common/Button'
import Loader from '../common/Loader'
import { LasForm } from '../../las/LasForms'
import { getMyLoanApplications } from '../../api/vendorApi'
import { applicationSteps, blocksNewApplication, statusOf } from '../../utils/loanApplications'
import { formatLoanDate, formatMoney, formatRate } from '../../utils/loans'
import { formatServerDate } from '../../utils/serverTime'
import { loanTypeText } from '../../utils/collateral'
import { CollateralTable } from './Collateral'

const card = 'rounded-[10px] border border-[#e6ebf2] bg-white shadow-[0_1px_2px_rgb(11_55_104/0.06),0_2px_6px_rgb(11_55_104/0.05)]'

// Each step's dot and the words a screen reader hears.
const STEP_LOOK = {
  done: { dot: 'bg-emerald-500 text-white', icon: Check, words: 'Done' },
  current: { dot: 'bg-[#1265c8] text-white ring-4 ring-[#1265c8]/15', icon: Clock, words: 'In progress' },
  stopped: { dot: 'bg-red-500 text-white', icon: X, words: 'Rejected' },
  upcoming: { dot: 'border border-[#c5d5e5] bg-white text-[#9aaabd]', icon: null, words: 'Not started' },
}

// Submitted to LAS -> Decision, as a compact stepper.
function Tracker({ app }) {
  const steps = applicationSteps(app)
  return (
    <ol className="mt-2 grid max-w-md grid-cols-2" aria-label={`Application ${app.id} progress`}>
      {steps.map((step, index) => {
        const look = STEP_LOOK[step.state]
        const Icon = look.icon
        return (
          <li key={step.key} data-state={step.state} className="relative flex min-w-0 flex-col items-center px-0.5 text-center">
            {index > 0 && <span className={`absolute right-1/2 top-3 h-0.5 w-full -translate-y-1/2 ${steps[index - 1].state === 'done' ? 'bg-emerald-400' : 'bg-[#e6ebf2]'}`} aria-hidden="true" />}
            <span className={`relative z-10 grid size-6 place-items-center rounded-full text-[11px] font-bold ${look.dot}`} aria-hidden="true">{Icon ? <Icon size={12} strokeWidth={3} /> : index + 1}</span>
            <p className={`mt-1 text-[11.5px] font-bold leading-4 ${step.state === 'upcoming' ? 'text-[#8a94a6]' : 'text-[#22354c]'}`}>{step.label} <span className="sr-only">({look.words})</span></p>
            {step.note && <p className="text-[10.5px] leading-4 text-[#637690]">{step.note}</p>}
            {step.at && <p className="text-[10.5px] leading-4 text-[#8a94a6]">{formatServerDate(step.at)}</p>}
          </li>
        )
      })}
    </ol>
  )
}

const securitiesText = (collateral) => (Array.isArray(collateral) ? collateral : [])
  .map((c) => `${c.security_name}${c.isin ? ` (${c.isin})` : ''} × ${c.quantity}`)
  .join('; ')

function ApplicationCard({ app }) {
  const status = statusOf(app)
  const facts = [
    ['Loan type', loanTypeText(app.loanType)],
    ['Amount', formatMoney(app.requestedAmount, app.currency || 'INR')],
    ['Tenure', app.tenureMonths ? `${app.tenureMonths} month${Number(app.tenureMonths) === 1 ? '' : 's'}` : ''],
    ['Start date', app.startDate ? formatLoanDate(app.startDate) : ''],
    ['End date', app.endDate ? formatLoanDate(app.endDate) : ''],
    ['Submitted', app.submittedAt ? formatServerDate(app.submittedAt) : ''],
    ['Sanction No.', app.sanctionNo || ''],
    ['Penal interest', formatRate(app.penalInterest)],
  ].filter(([, value]) => value && value !== '—')
  return (
    <article className="min-w-0 rounded-lg border border-[#e6ebf2] bg-white px-3 py-2.5" aria-labelledby={`loan-app-${app.id}`}>
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div className="min-w-0">
          <h3 id={`loan-app-${app.id}`} className="text-[13px] font-extrabold text-navy-950">LAS application {app.id}</h3>
          <p className="break-words text-[11.5px] text-slate-600">{app.purpose}</p>
        </div>
        <span data-status={app.status} className={`inline-flex shrink-0 whitespace-nowrap rounded-full border px-2.5 py-0.5 text-[11px] font-bold ${status.tone}`}>{status.text}</span>
      </div>

      <dl className="mt-1.5 grid grid-cols-2 gap-x-4 gap-y-1 sm:grid-cols-3 lg:grid-cols-6">
        {facts.map(([term, value]) => (
          <div key={term} className="min-w-0">
            <dt className="text-[10px] font-bold uppercase tracking-[0.06em] text-slate-500">{term}</dt>
            <dd className="break-words text-[12.5px] font-semibold text-navy-900">{value}</dd>
          </div>
        ))}
      </dl>
      {app.collateral?.length > 0 && <p className="mt-1 break-words text-[11.5px] text-slate-600"><span className="font-semibold text-slate-500">Securities:</span> {securitiesText(app.collateral)}</p>}
      <CollateralTable items={app.lasCollateral} label="Collateral" note="Set by LAS" />

      <Tracker app={app} />

      {app.status === '04' && (
        <p className="mt-2 flex items-start gap-1.5 rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-xs text-amber-900">
          <Wrench size={14} className="mt-px shrink-0" aria-hidden="true" /> <span><b>Correction Required.</b> LAS is correcting this application. Nothing is needed from you.</span>
        </p>
      )}
      {app.status === '03' && (
        <p className="mt-2 rounded-lg border border-red-200 bg-red-50 px-3 py-2 text-xs text-red-800">
          <b>Rejected.</b>{app.decisionRemark ? ` Reason: ${app.decisionRemark}` : ''} You can apply again.
        </p>
      )}
      {app.status === '02' && (
        <p className="mt-2 flex items-center gap-1.5 rounded-lg border border-emerald-200 bg-emerald-50 px-3 py-2 text-xs text-emerald-800">
          <CheckCircle2 size={14} aria-hidden="true" /> Approved{app.sanctionNo ? ` · Sanction No. ${app.sanctionNo}` : ''}. It appears under Sanctions below.
        </p>
      )}
    </article>
  )
}

// My loan applications on Loans & Sanctions: apply for a loan (sent straight to LAS, where it is Pending with the LAS
// maker) and follow each application's LAS status. One can be pending with LAS at a time.
export default function LoanApplications() {
  const [data, setData] = useState(null)
  const [error, setError] = useState('')
  const [loading, setLoading] = useState(true)
  const [formOpen, setFormOpen] = useState(false)
  const [notice, setNotice] = useState('')

  const load = useCallback(() => {
    setLoading(true)
    setError('')
    return Promise.resolve()
      .then(() => getMyLoanApplications())
      .then((body) => setData({ items: Array.isArray(body?.applications) ? body.applications : [], lasUnavailable: Boolean(body?.lasUnavailable) }))
      .catch((err) => setError(err?.message || 'Your loan applications can’t be loaded right now. Please try again in a little while.'))
      .finally(() => setLoading(false))
  }, [])
  useEffect(() => { load() }, [load])
  const closeForm = useCallback(() => setFormOpen(false), [])

  const items = data?.items || []
  const open = items.find(blocksNewApplication)
  // Off while one is with LAS (01 / 04), and while LAS can't be read (whether one is open is not known, and LAS could not
  // take a new one anyway).
  const canApply = Boolean(data) && !data.lasUnavailable && !open

  const submitted = (application) => {
    setFormOpen(false)
    setNotice(application?.id
      ? `Sent to LAS. Application ${application.id} is Pending with the LAS maker.`
      : 'Sent to LAS. Your application is Pending with the LAS maker.')
    load()
  }

  return (
    <section className={`${card} min-w-0 px-3.5 py-3`} aria-labelledby="loan-applications-title">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div className="min-w-0">
          <h2 id="loan-applications-title" className="flex items-center gap-2 text-[13px] font-extrabold text-[#22354c]">
            <ClipboardList size={16} className="text-brand-600" aria-hidden="true" /> My loan applications
            {items.length > 0 && <span className="rounded-full bg-[#eaf3ff] px-2 py-0.5 text-[11px] font-bold text-brand-700">{items.length}</span>}
          </h2>
          <p className="text-[11.5px] text-slate-500">
            {open
              ? 'You can apply again once LAS has decided your current application.'
              : 'Apply here; your application goes straight to LAS, where the LAS maker and checker decide it.'}
          </p>
        </div>
        <div className="flex items-center gap-2">
          {data && <button type="button" onClick={load} disabled={loading} aria-label="Refresh loan applications" title="Refresh" className="interactive-icon min-h-8! min-w-8!">{loading ? <Loader /> : <RefreshCw size={15} />}</button>}
          <Button className="min-h-8! px-3! py-1! text-[12.5px]!" onClick={() => { setNotice(''); setFormOpen(true) }} disabled={!canApply} title={open ? 'You already have an application with LAS' : undefined}>
            <FilePlus2 size={15} /> Apply for a loan
          </Button>
        </div>
      </div>

      {notice && <p role="status" className="mt-2 rounded-lg border border-emerald-200 bg-emerald-50 px-3 py-2 text-xs font-semibold text-emerald-800">{notice}</p>}
      {data?.lasUnavailable && (
        <p role="status" className="mt-2 rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-xs text-amber-900">LAS can’t be reached right now, so your applications can’t be shown. Please try again in a little while.</p>
      )}
      {error && data && <p role="alert" className="mt-2 text-xs font-semibold text-red-700">{error}</p>}

      <div className="mt-2">
        {loading && !data ? (
          <p role="status" className="flex items-center gap-2 text-xs font-semibold text-slate-600"><Loader /> Loading your loan applications…</p>
        ) : error && !data ? (
          <div className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-red-200 bg-red-50 px-3 py-2">
            <p className="flex items-center gap-1.5 text-xs font-semibold text-red-700"><AlertCircle size={14} aria-hidden="true" /> {error}</p>
            <Button variant="secondary" className="min-h-8! px-3! py-1! text-[12px]!" onClick={load}><RefreshCw size={14} /> Try again</Button>
          </div>
        ) : items.length === 0 ? (
          data?.lasUnavailable ? null : <p className="text-xs text-slate-500">You have no loan applications yet. Choose Apply for a loan to send one to LAS; you can follow its status here.</p>
        ) : (
          <div className="grid gap-2">
            {items.map((app) => <ApplicationCard key={app.id} app={app} />)}
          </div>
        )}
      </div>

      {/* LAS's own New loan application (src/las), with the signed-in customer fixed. */}
      {formOpen && <LasForm kind="sanction" onClose={closeForm} onSaved={submitted} />}
    </section>
  )
}
