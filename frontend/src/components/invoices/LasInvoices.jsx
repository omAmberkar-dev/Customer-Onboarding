import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { Download, Eye, RefreshCw } from 'lucide-react'
import Loader from '../common/Loader'
import LoanDocumentDialog from '../loans/LoanDocumentDialog'
import { useSearchParams } from 'react-router-dom'
import { DataTable, Panel, StatusPill } from '../finance/FinanceUi'
import { downloadLoanDocument, getMyLasInvoices } from '../../api/vendorApi'
import useLiveRefresh from '../../hooks/useLiveRefresh'
import { DOCUMENTS, formatLoanDate, formatMoney } from '../../utils/loans'
import { SkeletonRegion, SkeletonTable } from '../common/Skeleton'

// The viewer's document for one invoice: its PDF, as LAS issued it.
const documentOf = (invoice) => ({ ...DOCUMENTS.invoice(invoice), eyebrow: 'Invoices', subtitle: invoice.invoiceNo ? `Invoice No. ${invoice.invoiceNo}` : invoice.title })

const ACTION = 'inline-flex min-h-8 items-center gap-1 rounded-lg border px-2.5 text-[12px] font-semibold transition focus:outline-none focus-visible:ring-2 focus-visible:ring-brand-600/40 disabled:cursor-not-allowed disabled:opacity-50'

// What the customer can do with one LAS invoice: open its PDF in the viewer, or save it. View and download only: the portal
// never creates, edits or deletes an invoice LAS issued.
function Actions({ invoice, onView }) {
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  if (!invoice.hasDocument) return <span className="text-slate-400">—</span>
  const doc = documentOf(invoice)
  const download = async () => {
    setBusy(true)
    setError('')
    try { await downloadLoanDocument(doc.kind, doc.id, doc.fileName) } catch (err) { setError(err.message || 'Unable to Download the Invoice.') } finally { setBusy(false) }
  }
  return (
    <div className="flex flex-wrap items-center gap-1.5">
      <button type="button" onClick={() => onView(doc)} className={`${ACTION} border-brand-600 bg-brand-600 text-white hover:border-brand-700 hover:bg-brand-700`}><Eye size={13} aria-hidden="true" /> View<span className="sr-only"> invoice {invoice.invoiceNo || invoice.title}</span></button>
      <button type="button" onClick={download} disabled={busy} aria-label={`Download invoice ${invoice.invoiceNo || invoice.title}`} className={`${ACTION} border-[#c5d5e5] bg-white text-navy-900 hover:border-brand-600 hover:bg-[#e8f1fc]`}>{busy ? <Loader /> : <Download size={13} aria-hidden="true" />} Download</button>
      {error && <span role="alert" className="w-full text-[11px] font-semibold text-red-700">{error}</span>}
    </div>
  )
}

// The invoices LAS's maker and checker issued to this customer, on the Invoice screen beside the ones the customer uploads. They
// are LAS's own records (read through the backend, customer_journey.py): the same invoice number, amount, due date and status
// as on LAS's Invoicing screen, the PDF as it was emailed. A new one appears here by itself when LAS posts it (the header icon
// tells every open screen, utils/liveEvents.js). Shown only to a customer LAS has set up; a customer with none yet sees a line
// saying so, and one whose invoices cannot be read is told, never shown an empty list as if there were none.
export default function LasInvoices() {
  const [state, setState] = useState({ data: null, error: '', loading: true })
  const [viewing, setViewing] = useState(null)
  const closeViewer = useCallback(() => setViewing(null), [])

  const run = useCallback((quiet) => {
    if (!quiet) setState((s) => ({ ...s, loading: true, error: '' }))
    return getMyLasInvoices()
      .then((data) => setState({ data, error: '', loading: false }))
      .catch((err) => { if (!quiet) setState((s) => ({ data: s.data, error: err?.message || 'Your LAS Invoices Can’t Be Loaded Right Now.', loading: false })) })
  }, [])
  useEffect(() => { run(false) }, [run])
  useLiveRefresh(() => { run(true) })

  const { data, error, loading } = state
  const invoices = useMemo(() => (Array.isArray(data?.invoices) ? data.invoices : []), [data])
  // A notification for one invoice (/invoices?invoice=<id>) opens that invoice's PDF, once the list is loaded (and only once).
  const [params] = useSearchParams()
  const wanted = params.get('invoice') || ''
  const opened = useRef('')
  useEffect(() => {
    if (!wanted || opened.current === wanted) return
    const found = invoices.find((i) => i.id === wanted && i.hasDocument)
    if (!found) return
    opened.current = wanted
    setViewing(documentOf(found))
  }, [wanted, invoices])
  const columns = useMemo(() => [
    { key: 'invoiceNo', label: 'Invoice No.', render: (i) => <b className="text-navy-900">{i.invoiceNo || '—'}</b> },
    { key: 'title', label: 'Description', nowrap: false, render: (i) => <span className="block min-w-36"><b className="block text-navy-900">{i.title}</b><span className="text-[11px] text-slate-500">{i.kind === 'Dues' ? 'Interest and repayment' : 'Charges'}</span></span> },
    { key: 'drawdownNo', label: 'Drawdown No.', render: (i) => i.drawdownNo || '—' },
    { key: 'sanctionNo', label: 'Sanction No.', render: (i) => i.sanctionNo || '—' },
    { key: 'invoiceDate', label: 'Invoice Date', render: (i) => formatLoanDate(i.invoiceDate) },
    { key: 'dueDate', label: 'Due Date', render: (i) => formatLoanDate(i.dueDate) },
    { key: 'amount', label: 'Amount', align: 'right', render: (i) => formatMoney(i.amount, i.currency), sort: (i) => Number(i.amount) || 0 },
    { key: 'status', label: 'Status', render: (i) => <StatusPill status={i.status} /> },
    { key: 'actions', label: 'Invoice', sort: () => 0, nowrap: false, render: (i) => <Actions invoice={i} onView={setViewing} /> },
  ], [])

  // Not a LAS customer yet: nothing to show here, and no empty panel to puzzle over.
  if (!loading && !error && data && data.onboarded === false) return null
  return (
    <>
      <Panel
        title="LAS Invoices"
        id="las-invoices"
        subtitle="Invoices issued to you by Loans Against Securities for interest, repayments and charges. They appear here as soon as they are issued."
        action={<button type="button" onClick={() => run(false)} disabled={loading} className="inline-flex min-h-8 items-center gap-1.5 rounded-lg border border-[#c5d5e5] bg-white px-3 text-[12px] font-semibold text-navy-900 transition hover:border-brand-600 hover:bg-[#e8f1fc] disabled:opacity-50">{loading ? <Loader /> : <RefreshCw size={13} aria-hidden="true" />} Refresh</button>}
      >
        {loading && !data ? (
          <SkeletonRegion label="Loading your LAS invoices…"><SkeletonTable rows={3} cols={6} /></SkeletonRegion>
        ) : error && !data ? (
          <p role="alert" className="rounded-lg border border-red-200 bg-red-50 px-3 py-2 text-xs font-semibold text-red-700">{error}</p>
        ) : (
          <div className="grid gap-2">
            {error && <p role="alert" className="text-xs font-semibold text-red-700">{error}</p>}
            {data?.invoicesAvailable === false && <p role="status" className="rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-xs text-amber-900">Your invoices can’t be shown right now. Please check again later.</p>}
            {data?.statusAvailable === false && invoices.length > 0 && <p role="status" className="text-[11px] text-slate-500">Payment status can’t be checked right now, so each invoice shows as Issued.</p>}
            {invoices.length > 0 || data?.invoicesAvailable !== false ? (
              <DataTable columns={columns} rows={invoices} rowKey={(i) => i.id} minWidth={980} caption="LAS invoices" initialSort={{ key: 'dueDate', dir: 'desc' }} empty="No LAS invoices yet. They appear here as dues and charges are invoiced." />
            ) : null}
          </div>
        )}
      </Panel>
      <LoanDocumentDialog document={viewing} onClose={closeViewer} />
    </>
  )
}
