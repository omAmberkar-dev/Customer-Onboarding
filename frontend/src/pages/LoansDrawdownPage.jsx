import { Fragment, useCallback, useEffect, useMemo, useState } from 'react'
import { AlertCircle, MessageSquareWarning, PencilLine, RefreshCw, Search, XCircle } from 'lucide-react'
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
import { dmy, fig } from '../utils/facilities'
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
import { drawdownProductLabel } from '../utils/productType'
import SanctionDetailsDialog from '../components/loans/SanctionDetailsDialog'
import DrawdownDetailsDialog from '../components/loans/DrawdownDetailsDialog'
import DrawdownWorkbench from '../components/loans/DrawdownWorkbench'
import { MobileField, MobileFields, NUM, PHONE_BTN, PIN_TH, SMALL_BTN, Section, TD, TH } from '../components/loans/gridParts'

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

const TABS = [['workbench', 'Drawdown Workbench'], ['list', 'List Of Drawdowns']]

// Loans & Drawdown, as LAS's own screen has it in two tabs. Drawdown Workbench: the customer's facilities (approved
// sanctions) with their totals, and Draw to request a drawdown on one (to LAS's maker, then checker). List Of Drawdowns:
// every drawdown with its LAS status. A request LAS's maker returns is corrected and resubmitted as the same request.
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
  // The notification's drawdown is in the List tab: open it there.
  const [tab, setTab] = useState(focusId ? 'list' : 'workbench')
  useEffect(() => { if (focusId) { setTab('list'); setFilter(''); setQuery('') } }, [focusId])
  useFocusTarget(focusId && `dd-row-${focusId}`, Boolean(list) && !filter && !query && tab === 'list')

  const saved = (drawdown, resubmitted) => {
    setForm(null)
    setTab('list') // the request just sent (or resubmitted) is in the List Of Drawdowns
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
        <div role="tablist" aria-label="Loans & Drawdown" className="flex gap-1 border-b border-[#dce5ef]">
          {TABS.map(([key, label]) => (
            <button key={key} type="button" role="tab" id={`dd-tab-${key}`} aria-selected={tab === key} aria-controls="dd-tabpanel" tabIndex={tab === key ? 0 : -1} onClick={() => setTab(key)}
              onKeyDown={(e) => { if (e.key === 'ArrowRight' || e.key === 'ArrowLeft') { e.preventDefault(); setTab(tab === 'workbench' ? 'list' : 'workbench') } }}
              className={`-mb-px border-b-2 px-4 py-2.5 text-[14px] font-bold transition ${tab === key ? 'border-brand-600 text-brand-700' : 'border-transparent text-slate-600 hover:text-navy-950'}`}>
              {label}
            </button>
          ))}
        </div>
        {tab === 'list' && journey?.onboarded && <LifecycleTrack label="Drawdown Lifecycle" stages={DRAWDOWN_STAGES} racers={drawdownRacers(journey)} empty="No drawdown yet." />}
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
          <div role="tabpanel" id="dd-tabpanel" aria-labelledby={`dd-tab-${tab}`} className="grid gap-3">
            {error && <p role="alert" className="text-xs font-semibold text-red-700">{error}</p>}
            {tab === 'workbench' ? (
              <DrawdownWorkbench sanctions={sanctions} onRequest={request} onOpen={openSanction} disabled={!options?.fields?.length} gate={bank} lasUnavailable={lasDown} />
            ) : (
              <Section title="Drawdown Requests" id="dd-requests" subtitle="Every drawdown on your sanctions, whether you requested it or LAS raised it." toolbar={toolbar}>
                {shown.length ? (
                  <DrawdownsTable drawdowns={shown} onCorrect={correct} onView={setViewing} onOpen={openDrawdown} gate={bank} />
                ) : list?.lasUnavailable ? null : (
                  <EmptyState compact art={items.length ? 'search' : 'drawdown'} detail={items.length ? 'No Drawdowns Match This Filter.' : 'No Drawdown Requests Yet. Choose Draw on a Facility in the Drawdown Workbench to Raise One.'} />
                )}
              </Section>
            )}
          </div>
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
