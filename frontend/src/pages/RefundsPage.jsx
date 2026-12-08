import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import { CalendarCheck, Info, RefreshCw, Undo2, Wallet } from 'lucide-react'
import AppShell from '../components/layout/AppShell'
import PageContainer from '../components/layout/PageContainer'
import DocumentButtons from '../components/loans/DocumentButtons'
import LoanDocumentDialog from '../components/loans/LoanDocumentDialog'
import { EmptyState } from '../components/common/Illustration'
import { SkeletonKpis, SkeletonRegion, SkeletonTable } from '../components/common/Skeleton'
import { DataTable, Drawer, Facts, KPI_GRID, KpiCard, Panel, RefreshButton, StatusPill, SubHeading, Unavailable, card } from '../components/finance/FinanceUi'
import useLiveRefresh from '../hooks/useLiveRefresh'
import { MyRefundRequests, RefundRequestsList, RequestRefundButton, RequestRefundDialog } from '../components/refunds/RefundRequests'
import { downloadRefundPdf, fetchRefundPdfUrl, getMyRefunds, getRefundRequests } from '../api/vendorApi'
import { formatDate, formatMoney } from '../utils/finance'

const cents = (v) => Math.round((Number(v) || 0) * 100)
const join = (list) => (list?.length ? list.join(', ') : '—')
const receiptNos = (r) => join((r.receipts || []).map((x) => x.receiptNo).filter(Boolean))

// The refund's Refund Details PDF for the viewer and the download button (LoanDocumentDialog / DocumentButtons take `load` and
// `download`), or null when LAS's copy is not kept: the refund is still shown, with a plain note instead of the buttons.
const pdfOf = (r) => r.pdf && ({
  key: `refund/${r.id}`,
  eyebrow: 'Refunds',
  title: r.pdf.fileName || `Refund Details ${r.refundNo}`,
  subtitle: `Refund ${r.refundNo}`,
  fileName: r.pdf.fileName,
  load: () => fetchRefundPdfUrl(r.id),
  download: () => downloadRefundPdf(r.id, r.pdf.fileName),
})

// { data, error, loading, reload }: refunds are loaded on open and again, quietly, when LAS pushes something for this customer.
function useRefunds() {
  const [state, setState] = useState({ data: null, error: '', loading: true })
  const run = useCallback((quiet) => {
    if (!quiet) setState((s) => ({ ...s, loading: true, error: '' }))
    getMyRefunds()
      .then((data) => setState({ data, error: '', loading: false }))
      // A failed quiet refresh leaves what is on screen as it is.
      .catch((err) => setState((s) => (quiet && s.data ? s : { data: null, error: err.message || 'Your refunds can’t be loaded right now. Please try again.', loading: false })))
  }, [])
  useEffect(() => { run(false) }, [run])
  useLiveRefresh(() => run(true))
  return { ...state, reload: () => run(false), quiet: () => run(true) }
}

const POLL_MS = 30000

// { data, error, loading, reload }: the customer's refund requests (LAS is the record). Loaded on open, quietly when LAS pushes something
// and every 30 seconds while the tab is visible, so a maker's or checker's decision appears without reloading.
function useRefundRequests() {
  const [state, setState] = useState({ data: null, error: '', loading: true })
  const run = useCallback((quiet) => {
    if (!quiet) setState((s) => ({ ...s, loading: true, error: '' }))
    getRefundRequests()
      .then((data) => setState({ data: data || { requests: [], unavailable: false }, error: '', loading: false }))
      .catch((err) => setState((s) => (quiet && s.data ? s : { data: null, error: err.message || 'Your refund requests can’t be loaded right now. Please try again.', loading: false })))
  }, [])
  useEffect(() => { run(false) }, [run])
  useLiveRefresh(() => run(true))
  return { ...state, reload: () => run(false), quiet: () => run(true) }
}

function PdfBlock({ refund, onView }) {
  const doc = pdfOf(refund)
  if (!doc) {
    return <p role="status" className="rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-xs text-amber-900">The Refund Details PDF isn’t available for this refund right now. Please check again later, or contact support.</p>
  }
  return <span className="flex items-center gap-2 text-xs text-slate-600"><DocumentButtons doc={doc} onView={onView} /> {doc.fileName}</span>
}

// One refund: where it stands, what was refunded from which receipts, and its Refund Details PDF.
function RefundDetail({ refund: r, onClose, onView }) {
  return (
    <Drawer title={`Refund ${r.refundNo}`} titleId="refund-title" wide onClose={onClose} status={<StatusPill status="approved" text={r.status} />}>
      <Facts rows={[
        ['Refund ID', r.refundNo], ['Refund Amount', formatMoney(r.amount, r.currency)],
        ['Approved On', formatDate(r.approvedAt)], ['Refund Date', formatDate(r.refundDate)],
        ['Sanction No.', join(r.sanctionNos)], ['Drawdown No.', join(r.drawdownNos)],
        ['Receipts', receiptNos(r)], ['Paid To', 'Your registered bank account'],
      ]} />
      <SubHeading>Receipts Refunded</SubHeading>
      {r.receipts?.length ? (
        <ul className="divide-y divide-[#edf0f4] rounded-lg border border-[#edf2f7] text-[12.5px]" aria-label="Receipts refunded">
          {r.receipts.map((x, i) => (
            <li key={`${x.receiptNo}-${i}`} className="flex items-center justify-between gap-3 px-2.5 py-1.5">
              <span className="min-w-0">
                <b className="block text-navy-900">Receipt {x.receiptNo || '—'}</b>
                <span className="block text-[11px] text-slate-500">{[x.receiptDate && `received ${formatDate(x.receiptDate)}`, x.utrNo && `UTR ${x.utrNo}`, `receipt ${formatMoney(x.receiptAmount, r.currency)}`, `kept for dues ${formatMoney(x.keptForDues, r.currency)}`].filter(Boolean).join(' · ')}</span>
              </span>
              <b className="shrink-0 tabular-nums">{formatMoney(x.refundAmount, r.currency)}</b>
            </li>
          ))}
        </ul>
      ) : <p className="text-xs text-slate-500">The receipts of this refund can’t be shown.</p>}
      <SubHeading>Refund Details PDF</SubHeading>
      <PdfBlock refund={r} onView={onView} />
    </Drawer>
  )
}

function Body({ refunds, onOpen, onView, requests, onRequest, onOpenRefund, onCorrect }) {
  const total = refunds.reduce((a, r) => a + cents(r.amount), 0) / 100
  const latest = refunds[0]
  const columns = [
    { key: 'approvedAt', label: 'Approved On', render: (r) => formatDate(r.approvedAt) },
    { key: 'refundNo', label: 'Refund ID', render: (r) => <b className="text-navy-900">{r.refundNo}</b> },
    { key: 'receipts', label: 'Receipts', sort: receiptNos, render: receiptNos },
    { key: 'sanctionNos', label: 'Sanction No.', sort: (r) => join(r.sanctionNos), render: (r) => join(r.sanctionNos) },
    { key: 'drawdownNos', label: 'Drawdown No.', sort: (r) => join(r.drawdownNos), render: (r) => join(r.drawdownNos) },
    { key: 'amount', label: 'Refund Amount', align: 'right', render: (r) => formatMoney(r.amount, r.currency), sort: (r) => Number(r.amount) },
    { key: 'status', label: 'Status', render: (r) => <StatusPill status="approved" text={r.status} /> },
    // The row opens the details; the PDF buttons must not.
    { key: 'pdf', label: 'Refund PDF', sort: (r) => (r.pdf ? 1 : 0), render: (r) => <span onClick={(e) => e.stopPropagation()}>{r.pdf ? <DocumentButtons doc={pdfOf(r)} onView={onView} /> : <span className="text-[11.5px] text-slate-500">Not available</span>}</span> },
  ]
  return (
    <>
      <div className={KPI_GRID}>
        <KpiCard label="Total Refunded" value={formatMoney(total)} caption="Approved by the bank" icon={Wallet} tone="green" />
        <KpiCard label="Refunds" value={String(refunds.length)} caption="Approved refunds" icon={Undo2} />
        <KpiCard label="Latest Approval" value={latest ? formatDate(latest.approvedAt) : '—'} caption={latest ? `Refund ${latest.refundNo}` : 'No refunds yet'} icon={CalendarCheck} tone="navy" />
      </div>
      <p className="flex items-start gap-2 rounded-lg border border-[#dce5ef] bg-white px-3 py-2 text-xs text-slate-600">
        <Info size={14} className="mt-0.5 shrink-0 text-brand-600" aria-hidden="true" />
        <span>A refund appears here once the bank has approved it. It is the part of your receipts that was more than the dues payable, paid back to your registered bank account; allow up to three working days for it to reflect.</span>
      </p>
      <Panel title="Refunds" subtitle="Your refund requests and refunds. Open a refund to see its receipts, or view and download its Refund Details PDF." action={<RequestRefundButton onRequest={onRequest} />}>
        {requests.data?.unavailable && <Unavailable what="Your refund requests" />}
        {requests.data && !requests.data.unavailable && !requests.data.requests?.length && (
          <EmptyState compact art="drawdown" detail="No Refund Requests Yet. Choose Request a Refund to Raise One." />
        )}
        {requests.data && requests.data.requests?.length > 0 && (
          <div className="mb-3">
            <RefundRequestsList requests={requests.data} loading={requests.loading} error={requests.error} refunds={refunds} onOpenRefund={onOpenRefund} onCorrect={onCorrect} />
          </div>
        )}
        <DataTable columns={columns} rows={refunds} rowKey={(r) => r.id} onRowClick={onOpen} minWidth={940} caption="Refund history" initialSort={{ key: 'approvedAt', dir: 'desc' }} empty="No Refunds Yet. An approved refund will appear here." />
      </Panel>
    </>
  )
}

// Refunds: the refunds the bank approved for the signed-in customer, each with its Refund Details PDF. Nothing here can be changed.
export default function RefundsPage() {
  const { data, error, loading, reload, quiet: quietRefunds } = useRefunds()
  const requests = useRefundRequests()
  const { quiet: quietRequests } = requests
  const [requesting, setRequesting] = useState(false)
  const [correcting, setCorrecting] = useState(null) // a returned request being corrected (Pushback to Customer)
  const [notice, setNotice] = useState('')
  // Every 30 seconds while the tab is visible (LAS's maker / checker may have acted), without a spinner over what is on screen.
  const poll = useRef(() => {})
  useEffect(() => { poll.current = () => { quietRefunds(); quietRequests() } })
  useEffect(() => {
    const id = setInterval(() => { if (document.visibilityState === 'visible') poll.current() }, POLL_MS)
    return () => clearInterval(id)
  }, [])
  const [detail, setDetail] = useState(null)
  const [viewing, setViewing] = useState(null)
  // A notification for one refund (/refunds?refund=<refund id>) opens that refund's details once, when the refunds are loaded.
  const [params] = useSearchParams()
  const wanted = params.get('refund') || ''
  const [opened, setOpened] = useState('')
  const refunds = useMemo(() => (Array.isArray(data?.refunds) ? data.refunds : []), [data])
  useEffect(() => {
    if (!wanted || !data || data.unavailable || opened === wanted) return
    const found = refunds.find((r) => r.id === wanted)
    if (found) { setDetail(found); setOpened(wanted) }
  }, [wanted, data, refunds, opened])
  // The open refund follows a quiet refresh (its PDF may have arrived).
  const current = detail && refunds.find((r) => r.id === detail.id)
  const missing = Boolean(wanted && data && !data.unavailable && !refunds.some((r) => r.id === wanted))

  const requestsPanel = (
    <MyRefundRequests requests={requests.data} loading={requests.loading} error={requests.error} refunds={refunds}
      onRequest={() => { setNotice(''); setRequesting(true) }} onOpenRefund={setDetail} onCorrect={(r) => { setNotice(''); setCorrecting(r) }} />
  )
  let content
  if (loading && !data) {
    content = (
      <SkeletonRegion label="Loading Your Refunds…" className="grid gap-3">
        <SkeletonKpis className={KPI_GRID} count={3} />
        <SkeletonTable rows={4} cols={6} />
      </SkeletonRegion>
    )
  } else if (error && !data) {
    content = (
      <section className={card}>
        <EmptyState art="error" title="We Couldn’t Load Your Refunds">
          <p role="alert" className="text-xs font-semibold text-red-700">{error}</p>
          <button type="button" onClick={reload} className="mt-1 inline-flex min-h-8 items-center gap-1.5 rounded-lg border border-[#c5d5e5] bg-white px-3 text-xs font-semibold text-navy-900 hover:bg-[#e8f1fc]"><RefreshCw size={14} /> Try again</button>
        </EmptyState>
      </section>
    )
  } else if (data?.unavailable) {
    content = <>{requestsPanel}<Unavailable what="Your refunds" /></>
  } else {
    content = (
      <>
        {missing && <p role="status" className="rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-xs text-amber-900">We couldn’t find refund {wanted} among your refunds.</p>}
        <Body refunds={refunds} onOpen={setDetail} onView={setViewing} requests={requests} onRequest={() => { setNotice(''); setRequesting(true) }} onOpenRefund={setDetail} onCorrect={(r) => { setNotice(''); setCorrecting(r) }} />
      </>
    )
  }
  return (
    <AppShell breadcrumb="Refunds" actions={<RefreshButton onRefresh={reload} loading={loading} />}>
      <PageContainer className="grid gap-3 pb-4">
        {notice && <p role="status" className="rounded-lg border border-emerald-200 bg-emerald-50 px-3 py-2 text-xs font-semibold text-emerald-800">{notice}</p>}
        {content}
      </PageContainer>
      {requesting && <RequestRefundDialog onClose={() => setRequesting(false)} onSent={() => { setRequesting(false); setNotice('Sent. Your refund request is now with your Relationship Manager.'); requests.reload() }} />}
      {correcting && <RequestRefundDialog request={correcting} onClose={() => setCorrecting(null)} onSent={() => { setCorrecting(null); setNotice('Resubmitted. Your refund request is back with your Relationship Manager.'); requests.reload() }} />}
      {current && <RefundDetail refund={current} onClose={() => setDetail(null)} onView={setViewing} />}
      <LoanDocumentDialog document={viewing} onClose={() => setViewing(null)} />
    </AppShell>
  )
}
