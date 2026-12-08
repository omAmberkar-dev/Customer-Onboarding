import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import { AlertCircle, CheckCircle2, FileX2, Hourglass, Info, RefreshCw } from 'lucide-react'
import AppShell from '../components/layout/AppShell'
import PageContainer from '../components/layout/PageContainer'
import Button from '../components/common/Button'
import Loader from '../components/common/Loader'
import StatusBadge from '../components/common/StatusBadge'
import DocumentButtons from '../components/loans/DocumentButtons'
import LoanDocumentDialog from '../components/loans/LoanDocumentDialog'
import { EmptyState } from '../components/common/Illustration'
import { SkeletonKpis, SkeletonRegion, SkeletonTable } from '../components/common/Skeleton'
import { DataTable, Drawer, Facts, KPI_GRID, KpiCard, Panel, RefreshButton, SubHeading, Unavailable, card } from '../components/finance/FinanceUi'
import useLiveRefresh from '../hooks/useLiveRefresh'
import { downloadNotificationFile, fetchNotificationFileUrl, getClosureOptions, getClosureRequests, resubmitClosureRequest, submitClosureRequest } from '../api/vendorApi'
import { formatDate, formatMoney } from '../utils/finance'
import { PushbackNotice } from '../components/loans/PushbackCorrection'
import { isReturnedRow, returnedByText } from '../utils/pushback'

const MAX_NOTE = 200
const POLL_MS = 30000

// LAS's four statuses as the customer reads them: the badge tone and where the request stands.
const STATUS = {
  'Pending with Maker': { tone: 'submitted', icon: Hourglass },
  'Pending with Checker': { tone: 'review', icon: Hourglass },
  Approved: { tone: 'success', icon: CheckCircle2 },
  Rejected: { tone: 'failed', icon: AlertCircle },
  'Returned for correction': { tone: 'returned', icon: AlertCircle },
}
const toneOf = (status) => STATUS[status]?.tone || 'neutral'

// The Loan Closure Letter / No Dues Certificate for the viewer and the download button: the very PDFs LAS emailed, kept in the Notification Center.
const documentOf = (request, d) => ({
  key: `closure/${request.id}/${d.notificationId}/${d.index}`,
  eyebrow: 'Loan Closure',
  title: d.fileName,
  subtitle: `Facility ${request.sanctionNo}`,
  fileName: d.fileName,
  load: () => fetchNotificationFileUrl(d.notificationId, d.index),
  download: () => downloadNotificationFile(d.notificationId, d.index, d.fileName),
})

// { data, error, loading, reload, quiet }: loaded on open, quietly when LAS pushes something for this customer, and every 30 seconds while
// the tab is visible, so a maker's or checker's decision shows without reloading.
function useLoaded(load, failure) {
  const [state, setState] = useState({ data: null, error: '', loading: true })
  const run = useCallback((quiet) => {
    if (!quiet) setState((s) => ({ ...s, loading: true, error: '' }))
    load()
      .then((data) => setState({ data, error: '', loading: false }))
      // A failed quiet refresh leaves what is on screen as it is.
      .catch((err) => setState((s) => (quiet && s.data ? s : { data: null, error: err?.message || failure, loading: false })))
  }, [load, failure])
  useEffect(() => { run(false) }, [run])
  useLiveRefresh(() => run(true))
  return { ...state, reload: () => run(false), quiet: () => run(true) }
}

// The Request Loan Closure dialog: the loan, what LAS checks, an optional note, and the one button that sends it.
function RequestDialog({ facility, onClose, onSent }) {
  const [note, setNote] = useState('')
  const [busy, setBusy] = useState(false)
  const [refusal, setRefusal] = useState('')
  const send = async () => {
    setRefusal('')
    setBusy(true)
    try {
      const result = await submitClosureRequest({ facilityId: facility.facilityId, note: note.trim() })
      onSent(result?.request)
    } catch (err) {
      setRefusal(err?.message || 'Your loan closure request could not be sent right now. Please try again in a little while.')
      setBusy(false)
    }
  }
  return (
    <Drawer title="Request Loan Closure" titleId="loan-closure-request-title" onClose={() => { if (!busy) onClose() }}>
      <Facts rows={[
        ['Sanction No.', facility.sanctionNo], ['Sanctioned Amount', formatMoney(facility.amount, facility.currency)],
        ['Start Date', formatDate(facility.startDate)], ['End Date', formatDate(facility.endDate)],
      ]} />
      <p className="mt-3 flex items-start gap-2 rounded-lg border border-[#dce5ef] bg-white px-3 py-2 text-xs text-slate-600">
        <Info size={14} className="mt-0.5 shrink-0 text-brand-600" aria-hidden="true" />
        <span>A loan can be closed once nothing is owed on it. Your request goes to your Relationship Manager, then to an approver. When it is approved, the securities pledged against the loan are released and you are sent your Loan Closure Letter and No Dues Certificate.</span>
      </p>
      <label className="mt-3 block text-[12px] font-semibold text-navy-900">Remarks (Optional)
        <textarea className="app-field mt-1 min-h-16 w-full resize-y font-normal" maxLength={MAX_NOTE} value={note} disabled={busy} onChange={(e) => setNote(e.target.value)} />
        <span className="mt-0.5 block text-right text-[11px] font-normal text-slate-500">{note.length}/{MAX_NOTE}</span>
      </label>
      <div className="mt-3 flex justify-end gap-2 border-t border-[#edf0f4] pt-3">
        <Button variant="secondary" onClick={onClose} disabled={busy}>Cancel</Button>
        <Button onClick={send} disabled={busy} aria-busy={busy}>{busy ? <><Loader /> Sending…</> : 'Request Loan Closure'}</Button>
      </div>
      {refusal && <p role="alert" className="mt-2 flex items-start gap-1.5 rounded-lg border border-red-200 bg-red-50 px-3 py-2 text-xs font-semibold text-red-700"><AlertCircle size={14} className="mt-px shrink-0" aria-hidden="true" /> {refusal}</p>}
    </Drawer>
  )
}

// A returned request (Pushback to Customer, Stage 1): the whole request can be corrected, and only its note can change. It is sent back as the same request.
function ResubmitPanel({ request, onResubmitted }) {
  const [open, setOpen] = useState(false)
  const [note, setNote] = useState(request.note || '')
  const [busy, setBusy] = useState(false)
  const [refusal, setRefusal] = useState('')
  const send = async () => {
    setRefusal('')
    setBusy(true)
    try {
      await resubmitClosureRequest(request.id, { note: note.trim() })
      onResubmitted()
    } catch (err) {
      setRefusal(err?.message || 'Your corrected loan closure request could not be sent right now. Please try again in a little while.')
      setBusy(false)
    }
  }
  if (!open) return <Button className="mt-2" onClick={() => setOpen(true)}>Correct and Resubmit</Button>
  return (
    <form aria-label={`Correct closure request ${request.id}`} onSubmit={(event) => { event.preventDefault(); send() }} className="mt-2 rounded-lg border border-[#dce5ef] bg-white p-3">
      <label className="block text-[12px] font-semibold text-navy-900">Remarks (Optional)
        <textarea className="app-field mt-1 min-h-16 w-full resize-y font-normal" maxLength={MAX_NOTE} value={note} disabled={busy} onChange={(e) => setNote(e.target.value)} />
        <span className="mt-0.5 block text-right text-[11px] font-normal text-slate-500">{note.length}/{MAX_NOTE}</span>
      </label>
      <div className="mt-2 flex justify-end gap-2">
        <Button type="button" variant="secondary" onClick={() => setOpen(false)} disabled={busy}>Cancel</Button>
        <Button type="submit" disabled={busy} aria-busy={busy}>{busy ? <><Loader /> Sending…</> : 'Resubmit to LAS'}</Button>
      </div>
      {refusal && <p role="alert" className="mt-2 flex items-start gap-1.5 rounded-lg border border-red-200 bg-red-50 px-3 py-2 text-xs font-semibold text-red-700"><AlertCircle size={14} className="mt-px shrink-0" aria-hidden="true" /> {refusal}</p>}
    </form>
  )
}

function Documents({ request, onView }) {
  if (request.status !== 'Approved') return null
  const docs = request.documents || []
  if (!docs.length) {
    return <p role="status" className="rounded-lg border border-[#dce5ef] bg-[#f6f8fb] px-3 py-2 text-xs text-slate-600">Your Loan Closure Letter and No Dues Certificate will appear here, and in your Notification Center, once the closure is complete.</p>
  }
  return (
    <ul className="divide-y divide-[#edf0f4] rounded-lg border border-[#edf2f7] text-[12.5px]" aria-label="Closure documents">
      {docs.map((d) => (
        <li key={`${d.notificationId}-${d.index}`} className="flex items-center justify-between gap-3 px-2.5 py-1.5">
          <b className="min-w-0 truncate text-navy-900">{d.fileName}</b>
          <DocumentButtons doc={documentOf(request, d)} onView={onView} />
        </li>
      ))}
    </ul>
  )
}

// One request: where it stands, why if it was not accepted, its steps and, once done, the closure documents.
function RequestDetail({ request: r, onClose, onView, onResubmitted }) {
  return (
    <Drawer title={`Closure Request ${r.id}`} titleId="loan-closure-title" wide onClose={onClose} status={<StatusBadge tone={toneOf(r.status)}>{r.status}</StatusBadge>}>
      <Facts rows={[
        ['Request ID', r.id], ['Sanction No.', r.sanctionNo], ['Sanctioned Amount', r.amount == null ? '—' : formatMoney(r.amount, r.currency)],
        ['Requested On', formatDate(r.requestedAt)], ['Where It Stands', r.stage || '—'], ['Approved On', r.approvedOn ? formatDate(r.approvedOn) : '—'],
        ['Closed On', r.closedOn ? formatDate(r.closedOn) : '—'], ['Your Remarks', r.note || '—'],
      ]} />
      {/* Returned by LAS's maker or checker (Pushback to Customer): the remark and who sent it back. Only its note can change; it is sent back as the same request. */}
      <PushbackNotice row={r} noun="request" />
      {isReturnedRow(r) && <ResubmitPanel request={r} onResubmitted={onResubmitted} />}
      {r.status === 'Rejected' && (
        <p role="status" className="mt-3 rounded-md border border-red-200 bg-red-50 px-2.5 py-1.5 text-xs text-red-800"><b>Not approved.</b> Reason: {r.remark || 'No reason was given.'}</p>
      )}
      <SubHeading>Progress</SubHeading>
      {r.history?.length ? (
        <ol className="grid gap-1.5 text-[12.5px]" aria-label="Progress">
          {r.history.map((h, i) => (
            <li key={`${h.at}-${i}`} className="flex items-baseline justify-between gap-3 rounded-lg border border-[#edf2f7] px-2.5 py-1.5">
              <b className="text-navy-900">{h.action}</b><span className="shrink-0 text-[11.5px] text-slate-500">{formatDate(h.at)}</span>
            </li>
          ))}
        </ol>
      ) : <p className="text-xs text-slate-500">Nothing has happened on this request yet.</p>}
      {r.status === 'Approved' && <><SubHeading>Closure Documents</SubHeading><Documents request={r} onView={onView} /></>}
    </Drawer>
  )
}

// Your loans: the active ones, with LAS's own answer to "can this be closed now?" and the button to ask.
function LoansPanel({ facilities, onRequest }) {
  const columns = [
    { key: 'sanctionNo', label: 'Sanction No.', sort: (f) => Number(f.sanctionNo) || 0, render: (f) => <b className="text-navy-900">{f.sanctionNo}</b> },
    { key: 'amount', label: 'Sanctioned Amount', align: 'right', sort: (f) => Number(f.amount), render: (f) => formatMoney(f.amount, f.currency) },
    { key: 'endDate', label: 'End Date', render: (f) => formatDate(f.endDate) },
    {
      key: 'eligible',
      label: 'Can Be Closed',
      sort: (f) => (f.eligible ? 1 : 0),
      render: (f) => (f.eligible ? <StatusBadge tone="success">Yes</StatusBadge> : <span className="text-[11.5px] text-slate-600">{f.reason || 'Not right now'}</span>),
    },
    {
      key: 'action',
      label: 'Action',
      render: (f) => (
        <span onClick={(e) => e.stopPropagation()}>
          <Button className="min-h-8! px-3! py-1! text-[12.5px]!" onClick={() => onRequest(f)} disabled={!f.eligible} title={f.eligible ? undefined : f.reason}>Request Loan Closure</Button>
        </span>
      ),
    },
  ]
  return (
    <Panel title="Your Loans" subtitle="A loan can be closed when nothing is owed on it: no dues, no principal outstanding, no repayments ahead and no excess balance to refund.">
      <DataTable columns={columns} rows={facilities} rowKey={(f) => f.facilityId} minWidth={820} caption="Your active loans" initialSort={{ key: 'sanctionNo', dir: 'asc' }} empty="You have no active loans that can be closed." />
    </Panel>
  )
}

function RequestsPanel({ requests, onOpen, onView }) {
  const columns = [
    { key: 'requestedAt', label: 'Requested On', render: (r) => formatDate(r.requestedAt) },
    { key: 'id', label: 'Request ID', render: (r) => <b className="text-navy-900">{r.id}</b> },
    { key: 'sanctionNo', label: 'Sanction No.', render: (r) => r.sanctionNo },
    { key: 'status', label: 'Status', render: (r) => <StatusBadge tone={toneOf(r.status)}>{r.status}</StatusBadge> },
    { key: 'stage', label: 'Where It Stands', render: (r) => <span className="text-[12px] text-slate-600">{r.status === 'Rejected' && r.remark ? `Reason: ${r.remark}` : isReturnedRow(r) ? `Returned by ${returnedByText(r.pushback)}: ${r.pushback.remarks || r.remark || 'please see the details'}` : r.stage}</span> },
    // The row opens the details; the PDF buttons must not.
    {
      key: 'documents',
      label: 'Documents',
      sort: (r) => (r.documents || []).length,
      render: (r) => <span className="inline-flex flex-wrap gap-1" onClick={(e) => e.stopPropagation()}>{(r.documents || []).length ? r.documents.map((d) => <DocumentButtons key={`${d.notificationId}-${d.index}`} doc={documentOf(r, d)} onView={onView} />) : <span className="text-[11.5px] text-slate-500">—</span>}</span>,
    },
  ]
  return (
    <Panel title="My Loan Closure Requests" subtitle="Open a request to follow it from your Relationship Manager to the approver, and to see your closure documents once it is approved.">
      <DataTable columns={columns} rows={requests} rowKey={(r) => r.id} onRowClick={onOpen} minWidth={900} caption="Loan closure requests" initialSort={{ key: 'requestedAt', dir: 'desc' }} empty="No Closure Requests Yet. Choose Request Loan Closure on a loan to raise one." />
    </Panel>
  )
}

// Loan Closure: the customer asks for a repaid loan to be closed; LAS's maker and checker process it as they do any closure, and the status
// here is read from SAP's closure row. Nothing on this page can change a request once sent.
export default function LoanClosurePage() {
  const options = useLoaded(getClosureOptions, 'Your loans can’t be loaded right now. Please try again.')
  const requests = useLoaded(getClosureRequests, 'Your loan closure requests can’t be loaded right now. Please try again.')
  // Only the requests are polled: their status is what changes under a maker's or checker's hands, and the loans' dues are read from SAP for each
  // loan (LAS's own closure test), so they are read on opening, on a push from LAS and on Refresh, not every 30 seconds.
  const { quiet: quietRequests } = requests
  const poll = useRef(() => {})
  useEffect(() => { poll.current = () => { quietRequests() } })
  useEffect(() => {
    const id = setInterval(() => { if (document.visibilityState === 'visible') poll.current() }, POLL_MS)
    return () => clearInterval(id)
  }, [])
  const [asking, setAsking] = useState(null)
  const [notice, setNotice] = useState('')
  const [detail, setDetail] = useState(null)
  const [viewing, setViewing] = useState(null)
  // A notification for one request (/loan-closure?request=<id>) opens it once, when the requests are loaded.
  const [params] = useSearchParams()
  const wanted = params.get('request') || ''
  const [opened, setOpened] = useState('')
  const list = useMemo(() => (Array.isArray(requests.data?.requests) ? requests.data.requests : []), [requests.data])
  useEffect(() => {
    if (!wanted || !requests.data || requests.data.unavailable || opened === wanted) return
    const found = list.find((r) => r.id === wanted)
    if (found) { setDetail(found); setOpened(wanted) }
  }, [wanted, requests.data, list, opened])
  // The open request follows a quiet refresh (its status or documents may have arrived).
  const current = detail && list.find((r) => r.id === detail.id)
  const missing = Boolean(wanted && requests.data && !requests.data.unavailable && !list.some((r) => r.id === wanted))

  const facilities = useMemo(() => (Array.isArray(options.data?.facilities) ? options.data.facilities : []), [options.data])
  const count = (status) => list.filter((r) => r.status === status).length
  const waiting = count('Pending with Maker') + count('Pending with Checker')
  const reload = () => { options.reload(); requests.reload() }
  const loading = options.loading || requests.loading

  let content
  if ((options.loading && !options.data) || (requests.loading && !requests.data)) {
    content = (
      <SkeletonRegion label="Loading Your Loan Closure…" className="grid gap-3">
        <SkeletonKpis className={KPI_GRID} count={3} />
        <SkeletonTable rows={3} cols={5} />
      </SkeletonRegion>
    )
  } else if ((options.error && !options.data) || (requests.error && !requests.data)) {
    content = (
      <section className={card}>
        <EmptyState art="error" title="We Couldn’t Load Your Loan Closure">
          <p role="alert" className="text-xs font-semibold text-red-700">{options.error || requests.error}</p>
          <button type="button" onClick={reload} className="mt-1 inline-flex min-h-8 items-center gap-1.5 rounded-lg border border-[#c5d5e5] bg-white px-3 text-xs font-semibold text-navy-900 hover:bg-[#e8f1fc]"><RefreshCw size={14} /> Try again</button>
        </EmptyState>
      </section>
    )
  } else {
    content = (
      <>
        <div className={KPI_GRID}>
          <KpiCard label="Active Loans" value={String(facilities.length)} caption="That can be looked at for closure" icon={FileX2} unavailable={Boolean(options.data?.unavailable)} />
          <KpiCard label="In Progress" value={String(waiting)} caption="With your Relationship Manager or the approver" icon={Hourglass} tone="amber" unavailable={Boolean(requests.data?.unavailable)} />
          <KpiCard label="Approved" value={String(count('Approved'))} caption="Closure approved" icon={CheckCircle2} tone="green" unavailable={Boolean(requests.data?.unavailable)} />
        </div>
        {missing && <p role="status" className="rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-xs text-amber-900">We couldn’t find closure request {wanted} among your requests.</p>}
        {options.data?.unavailable ? <Unavailable what="Your loans" /> : <LoansPanel facilities={facilities} onRequest={(f) => { setNotice(''); setAsking(f) }} />}
        {requests.data?.unavailable ? <Unavailable what="Your loan closure requests" /> : <RequestsPanel requests={list} onOpen={setDetail} onView={setViewing} />}
      </>
    )
  }
  return (
    <AppShell breadcrumb="Loan Closure" actions={<RefreshButton onRefresh={reload} loading={loading} />}>
      <PageContainer className="grid gap-3 pb-4">
        {notice && <p role="status" className="rounded-lg border border-emerald-200 bg-emerald-50 px-3 py-2 text-xs font-semibold text-emerald-800">{notice}</p>}
        {content}
      </PageContainer>
      {asking && <RequestDialog facility={asking} onClose={() => setAsking(null)} onSent={() => { setAsking(null); setNotice('Sent. Your loan closure request is now with your Relationship Manager.'); reload() }} />}
      {current && <RequestDetail request={current} onClose={() => setDetail(null)} onView={setViewing} onResubmitted={() => { setDetail(null); setNotice('Resubmitted. Your loan closure request is back with your Relationship Manager.'); reload() }} />}
      <LoanDocumentDialog document={viewing} onClose={() => setViewing(null)} />
    </AppShell>
  )
}
