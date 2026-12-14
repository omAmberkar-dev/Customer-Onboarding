import InfoTip from '../common/InfoTip'
import { useCallback, useEffect, useState } from 'react'
import { toast } from '../common/Toast'
import { AlertCircle, ArrowDown, ArrowUp, ArrowUpDown, ChevronDown, ChevronRight, ClipboardList, Eye, FilePlus2, RefreshCw, Search } from 'lucide-react'
import StatusBadge from '../common/StatusBadge'
import Button from '../common/Button'
import Loader from '../common/Loader'
import { SkeletonRegion, Bone } from '../common/Skeleton'
import { LasForm } from '../../las/LasForms'
import { getMyLoanApplications } from '../../api/vendorApi'
import { useFinance } from '../../utils/finance'
import { APPLICATION_TABS, applicationNo, inTab, isReturnedToCustomer, pushbackOf, statusOf, tabCounts } from '../../utils/loanApplications'
import { DOCUMENTS, formatMoney, formatRate } from '../../utils/loans'
import { formatServerDate } from '../../utils/serverTime'
import { loanTypeText } from '../../utils/collateral'
import { CollateralTable } from './Collateral'
import FeesCharges from './FeesCharges'
import { PushbackNotice } from './PushbackCorrection'
import SanctionDetailsDialog from './SanctionDetailsDialog'
import DetailsNotice from '../readiness/DetailsReadiness'
import usePhoneLayout from '../../hooks/usePhoneLayout'
import useReadiness from '../../hooks/useReadiness'
import { gateOf } from '../../utils/readiness'

const card = 'rounded-[10px] border border-[#dce5ef] bg-white shadow-[0_1px_3px_rgb(16_42_76/0.04)]'

// The sanction LAS holds for an application (same row id, or the sanction number once approved): it carries the processed amount and the fees.
const sanctionFor = (app, sanctions) => (Array.isArray(sanctions) ? sanctions : [])
  .find((s) => String(s.id) === String(app.id) || (app.sanctionNo && s.sanctionNo && String(s.sanctionNo) === String(app.sanctionNo))) || null
const hasPushback = (app) => Boolean(pushbackOf(app))
const hasFees = (app) => Array.isArray(app.sanction?.fees) && app.sanction.fees.length > 0

// The approved facility (LAS's own utilised, outstanding and available figures) of the application's sanction, with its drawdowns.
// Only an approved sanction is a facility, so an application still under review has none.
const facilityFor = (app, facilities, drawdowns) => {
  if (!app.sanctionNo) return null
  const f = facilities.find((x) => String(x.sanctionNo) === String(app.sanctionNo))
  if (!f) return null
  return { ...f, drawdownNos: drawdowns.filter((d) => d.sanctionNo && d.sanctionNo === f.sanctionNo).map((d) => d.disbursementNo || `Request ${d.applicationNo}`) }
}

// The sanction memo of the application's sanction, opened in the document viewer (it was the sanction card's View button).
function MemoButton({ app, onViewDocument }) {
  if (!app.sanction?.hasDocument || !onViewDocument) return null
  return (
    <button type="button" onClick={() => onViewDocument(DOCUMENTS.sanction(app.sanction))} className="inline-flex min-h-8 items-center gap-1 rounded-lg border border-brand-600 bg-brand-600 px-2.5 text-[12px] font-semibold text-white hover:bg-brand-700">
      <Eye size={13} aria-hidden="true" /> View memo
    </button>
  )
}

const securitiesText = (collateral) => (Array.isArray(collateral) ? collateral : [])
  .map((c) => `${c.security_name}${c.isin ? ` (${c.isin})` : ''} × ${c.quantity}`)
  .join('; ')

// One application: a table row of its facts and where it stands, and (under Details) the securities the customer listed and the
// collateral LAS set against it. A rejected or returned application says so in its status cell, where the customer looks.
function ApplicationRows({ app, columns, onOpen, onViewDocument }) {
  // An application returned to the customer opens on its remarks, so the action is the first thing seen.
  const [open, setOpen] = useState(isReturnedToCustomer(app))
  const status = statusOf(app)
  const hasDetails = (app.collateral?.length || 0) > 0 || (app.lasCollateral?.length || 0) > 0 || (app.sanction?.collateral?.length || 0) > 0 || hasFees(app) || hasPushback(app)
  const detailId = `loan-app-${app.id}-details`
  return (
    <tbody id={`loans-sanction-${app.id}`} data-application={app.id} className="border-b border-[#e6edf5]">
      <tr className="align-top">
        <th scope="row" className="px-3 py-3 text-left font-normal">
          {/* The number opens the sanction's details as a pop-up (LAS's record pop-up), for a returned application too. */}
          <button type="button" onClick={() => onOpen(app)} aria-label={`Open details of application ${applicationNo(app.id)}`} className="block text-left text-[13px] font-bold text-navy-900 underline decoration-[#b9d3f0] decoration-2 underline-offset-4 hover:text-brand-700">{applicationNo(app.id)}</button>
        </th>
        {columns.map((c) => <td key={c.label} className={`whitespace-nowrap px-3 py-3 text-[13px] text-navy-900 ${c.right ? 'text-right tabular-nums' : ''} ${c.label.endsWith('Date') ? 'min-w-[7rem]' : ''}`} style={{ whiteSpace: 'nowrap' }}>{c.value(app) || ''}</td>)}
        <td className="px-3 py-3">
          <StatusBadge data-status={app.status} tone={status.tone}>{status.text}</StatusBadge>
          {app.status === '04' && <p className="mt-1 max-w-48 text-[11px] leading-4 text-amber-800">LAS is correcting this application. Nothing is needed from you.</p>}
          {app.status === '03' && <p className="mt-1 max-w-48 text-[11px] leading-4 text-red-700">{app.decisionRemark ? `Reason: ${app.decisionRemark}. ` : ''}You can apply again.</p>}
        </td>
        <td className="px-3 py-3 text-right">
          <div className="flex flex-wrap items-center justify-end gap-1.5">
            <MemoButton app={app} onViewDocument={onViewDocument} />
            {hasDetails && (
            <button type="button" onClick={() => setOpen((v) => !v)} aria-expanded={open} aria-controls={open ? detailId : undefined} className="inline-flex min-h-8 items-center gap-1 rounded-lg px-2 text-[12px] font-semibold text-brand-700 hover:bg-[#e8f1fc]">
              {open ? <ChevronDown size={14} aria-hidden="true" /> : <ChevronRight size={14} aria-hidden="true" />} Details<span className="sr-only"> of application {applicationNo(app.id)}</span>
            </button>
            )}
          </div>
        </td>
      </tr>
      {open && (
        <tr id={detailId}>
          <td colSpan={columns.length + 3} className="bg-[#f7fafd] px-3 pb-2.5 pt-0.5">
            <PushbackNotice app={app} onCorrect={() => onOpen(app)} />
            {app.collateral?.length > 0 && <p className="mt-1.5 break-words text-[11.5px] text-slate-600"><span className="font-semibold text-slate-500">Securities:</span> {securitiesText(app.collateral)}</p>}
            <CollateralTable items={app.sanction?.collateral} label="Sanction collateral" />
            <CollateralTable items={app.lasCollateral} label="Collateral" note="Set by LAS" />
            <FeesCharges fees={app.sanction?.fees} available={app.sanction?.feesAvailable !== false} />
          </td>
        </tr>
      )}
    </tbody>
  )
}

function ApplicationCard({ app, columns, index, onOpen, onViewDocument }) {
  const [open, setOpen] = useState(isReturnedToCustomer(app))
  const status = statusOf(app)
  const hasDetails = (app.collateral?.length || 0) > 0 || (app.lasCollateral?.length || 0) > 0 || (app.sanction?.collateral?.length || 0) > 0 || hasFees(app) || hasPushback(app)
  return (
    <article id={`loans-sanction-${app.id}`} role="listitem" style={{ '--card-index': index }} className="mobile-record-card rounded-lg border border-[#dce5ef] bg-white p-3 shadow-[0_1px_2px_rgb(11_55_104/0.05)]">
      <div className="flex items-start justify-between gap-3"><div className="min-w-0"><p className="text-[10px] font-bold uppercase tracking-[0.04em] text-slate-500">Application</p><h3 className="break-words text-sm font-extrabold"><button type="button" onClick={() => onOpen(app)} aria-label={`Open details of application ${applicationNo(app.id)}`} className="text-left text-brand-700 hover:underline">{applicationNo(app.id)}</button></h3></div><StatusBadge data-status={app.status} tone={status.tone}>{status.text}</StatusBadge></div>
      <dl className="mt-3 grid grid-cols-2 gap-x-3 gap-y-2 border-t border-[#edf2f7] pt-2.5 text-xs">
        {columns.map((c) => <div key={c.label} className={c.label === 'Loan Type' ? 'col-span-2 min-w-0' : 'min-w-0'}><dt className="text-[10px] font-bold uppercase tracking-[0.04em] text-slate-500">{c.label}</dt><dd className={`mt-0.5 break-words font-semibold text-navy-900 ${c.right ? 'tabular-nums' : ''}`}>{c.value(app) || ''}</dd></div>)}
      </dl>
      {app.status === '04' && <p className="mt-3 text-[11px] text-amber-800">LAS is correcting this application. Nothing is needed from you.</p>}
      {app.status === '03' && <p className="mt-3 text-[11px] text-red-700">{app.decisionRemark ? `Reason: ${app.decisionRemark}. ` : ''}You can apply again.</p>}
      <div className="mt-3"><MemoButton app={app} onViewDocument={onViewDocument} /></div>
      {hasDetails && <><button type="button" onClick={() => setOpen((value) => !value)} aria-expanded={open} className="mt-3 inline-flex min-h-10 items-center gap-1 rounded-lg px-2.5 text-xs font-bold text-brand-700 hover:bg-brand-50">{open ? <ChevronDown size={14} /> : <ChevronRight size={14} />} {open ? 'Hide details' : 'View details'}</button>{open && <div className="mt-2 border-t border-[#edf2f7] pt-2"><PushbackNotice app={app} onCorrect={() => onOpen(app)} />{app.collateral?.length > 0 && <p className="break-words text-[11.5px] text-slate-600"><span className="font-semibold text-slate-500">Securities:</span> {securitiesText(app.collateral)}</p>}<CollateralTable items={app.sanction?.collateral} label="Sanction collateral" />
            <CollateralTable items={app.lasCollateral} label="Collateral" note="Set by LAS" /><FeesCharges fees={app.sanction?.fees} available={app.sanction?.feesAvailable !== false} /></div>}</>}
    </article>
  )
}

// The amount the LAS maker and checker processed (the sanction's limit) once the sanction exists; what was applied for until then.
const amountOf = (a) => {
  const value = a.sanction?.limit != null && a.sanction.limit !== '' ? a.sanction.limit : a.requestedAmount
  return value === null || value === undefined || value === '' || Number.isNaN(Number(value)) ? null : Number(value)
}
// As LAS's tables read: Indian grouping and always two decimals, no currency sign.
const plainAmount = (value) => (value === null || value === 0 ? '' : value.toLocaleString('en-IN', { minimumFractionDigits: 2, maximumFractionDigits: 2 }))
// dd-mm-yyyy, as LAS's tables show a date.
const dmy = (value) => (/^\d{4}-\d{2}-\d{2}/.test(value || '') ? `${value.slice(8, 10)}-${value.slice(5, 7)}-${value.slice(0, 4)}` : '')

// The table's columns after the application number: its heading, how a row's cell reads, and whether it is a figure.
const COLUMNS = [
  // "LAS" when the application carries no loan type of its own (a sanction made in LAS).
  { label: 'Loan Type', value: (a) => loanTypeText(a.loanType) || 'LAS' },
  // Plain figure, no currency sign (the column heading says it is an amount). `sort` is what the heading's arrows order by.
  { label: 'Amount', right: true, value: (a) => plainAmount(amountOf(a)), sort: (a) => amountOf(a) ?? -Infinity },
  { label: 'Tenure', value: (a) => (a.tenureMonths ? `${a.tenureMonths} month${Number(a.tenureMonths) === 1 ? '' : 's'}` : ''), sort: (a) => Number(a.tenureMonths) || 0 },
  { label: 'Start Date', value: (a) => dmy(a.startDate), sort: (a) => a.startDate || '' },
  { label: 'End Date', value: (a) => dmy(a.endDate), sort: (a) => a.endDate || '' },
  { label: 'Submitted', value: (a) => (a.submittedAt ? formatServerDate(a.submittedAt) : ''), sort: (a) => a.submittedAt || '' },
  { label: 'Penal Interest', value: (a) => (a.penalInterest === null || a.penalInterest === undefined || a.penalInterest === '' ? '' : formatRate(a.penalInterest)) },
  { label: 'Sanction No.', value: (a) => a.sanctionNo },
  { label: 'Utilised', right: true, value: (a) => (a.facility ? formatMoney(a.facility.utilised, a.facility.currency) : '') },
  { label: 'Outstanding', right: true, value: (a) => (a.facility ? (a.facility.outstandingPrincipal === null ? 'Can’t Be Shown' : formatMoney(a.facility.outstandingPrincipal, a.facility.currency)) : '') },
  { label: 'Available', right: true, value: (a) => (a.facility ? formatMoney(a.facility.available, a.facility.currency) : '') },
  { label: 'Drawdowns', value: (a) => (a.facility?.drawdownNos.length ? a.facility.drawdownNos.join(', ') : '') },
  { label: 'Valid Until', value: (a) => dmy(a.facility?.validUntil), sort: (a) => a.facility?.validUntil || '' },
]

// The table is laid out as LAS's own: a toolbar (search, status, record count), light header band with sortable headings, and a Totals row.
const SORT_FIELD = { application: { sort: (a) => applicationNo(a.id) }, status: { sort: (a) => statusOf(a).text } }

function SortHead({ id, label, right, sort, onSort }) {
  const on = sort.key === id
  const Icon = !on ? ArrowUpDown : sort.dir === 'asc' ? ArrowUp : ArrowDown
  return (
    <th scope="col" aria-sort={on ? (sort.dir === 'asc' ? 'ascending' : 'descending') : undefined} className={`whitespace-nowrap px-3 py-2.5 text-[12.5px] font-bold text-navy-900 ${right ? 'text-right' : ''}`}>
      <button type="button" onClick={() => onSort(id)} className={`inline-flex items-center gap-1.5 hover:text-brand-700 ${right ? 'flex-row-reverse' : ''}`}>
        {label}<Icon size={12} className={on ? 'text-brand-700' : 'text-slate-400'} aria-hidden="true" />
      </button>
    </th>
  )
}

function ApplicationsTable({ items, onOpen, onViewDocument }) {
  const phone = usePhoneLayout()
  const [search, setSearch] = useState('')
  const [statusFilter, setStatusFilter] = useState('')
  const [sort, setSort] = useState({ key: 'application', dir: 'desc' })
  // A column no application has a value for (Tenure, Submitted, ...) is left out rather than shown empty.
  const shown = COLUMNS.filter((c) => items.some((app) => c.value(app)))
  // Valid Until is the same date as End Date: with End Date on show it is left out.
  const columns = shown.some((c) => c.label === 'End Date') ? shown.filter((c) => c.label !== 'Valid Until') : shown
  const statuses = [...new Set(items.map((app) => statusOf(app).text))]
  const needle = search.trim().toLowerCase()
  const visible = items.filter((app) => (!statusFilter || statusOf(app).text === statusFilter)
    && (!needle || [applicationNo(app.id), app.sanctionNo, app.purpose, ...columns.map((c) => c.value(app))].some((text) => String(text ?? '').toLowerCase().includes(needle))))
  const valueOf = (key) => (SORT_FIELD[key] || COLUMNS.find((c) => c.label === key) || {}).sort || ((app) => (COLUMNS.find((c) => c.label === key)?.value(app) ?? ''))
  const ordered = [...visible].sort((a, b) => {
    const x = valueOf(sort.key)(a), y = valueOf(sort.key)(b)
    const cmp = typeof x === 'number' && typeof y === 'number' ? x - y : String(x ?? '').localeCompare(String(y ?? ''), 'en', { numeric: true })
    return sort.dir === 'asc' ? cmp : -cmp
  })
  const onSort = (key) => setSort((now) => ({ key, dir: now.key === key && now.dir === 'desc' ? 'asc' : 'desc' }))
  const total = visible.reduce((sum, app) => sum + (amountOf(app) ?? 0), 0)
  const field = 'h-10 rounded-lg border border-[#c5d5e5] bg-white px-3 text-[13px] text-navy-900 outline-none focus:border-brand-600 focus:ring-2 focus:ring-brand-600/20'
  const toolbar = (
    <div className="flex flex-wrap items-center gap-2 border-b border-[#edf2f7] bg-white px-3 py-2.5">
      <label className="relative block min-w-44 flex-1 sm:max-w-64">
        <span className="sr-only">Search applications</span>
        <Search size={15} className="pointer-events-none absolute left-3 top-3 text-slate-400" aria-hidden="true" />
        <input value={search} onChange={(event) => setSearch(event.target.value)} placeholder="Search applications…" className={`${field} w-full pl-9!`} />
      </label>
      <label className="block">
        <span className="sr-only">Filter by status</span>
        <select value={statusFilter} onChange={(event) => setStatusFilter(event.target.value)} className={`${field} min-w-36`}>
          <option value="">All Statuses</option>
          {statuses.map((text) => <option key={text} value={text}>{text}</option>)}
        </select>
      </label>
      <span className="rounded-md bg-[#e8f1fc] px-2.5 py-1.5 text-[13px] font-semibold text-brand-700" role="status">{visible.length} {visible.length === 1 ? 'Record' : 'Records'}</span>
    </div>
  )
  if (phone) {
    return (
      <div>
        {toolbar}
        <div className="mt-2 grid gap-2" role="list" aria-label="My loan applications">
          {ordered.map((app, index) => <ApplicationCard key={app.id} app={app} columns={columns} index={index} onOpen={onOpen} onViewDocument={onViewDocument} />)}
        </div>
      </div>
    )
  }
  const showTotals = columns.some((c) => c.label === 'Amount') && visible.length > 0
  return (
    <div className="overflow-hidden rounded-lg border border-[#dce5ef] bg-white">
      {toolbar}
      <div className="overflow-x-auto">
        <table className="w-full min-w-[78rem] border-collapse text-left" aria-label="My loan applications">
          <thead>
            <tr className="bg-[#eaf2fb]">
              <SortHead id="application" label="Application No." sort={sort} onSort={onSort} />
              {columns.map((c) => <SortHead key={c.label} id={c.label} label={c.label} right={c.right} sort={sort} onSort={onSort} />)}
              <SortHead id="status" label="Status" sort={sort} onSort={onSort} />
              <th scope="col" className="px-3 py-2.5"><span className="sr-only">Details</span></th>
            </tr>
          </thead>
          {ordered.map((app) => <ApplicationRows key={app.id} app={app} columns={columns} onOpen={onOpen} onViewDocument={onViewDocument} />)}
          {showTotals && (
            <tfoot>
              <tr className="bg-[#eaf2fb] text-[13px] font-bold text-navy-900">
                <th scope="row" className="px-3 py-2.5 text-left">Totals</th>
                {columns.map((c) => <td key={c.label} className={`px-3 py-2.5 ${c.right ? 'text-right tabular-nums' : ''}`}>{c.label === 'Amount' ? plainAmount(total) : ''}</td>)}
                <td /><td />
              </tr>
            </tfoot>
          )}
        </table>
      </div>
      {visible.length === 0 && <p className="px-3 py-4 text-[13px] text-slate-500">No applications match.</p>}
    </div>
  )
}

// My loan applications on Application & Sanction: apply for a loan (sent straight to LAS, where it is Pending with the LAS
// maker) and follow each application's LAS status. One can be pending with LAS at a time.
export default function LoanApplications({ sanctions = [], onViewDocument, openApplyOnLoad = false }) {
  const [data, setData] = useState(null)
  const [error, setError] = useState('')
  const [loading, setLoading] = useState(true)
  const [formOpen, setFormOpen] = useState(false)
  // Opened from the Dashboard's Apply for a loan: the form is opened once the list can take an application (see canApply below).
  const [applyPending, setApplyPending] = useState(openApplyOnLoad)
  const [detailsOf, setDetailsOf] = useState(null) // { id, tab }: the application whose sanction details are open, on Details or History
  const [tab, setTab] = useState('all') // the status tab (LAS's Applications & Sanctions tabs)
  const readiness = useReadiness()
  const finance = useFinance()
  // LAS must hold the Demat details before a loan application (the Bank details do not matter here).
  const demat = gateOf(readiness.data, 'demat')

  const load = useCallback(() => {
    setLoading(true)
    setError('')
    return Promise.resolve()
      .then(() => getMyLoanApplications())
      .then((body) => setData({ items: Array.isArray(body?.applications) ? body.applications : [], lasUnavailable: Boolean(body?.lasUnavailable) }))
      .catch((err) => setError(err?.message || 'Your Loan Applications Can’t Be Loaded Right Now. Please Try Again in a Little While.'))
      .finally(() => setLoading(false))
  }, [])
  useEffect(() => { load() }, [load])
  const closeForm = useCallback(() => setFormOpen(false), [])

  const facilities = finance.data?.onboarded ? finance.data.facilities || [] : []
  const drawdowns = finance.data?.drawdowns || []
  const items = (data?.items || []).map((app) => ({ ...app, sanction: sanctionFor(app, sanctions), facility: facilityFor(app, facilities, drawdowns) }))
  const counts = tabCounts(items)
  // The Agreement & Pledging tab appears once an application is in that stage, as in LAS (and stays while it is the open tab).
  const tabs = APPLICATION_TABS.filter(([key]) => key !== 'agreement' || counts.agreement > 0 || tab === 'agreement')
  const inView = items.filter((app) => inTab(app, tab))
  // A new application is allowed while another is Pending or being corrected (human, 2026-11-26). Off only while LAS can't be
  // read. If LAS itself still refuses (409), the form says so and the list is read again (onRefused below).
  const canApply = Boolean(data) && !data.lasUnavailable && !demat.blocked
  useEffect(() => {
    if (applyPending && canApply) { setFormOpen(true); setApplyPending(false) }
  }, [applyPending, canApply])

  // The corrected application is with LAS again: say so and read the list back (its status is now "Resubmitted to LAS").
  const afterResubmit = () => {
    toast('Resubmitted to LAS. Your corrected application is with the LAS maker and checker again.')
    load()
  }

  const submitted = (application) => {
    setFormOpen(false)
    toast(application?.id
      ? `Sent to LAS. Application ${application.id} is Pending with the LAS maker.`
      : 'Sent to LAS. Your Application Is Pending With the LAS Maker.')
    load()
  }

  return (
    <section className={`${card} min-w-0 px-5 py-4`} aria-labelledby="loan-applications-title">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div className="min-w-0">
          <h2 id="loan-applications-title" className="flex items-center gap-2 text-[15px] font-extrabold text-[#243e58]">
            <ClipboardList size={18} className="text-brand-600" aria-hidden="true" /> My Loan Applications
            {items.length > 0 && <span className="rounded-full bg-[#e8f1fc] px-2 py-0.5 text-[11px] font-bold text-brand-700">{items.length}</span>}
            <InfoTip>Apply for a sanction here. Your application goes to our team for review, and you can follow its status on this page.</InfoTip>
          </h2>
        </div>
        <div className="flex items-center gap-2">
          {data && <button type="button" onClick={load} disabled={loading} aria-label="Refresh Loan Applications" title="Refresh" className="interactive-icon min-h-8! min-w-8!">{loading ? <Loader /> : <RefreshCw size={15} />}</button>}
        </div>
      </div>

      <DetailsNotice kind="demat" gate={demat} onSent={readiness.refresh} className="mt-3" />
      {data?.lasUnavailable && (
        <p role="status" className="mt-2 rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-xs text-amber-900">LAS can’t be reached right now, so your applications can’t be shown. Please try again in a little while.</p>
      )}
      {error && data && <p role="alert" className="mt-2 text-xs font-semibold text-red-700">{error}</p>}

      <div className={`mt-3 flex flex-wrap items-end justify-between gap-x-4 gap-y-2 ${items.length > 0 ? 'border-b border-[#dce5ef]' : ''}`}>
          {items.length > 0 ? <div role="tablist" aria-label="Applications by status" className="-mb-px flex max-w-full gap-x-5 overflow-x-auto">
            {tabs.map(([key, label]) => (
              <button key={key} type="button" role="tab" id={`loan-tab-${key}`} aria-selected={tab === key} aria-controls="loan-tabpanel" tabIndex={tab === key ? 0 : -1} onClick={() => setTab(key)}
                className={`inline-flex shrink-0 items-center gap-2 border-b-2 px-1 pb-2.5 pt-2 text-[14px] font-bold transition ${tab === key ? 'border-brand-600 text-brand-700' : 'border-transparent text-slate-600 hover:text-navy-950'}`}>
                {label}
                <span className={`rounded-full px-2 py-0.5 text-[11px] font-bold tabular-nums ${tab === key ? 'bg-brand-600 text-white' : 'bg-[#eef2f7] text-slate-700'}`}>{counts[key] || 0}</span>
              </button>
            ))}
          </div> : <span />}
          <Button className="mb-2 min-h-10! gap-2! rounded-lg! px-5! py-2! text-[13.5px]! font-bold! shadow-sm!" variant="secondary" onClick={() => setFormOpen(true)} disabled={!canApply} title={demat.blocked ? demat.reason : undefined}
            aria-disabled={!canApply || undefined} aria-describedby={demat.describedBy}>
            <FilePlus2 size={17} /> Apply for a Loan
          </Button>
      </div>

      <div className="mt-3" role={items.length > 0 ? 'tabpanel' : undefined} id={items.length > 0 ? 'loan-tabpanel' : undefined} aria-labelledby={items.length > 0 ? `loan-tab-${tab}` : undefined}>
        {loading && !data ? (
          <SkeletonRegion label="Loading your loan applications…" className="grid gap-2.5 py-1">
            {[0, 1, 2].map((i) => (
              <div key={i} className="grid grid-cols-5 items-center gap-4" aria-hidden="true">
                <Bone className="h-3 w-4/5" /><Bone className="h-3 w-3/5" /><Bone className="h-3 w-2/3" /><Bone className="h-3 w-1/2" /><Bone className="h-5 w-16 rounded-full" />
              </div>
            ))}
          </SkeletonRegion>
        ) : error && !data ? (
          <div className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-red-200 bg-red-50 px-3 py-2">
            <p className="flex items-center gap-1.5 text-xs font-semibold text-red-700"><AlertCircle size={14} aria-hidden="true" /> {error}</p>
            <Button variant="secondary" className="min-h-8! px-3! py-1! text-[12px]!" onClick={load}><RefreshCw size={14} /> Try again</Button>
          </div>
        ) : items.length === 0 ? (
          data?.lasUnavailable ? null : <p className="text-[13px] text-slate-500">No Loan Applications Yet.</p>
        ) : inView.length === 0 ? (
          <p className="rounded-lg border border-[#dce5ef] bg-white px-3 py-6 text-center text-[13px] text-slate-500">No {tabs.find(([key]) => key === tab)?.[1] || ''} Applications.</p>
        ) : (
          <ApplicationsTable key={tab} items={inView} onOpen={(app, tab = 'details') => setDetailsOf({ id: app.id, tab })} onViewDocument={onViewDocument} />
        )}
      </div>

      {detailsOf && <SanctionDetailsDialog applicationId={detailsOf.id} initialTab={detailsOf.tab} onClose={() => setDetailsOf(null)} onResubmitted={afterResubmit} />}

      {/* LAS's own New loan application (src/las), with the signed-in customer fixed. */}
      {/* A 409 means LAS refused a second open application: reload, so the list is current. */}
      {formOpen && <LasForm kind="sanction" onClose={closeForm} onSaved={submitted} onRefused={() => { load(); readiness.refresh() }} />}
    </section>
  )
}
