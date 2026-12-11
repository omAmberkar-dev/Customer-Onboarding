import { Fragment, useCallback, useEffect, useMemo, useState } from 'react'
import { AlertCircle, MessageSquareWarning, PencilLine, Plus, RefreshCw, Search, XCircle } from 'lucide-react'
import StatusBadge from '../components/common/StatusBadge'
import AppShell from '../components/layout/AppShell'
import PageContainer from '../components/layout/PageContainer'
import Button from '../components/common/Button'
import { EmptyState } from '../components/common/Illustration'
import { LasForm } from '../las/LasForms'
import { RefreshButton, card } from '../components/finance/FinanceUi'
import { getDrawdownOptions, getMyDrawdowns, getMyLoans } from '../api/vendorApi'
import LifecycleTrack from '../components/loans/LifecycleTrack'
import { DRAWDOWN_STAGES, drawdownRacers } from '../utils/loanTrack'
import { DRAWDOWN_STATUS, isReturned, returnedLead, returnedRemark, sourceText, stageHint, statusOf } from '../utils/drawdowns'
import { DOCUMENTS } from '../utils/loans'
import { applicationNo } from '../utils/loanApplications'
import { formatServerDate } from '../utils/serverTime'
import useLiveRefresh from '../hooks/useLiveRefresh'
import useFocusTarget from '../hooks/useFocusTarget'
import usePhoneLayout from '../hooks/usePhoneLayout'
import useReadiness from '../hooks/useReadiness'
import DetailsNotice from '../components/readiness/DetailsReadiness'
import { gateOf } from '../utils/readiness'
import DocumentButtons from '../components/loans/DocumentButtons'
import LoanDocumentDialog from '../components/loans/LoanDocumentDialog'
import { useSearchParams } from 'react-router-dom'
import { SkeletonRegion, SkeletonTable } from '../components/common/Skeleton'
import InfoTip from '../components/common/InfoTip'
import { drawdownProductLabel, sanctionProductLabel } from '../utils/productType'
import SanctionDetailsDialog from '../components/loans/SanctionDetailsDialog'
import DrawdownDetailsDialog from '../components/loans/DrawdownDetailsDialog'


const OPEN_ENDED = '2999-12-31'
const endText = (end) => (end && end < OPEN_ENDED ? dmy(end) : 'Open-ended')
// As the Application & Sanction table reads: dd-mm-yyyy dates, amounts with two decimals and no currency sign, a missing or zero value left blank.
const dmy = (value) => (/^\d{4}-\d{2}-\d{2}/.test(value || '') ? `${value.slice(8, 10)}-${value.slice(5, 7)}-${value.slice(0, 4)}` : '')
const fig = (value) => (value === null || value === undefined || value === '' || !Number(value) ? '' : Number(value).toLocaleString('en-IN', { minimumFractionDigits: 2, maximumFractionDigits: 2 }))
const sanctionedOf = (s) => s.sanctionedAmount ?? s.maxLoanAmount ?? s.limit
const availableOf = (s) => s.availableAmount ?? s.available
const pct = (part, whole) => (Number(whole) > 0 ? Math.min(100, Math.max(0, (Number(part) / Number(whole)) * 100)) : 0)

/* LAS's table (components.css): a pale blue header row of 11px bold captions, 12px rows on a divider, amounts right
   aligned in tabular figures, the table scrolling sideways inside its frame on a narrow screen. */
const TH = 'sticky top-0 z-[1] whitespace-nowrap border-b border-[#dce5ef] bg-[#eaf2fb] px-3 py-2.5 text-left align-bottom text-[12.5px] font-bold text-navy-950 first:pl-3 last:pr-3'
const TD = 'whitespace-nowrap border-b border-[#e6edf5] px-3 py-3 align-middle text-[13px] text-navy-950 tabular-nums'
const NUM = 'text-right'
const SMALL_BTN = 'min-h-7! px-2.5! py-0.5! text-xs!'
// On a phone a card's own buttons are 40px tall.
const PHONE_BTN = 'min-h-10! px-3.5! text-xs!'
// The Action column stays pinned to the table's right edge, so Request drawdown is always in sight however wide the
// table is (it was the last of nine columns and sat off-screen on a laptop).
const PIN_TH = 'right-0 z-[2] shadow-[-6px_0_8px_-6px_rgba(15,23,42,0.18)]'
const PIN_TD = 'sticky right-0 z-[1] bg-white shadow-[-6px_0_8px_-6px_rgba(15,23,42,0.18)] group-hover:bg-[#eef5fc]'

function MobileFields({ children }) {
  return <dl className="mt-3 grid grid-cols-2 gap-x-3 gap-y-2 border-t border-[#edf2f7] pt-2.5 text-xs">{children}</dl>
}
function MobileField({ label, children, wide = false }) {
  return <div className={wide ? 'col-span-2 min-w-0' : 'min-w-0'}><dt className="text-[10px] font-bold uppercase tracking-[0.04em] text-slate-500">{label}</dt><dd className="mt-0.5 break-words font-semibold text-navy-900">{children || ''}</dd></div>
}

function Section({ title, subtitle, id, toolbar, children }) {
  return (
    <section className={`${card} min-w-0 overflow-hidden`} aria-labelledby={id}>
      <header className="flex flex-wrap items-center justify-between gap-2 border-b border-[#dce5ef] px-3 py-2">
        <div className="min-w-0">
          <h2 id={id} className="text-[13px] font-bold text-navy-950">{title}</h2>
          {subtitle && <p className="text-[11px] text-slate-600">{subtitle}</p>}
        </div>
        {toolbar}
      </header>
      {children}
    </section>
  )
}

// The approved sanctions: one row each, with what is drawn and left, and Request drawdown.
function SanctionsTable({ sanctions, onRequest, onOpen, disabled, gate }) {
  const phone = usePhoneLayout()
  return (
    <>
      {phone && <div role="list" className="grid gap-2 p-3">
        {sanctions.map((s, index) => {
          const used = pct(s.drawnAmount, sanctionedOf(s))
          const blocked = s.drawable === false
          return <article role="listitem" key={s.id} style={{ '--card-index': index }} className="mobile-record-card rounded-lg border border-[#dce5ef] bg-white p-3 shadow-[0_1px_2px_rgb(11_55_104/0.05)]">
            <div className="flex items-start justify-between gap-3"><div><p className="text-[10px] font-bold uppercase tracking-[0.04em] text-slate-500">Sanction</p><h3 className="text-sm font-extrabold text-navy-950"><button type="button" onClick={() => onOpen(s, 'details')} aria-label={`Open details of sanction ${s.sanctionNo || s.id}`} className="text-left text-brand-700 hover:underline">{s.sanctionNo || s.id}</button></h3></div><span className="rounded-full bg-emerald-50 px-2 py-0.5 text-[11px] font-bold text-emerald-700">{fig(availableOf(s))} available</span></div>
            <MobileFields><MobileField label="Product type">{sanctionProductLabel(s.productType?.label)}</MobileField><MobileField label="Period">{dmy(s.startDate)} – {endText(s.endDate)}</MobileField><MobileField label="Sanctioned">{fig(sanctionedOf(s))}</MobileField><MobileField label="Drawn">{fig(s.drawnAmount)}</MobileField><MobileField label="Utilised" wide><span className="flex items-center gap-2"><span className="block h-1.5 flex-1 overflow-hidden rounded-full bg-[#e6ecf3]"><span className="block h-full rounded-full bg-brand-600" style={{ width: `${used}%` }} /></span>{Math.round(used)}%</span></MobileField></MobileFields>
            <div className="mt-3">{blocked ? <BlockedNote text={s.blockReason} /> : <Button className="w-full min-h-10!" onClick={() => onRequest(s)} disabled={disabled || gate.blocked} aria-describedby={gate.describedBy} title={gate.blocked ? gate.reason : undefined}><Plus size={14} /> Request drawdown</Button>}</div>
          </article>
        })}
      </div>}
    {!phone && <div className="overflow-x-auto">
      <table className="w-full min-w-[920px] border-separate border-spacing-0" aria-label="Your Sanctions">
        <thead>
          <tr>
            <th scope="col" className={TH}>Sanction No.</th>
            <th scope="col" className={TH}>Product Type</th>
            <th scope="col" className={TH}>Start Date</th>
            <th scope="col" className={TH}>End Date</th>
            <th scope="col" className={`${TH} ${NUM}`}>Sanctioned</th>
            <th scope="col" className={`${TH} ${NUM}`}>Drawn</th>
            <th scope="col" className={`${TH} ${NUM}`}>Available</th>
            <th scope="col" className={TH}>Utilised</th>
            <th scope="col" className={`${TH} ${NUM} ${PIN_TH}`}>Action</th>
          </tr>
        </thead>
        <tbody>
          {sanctions.map((s) => {
            const used = pct(s.drawnAmount, sanctionedOf(s))
            const blocked = s.drawable === false
            return (
              <tr key={s.id} className="group hover:bg-[#eef5fc]">
                <td className={TD}>
                  <button type="button" onClick={() => onOpen(s, 'details')} aria-label={`Open details of sanction ${s.sanctionNo || s.id}`} className="font-semibold text-brand-700 hover:underline">{s.sanctionNo || s.id}</button>
                </td>
                <td className={TD}>{sanctionProductLabel(s.productType?.label)}</td>
                <td className={`${TD} min-w-[7rem]`} style={{ whiteSpace: 'nowrap' }}>{dmy(s.startDate)}</td>
                <td className={`${TD} min-w-[7rem]`} style={{ whiteSpace: 'nowrap' }}>{endText(s.endDate)}</td>
                <td className={`${TD} ${NUM}`}>{fig(sanctionedOf(s))}</td>
                <td className={`${TD} ${NUM}`}>{fig(s.drawnAmount)}</td>
                <td className={`${TD} ${NUM} font-semibold text-emerald-700`}>{fig(availableOf(s))}</td>
                <td className={TD}>
                  <span className="flex items-center gap-2">
                    <span className="block h-1.5 w-20 overflow-hidden rounded-full bg-[#e6ecf3]" role="progressbar" aria-label={`Sanction ${s.sanctionNo || s.id} drawn`} aria-valuemin={0} aria-valuemax={100} aria-valuenow={Math.round(used)}>
                      <span className="block h-full rounded-full bg-brand-600" style={{ width: `${used}%` }} />
                    </span>
                    <span className="text-[11px] text-slate-600">{Math.round(used)}%</span>
                  </span>
                </td>
                <td className={`${TD} ${NUM} ${PIN_TD}`}>
                  {blocked ? (
                    <BlockedNote text={s.blockReason} />
                  ) : (
                    <Button className={SMALL_BTN} onClick={() => onRequest(s)} disabled={disabled || gate.blocked} aria-disabled={disabled || gate.blocked || undefined} aria-describedby={gate.describedBy}
                      title={gate.blocked ? gate.reason : disabled ? 'Drawdown requests are unavailable right now: LAS has not sent the drawdown form. Please refresh in a little while.' : undefined} aria-label={`Request drawdown on sanction ${s.sanctionNo || s.id}`}>
                      <Plus size={13} /> Request drawdown
                    </Button>
                  )}
                </td>
              </tr>
            )
          })}
        </tbody>
      </table>
    </div>}
    </>
  )
}

const DD_COLUMNS = ['Request No.', 'Sanction No.', 'Product Type', 'Amount', 'Start date', 'End date', 'Submitted', 'Status', 'Source', 'Transaction No.', 'Memo', 'Action']

// Every drawdown on the customer's sanctions: one row each; a remark from LAS goes on a line under its row.
function DrawdownsTable({ drawdowns, onCorrect, onView, onOpen, gate }) {
  const phone = usePhoneLayout()
  return (
    <>
      {phone && <div role="list" className="grid gap-2 p-3">
        {drawdowns.map((d, index) => {
          const status = statusOf(d)
          const hint = stageHint(d)
          const returned = isReturned(d)
          const remark = returned
            ? { tone: 'border-orange-200 bg-orange-50 text-orange-900', lead: returnedLead(d), text: returnedRemark(d) }
            : status.code === '03' && d.decisionRemark ? { tone: 'border-red-200 bg-red-50 text-red-800', lead: 'Rejected.', text: `Reason: ${d.decisionRemark}` } : null
          return <article role="listitem" key={d.id} id={`dd-row-${d.id}`} style={{ '--card-index': index }} className="mobile-record-card rounded-lg border border-[#dce5ef] bg-white p-3 shadow-[0_1px_2px_rgb(11_55_104/0.05)]">
            <div className="flex items-start justify-between gap-3"><div><p className="text-[10px] font-bold uppercase tracking-[0.04em] text-slate-500">Drawdown request</p><h3 className="text-sm font-extrabold text-navy-950"><button type="button" onClick={() => onOpen(d, 'details')} aria-label={`Open details of drawdown request ${applicationNo(d.id)}`} className="text-left text-brand-700 hover:underline">{applicationNo(d.id)}</button></h3></div><StatusBadge size="xs" data-status={status.code} tone={status.tone}>{status.text}</StatusBadge></div>
            {hint && <p className="mt-1 text-[11px] text-slate-600">{hint}</p>}
            <MobileFields><MobileField label="Amount">{fig(d.amount)}</MobileField><MobileField label="Sanction">{d.sanctionNo || d.sanctionId}</MobileField><MobileField label="Product type">{drawdownProductLabel(d) || ''}</MobileField><MobileField label="Period">{dmy(d.startDate)} – {dmy(d.endDate)}</MobileField><MobileField label="Submitted">{d.submittedAt ? formatServerDate(d.submittedAt) : ''}</MobileField><MobileField label="Source">{sourceText(d)}</MobileField><MobileField label="Transaction">{d.transactionNo}</MobileField></MobileFields>
            {remark && <p className={`mt-3 rounded-md border px-2.5 py-2 text-xs ${remark.tone}`}><b>{remark.lead}</b> {remark.text}</p>}
            <div className="mt-3 flex flex-wrap gap-2">{status.code === '02' && <DocumentButtons doc={DOCUMENTS.drawdown({ id: d.id, drawdownNo: d.transactionNo, requestNo: d.id })} onView={onView} />}{returned && <Button className={PHONE_BTN} onClick={() => onCorrect(d)} disabled={gate.blocked} aria-describedby={gate.describedBy} title={gate.blocked ? gate.reason : undefined}><PencilLine size={13} /> Correct & resubmit</Button>}</div>
          </article>
        })}
      </div>}
    {!phone && <div className="overflow-x-auto">
      <table className="w-full min-w-[1160px] border-separate border-spacing-0" aria-label="Drawdown Requests">
        <thead>
          <tr>
            {DD_COLUMNS.map((c) => <th key={c} scope="col" className={`${TH} ${c === 'Amount' || c === 'Action' ? NUM : ''} ${c === 'Action' ? PIN_TH : ''}`}>{c}</th>)}
          </tr>
        </thead>
        <tbody>
          {drawdowns.map((d) => {
            const status = statusOf(d)
            const hint = stageHint(d)
            const returned = isReturned(d)
            const remark = returned
              ? { tone: 'border-orange-200 bg-orange-50 text-orange-900', icon: MessageSquareWarning, lead: returnedLead(d), text: returnedRemark(d) }
              : status.code === '03' && d.decisionRemark
                ? { tone: 'border-red-200 bg-red-50 text-red-800', icon: XCircle, lead: 'Rejected.', text: `Reason: ${d.decisionRemark}` }
                : null
            return (
              <Fragment key={d.id}>
                <tr id={`dd-row-${d.id}`} className="hover:bg-[#eef5fc]">
                  <td className={TD} style={{ whiteSpace: 'nowrap' }}>
                    <button type="button" onClick={() => onOpen(d, 'details')} aria-label={`Open details of drawdown request ${applicationNo(d.id)}`} className="font-semibold text-brand-700 hover:underline">{applicationNo(d.id)}</button>
                  </td>
                  <td className={TD}>{d.sanctionNo || d.sanctionId || ''}</td>
                  <td className={TD}>{drawdownProductLabel(d) || ''}</td>
                  <td className={`${TD} ${NUM} font-semibold`}>{fig(d.amount)}</td>
                  <td className={`${TD} min-w-[7rem]`} style={{ whiteSpace: 'nowrap' }}>{dmy(d.startDate)}</td>
                  <td className={`${TD} min-w-[7rem]`} style={{ whiteSpace: 'nowrap' }}>{dmy(d.endDate)}</td>
                  <td className={TD}>{d.submittedAt ? formatServerDate(d.submittedAt) : ''}</td>
                  <td className={TD}>
                    <span className="flex flex-wrap items-center gap-x-1.5 gap-y-0.5">
                      <StatusBadge size="xs" data-status={status.code} tone={status.tone}>{status.text}</StatusBadge>
                      {hint && <small className="text-[11px] text-slate-600">{hint}</small>}
                      {Number(d.round) > 1 && <small className="text-[11px] text-slate-500">Round {d.round}</small>}
                    </span>
                  </td>
                  <td className={TD}>
                    <span className={`inline-flex whitespace-nowrap rounded px-1.5 py-px text-[10.5px] font-bold ${d.source === 'las' ? 'bg-slate-100 text-slate-600' : 'bg-[#e8f1fc] text-brand-700'}`}>{sourceText(d)}</span>
                  </td>
                  <td className={TD}>{d.transactionNo || ''}</td>
                  <td className={TD}>
                    {/* The Drawdown Memo exists once the drawdown is approved (LAS's journey id for it is this request's id). */}
                    {status.code === '02' ? <DocumentButtons doc={DOCUMENTS.drawdown({ id: d.id, drawdownNo: d.transactionNo, requestNo: d.id })} onView={onView} /> : null}
                  </td>
                  <td className={`${TD} ${NUM}`}>
                    {returned ? (
                      <Button className={SMALL_BTN} onClick={() => onCorrect(d)} disabled={gate.blocked} aria-disabled={gate.blocked || undefined} aria-describedby={gate.describedBy} title={gate.blocked ? gate.reason : undefined} aria-label={`Correct and resubmit drawdown request ${applicationNo(d.id)}`}><PencilLine size={13} /> Correct & resubmit</Button>
                    ) : null}
                  </td>
                </tr>
                {remark && (
                  <tr>
                    <td colSpan={DD_COLUMNS.length} className="border-b border-[#edf2f7] px-3 pb-2 pt-0">
                      <p className={`flex items-start gap-1.5 rounded-md border px-2.5 py-1 text-xs ${remark.tone}`}>
                        <remark.icon size={13} className="mt-px shrink-0" aria-hidden="true" /> <span><b>{remark.lead}</b> {remark.text}</span>
                      </p>
                    </td>
                  </tr>
                )}
              </Fragment>
            )
          })}
        </tbody>
      </table>
    </div>}
    </>
  )
}

const FILTERS = [['', 'All'], ...Object.entries(DRAWDOWN_STATUS).map(([code, s]) => [code, s.text])]

// Loans & Drawdown: the customer's approved sanctions, drawdown requests against them (to LAS's maker, then checker), and
// every drawdown with its LAS status, as LAS's own tables. A request LAS's maker returns is corrected and resubmitted as
// the same request.
// A sanction that cannot be drawn: a short label, with the full reason on hover or focus (the info tip).
function BlockedNote({ text }) {
  return (
    <span className="inline-flex items-center gap-1 text-[11px] font-semibold text-slate-600">
      Not available <InfoTip label="Why this sanction cannot be drawn" align="end">{text || 'This Sanction Cannot Be Drawn Right Now.'}</InfoTip>
    </span>
  )
}

export default function LoansDrawdownPage() {
  const [options, setOptions] = useState(null)
  const [list, setList] = useState(null)
  const [error, setError] = useState('')
  const [loading, setLoading] = useState(true)
  const [filter, setFilter] = useState('')
  const [query, setQuery] = useState('')
  const [form, setForm] = useState(null) // { sanction, drawdown }
  const [notice, setNotice] = useState('')
  const [viewing, setViewing] = useState(null) // the Drawdown Memo open in the viewer
  const [opened, setOpened] = useState(null) // { kind: 'sanction' | 'drawdown', item, tab }: a record's Details or History pop-up
  const readiness = useReadiness()
  // LAS must hold the Bank details before a drawdown is requested or resubmitted (the Demat details do not matter here).
  const bank = gateOf(readiness.data, 'bank')

  const apply = useCallback(([opts, dds]) => {
    setOptions({ sanctions: [], choices: {}, defaults: {}, fields: [], ...(opts || {}) })
    setList({ items: Array.isArray(dds?.drawdowns) ? dds.drawdowns : [], lasUnavailable: Boolean(dds?.lasUnavailable) })
  }, [])
  const load = useCallback(() => {
    setLoading(true)
    setError('')
    return Promise.all([getDrawdownOptions(), getMyDrawdowns()])
      .then(apply)
      .catch((err) => setError(err?.message || 'Your Drawdowns Can’t Be Loaded Right Now. Please Try Again in a Little While.'))
      .finally(() => setLoading(false))
  }, [apply])
  useEffect(() => { load() }, [load])
  // The drawdown lifecycle comes from the loan journey (the same record the Application & Sanction page reads).
  const [journey, setJourney] = useState(null)
  useEffect(() => { let ignore = false; getMyLoans().then((j) => { if (!ignore) setJourney(j) }).catch(() => {}); return () => { ignore = true } }, [])
  // LAS's maker or checker acted on a drawdown: show it quietly, without a spinner over a form the customer is filling in.
  useLiveRefresh(() => { Promise.all([getDrawdownOptions(), getMyDrawdowns()]).then(apply).catch(() => {}) })
  const closeForm = useCallback(() => setForm(null), [])

  const sanctions = useMemo(() => (Array.isArray(options?.sanctions) ? options.sanctions : []), [options])
  const items = useMemo(() => [...(list?.items || [])].sort((a, b) => String(b.submittedAt || '').localeCompare(String(a.submittedAt || ''))), [list])
  const needle = query.trim().toLowerCase()
  const shown = items
    .filter((d) => !filter || statusOf(d).code === filter)
    .filter((d) => !needle || [d.id, d.sanctionNo, d.sanctionId, d.transactionNo].some((v) => String(v || '').toLowerCase().includes(needle)))
  const count = (code) => items.filter((d) => statusOf(d).code === code).length
  const lasDown = Boolean(options?.lasUnavailable || list?.lasUnavailable)
  // A notification for one drawdown (/drawdowns?request=<id>): the filters would hide it, so they are cleared, then the row is rung.
  const [params] = useSearchParams()
  const focusId = /^[\w-]{1,60}$/.test(params.get('request') || '') ? params.get('request') : ''
  useEffect(() => { if (focusId) { setFilter(''); setQuery('') } }, [focusId])
  useFocusTarget(focusId && `dd-row-${focusId}`, Boolean(list) && !filter && !query)

  const saved = (drawdown, resubmitted) => {
    setForm(null)
    const id = drawdown?.id ? ` ${drawdown.id}` : ''
    setNotice(resubmitted ? `Resubmitted. Drawdown request${id} is back with the LAS maker.` : `Sent to LAS. Drawdown request${id} is Pending with the LAS maker.`)
    load()
  }
  const correct = (d) => { setNotice(''); setForm({ drawdown: d, sanction: sanctions.find((s) => s.id === d.sanctionId) || null }) }
  const request = (s) => { setNotice(''); setForm({ sanction: s, drawdown: null }) }
  const openSanction = (s, tab) => setOpened({ kind: 'sanction', item: s, tab })
  const openDrawdown = (d, tab) => setOpened({ kind: 'drawdown', item: d, tab })

  const toolbar = items.length > 0 && (
    <div className="flex flex-wrap items-center gap-2">
      <div className="flex flex-wrap gap-1" role="group" aria-label="Filter by Status">
        {FILTERS.map(([code, text]) => (
          <button key={code || 'all'} type="button" onClick={() => setFilter(code)} aria-pressed={filter === code}
            className={`min-h-7 rounded-md border px-2.5 text-[11px] font-semibold transition ${filter === code ? 'border-brand-600 bg-brand-600 text-white' : 'border-[#c5d5e5] bg-white text-navy-900 hover:border-brand-600 hover:bg-[#e8f1fc]'}`}>
            {text} ({code ? count(code) : items.length})
          </button>
        ))}
      </div>
      <label className="relative">
        <span className="sr-only">Search Drawdowns</span>
        <Search size={13} className="pointer-events-none absolute left-2 top-1/2 -translate-y-1/2 text-slate-400" aria-hidden="true" />
        <input value={query} onChange={(e) => setQuery(e.target.value)} placeholder="Request, Sanction or Transaction No." className="h-7 w-56 rounded-md border border-[#c5d5e5] bg-white pl-7! pr-2 text-xs text-navy-950 outline-none focus:border-brand-600 focus:ring-2 focus:ring-brand-600/20" />
      </label>
    </div>
  )

  return (
    <AppShell breadcrumb="Loans & Drawdown" actions={<RefreshButton onRefresh={load} loading={loading} />}>
      <PageContainer className="grid gap-3 pb-4">
        {journey?.onboarded && <LifecycleTrack label="Drawdown Lifecycle" stages={DRAWDOWN_STAGES} racers={drawdownRacers(journey)} empty="No drawdown yet." />}
        <DetailsNotice kind="bank" gate={bank} onSent={readiness.refresh} />
        {notice && <p role="status" className="rounded-lg border border-emerald-200 bg-emerald-50 px-3 py-2 text-xs font-semibold text-emerald-800">{notice}</p>}
        {lasDown && <p role="status" className="rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-xs text-amber-900">LAS can’t be reached right now, so some of your sanctions or drawdowns can’t be shown. Please try again in a little while.</p>}

        {loading && !options ? (
          <SkeletonRegion label="Loading Your Sanctions and Drawdowns…" className="grid gap-3"><SkeletonTable rows={3} cols={6} /><SkeletonTable rows={4} cols={7} /></SkeletonRegion>
        ) : error && !options ? (
          <section className={`${card} flex flex-wrap items-center justify-between gap-2 px-4 py-3`}>
            <p role="alert" className="flex items-center gap-1.5 text-sm font-semibold text-red-700"><AlertCircle size={15} aria-hidden="true" /> {error}</p>
            <Button variant="secondary" className="min-h-8! px-3! py-1! text-[12px]!" onClick={load}><RefreshCw size={14} /> Try again</Button>
          </section>
        ) : (
          <>
            {error && <p role="alert" className="text-xs font-semibold text-red-700">{error}</p>}
            <Section title="Your Sanctions" id="dd-sanctions" subtitle="Draw against an approved sanction up to what it may still draw.">
              {sanctions.length ? (
                <SanctionsTable sanctions={sanctions} onRequest={request} onOpen={openSanction} disabled={!options?.fields?.length} gate={bank} />
              ) : (
                !options?.lasUnavailable && <EmptyState compact art="approval" detail="You have no approved sanctions to draw from yet. They appear here once LAS approves your loan." />
              )}
            </Section>

            <Section title="Drawdown Requests" id="dd-requests" subtitle="Every drawdown on your sanctions, whether you requested it or LAS raised it." toolbar={toolbar}>
              {shown.length ? (
                <DrawdownsTable drawdowns={shown} onCorrect={correct} onView={setViewing} onOpen={openDrawdown} gate={bank} />
              ) : list?.lasUnavailable ? null : (
                <EmptyState compact art={items.length ? 'search' : 'drawdown'} detail={items.length ? 'No Drawdowns Match This Filter.' : 'No Drawdown Requests Yet. Choose Request Drawdown on a Sanction to Raise One.'} />
              )}
            </Section>
          </>
        )}
      </PageContainer>
      {/* LAS's own Request a drawdown form (src/las): on this sanction, or a returned request opened to be corrected. */}
      {form && <LasForm key={form.drawdown?.id || form.sanction?.id} kind="drawdown" sanctionId={form.sanction?.id || ''} drawdown={form.drawdown} onClose={closeForm} onSaved={(d) => saved(d, Boolean(form.drawdown))} onRefused={readiness.refresh} />}
      {opened?.kind === 'sanction' && <SanctionDetailsDialog applicationId={opened.item.id} sanctionNo={opened.item.sanctionNo || ''} initialTab={opened.tab} onClose={() => setOpened(null)} />}
      {opened?.kind === 'drawdown' && <DrawdownDetailsDialog drawdown={opened.item} journeyDrawdown={journey?.drawdowns?.find((j) => j.id === opened.item.id)} initialTab={opened.tab} onClose={() => setOpened(null)} />}
      <LoanDocumentDialog document={viewing} onClose={() => setViewing(null)} />
    </AppShell>
  )
}
