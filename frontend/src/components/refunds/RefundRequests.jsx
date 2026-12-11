import { useEffect, useMemo, useState } from 'react'
import { AlertCircle, Info, Plus } from 'lucide-react'
import Button from '../common/Button'
import Loader from '../common/Loader'
import StatusBadge from '../common/StatusBadge'
import { EmptyState } from '../common/Illustration'
import { SkeletonRegion, SkeletonTable } from '../common/Skeleton'
import { Drawer, Panel, Unavailable } from '../finance/FinanceUi'
import { getRefundOptions, resubmitRefundRequest, submitRefundRequest } from '../../api/vendorApi'
import { formatDate, formatMoney, loadFinance } from '../../utils/finance'
import { PushbackNotice } from '../loans/PushbackCorrection'
import { isReturnedRow, returnedByText } from '../../utils/pushback'

const cents = (v) => Math.round((Number(v) || 0) * 100)
const MAX_NOTE = 500
const LAS_DOWN = 'We can’t reach LAS right now, so your receipts can’t be shown. Please try again in a little while.'

// LAS's request statuses in the customer's words: the pill, the badge tone, and where the request stands.
const REQUEST_STATUS = {
  Requested: { pill: 'Requested', tone: 'submitted', stage: 'With Your Relationship Manager' },
  Pending: { pill: 'Pending', tone: 'review', stage: 'With the Checker' },
  Approving: { pill: 'Approving', tone: 'review', stage: 'With the Checker' },
  Approved: { pill: 'Approved', tone: 'success', stage: 'Refunded' },
  Rejected: { pill: 'Rejected', tone: 'failed', stage: 'Not Approved' },
  Declined: { pill: 'Declined', tone: 'failed', stage: 'Declined' },
}
// An open return round (Pushback to Customer) wins over the stored status.
const statusOf = (r) => (isReturnedRow(r) ? { pill: 'Returned for correction', tone: 'returned', stage: `Returned by ${returnedByText(r.pushback)}` } : REQUEST_STATUS[r.status]) ||{ pill: r.status || '—', tone: 'neutral', stage: '' }

const symbolOf = (currency) => (!currency || currency === 'INR' ? '' : currency)
const LABEL = 'text-[10.5px] font-bold uppercase tracking-[0.04em] text-slate-500'

// One labelled fact of a receipt (a label over its value); nothing when the receipt has none.
const Fact = ({ label, value, wide = false }) => (value ? <div className={`min-w-0 ${wide ? 'col-span-2' : ''}`}><dt className={LABEL}>{label}</dt><dd className="mt-0.5 whitespace-nowrap text-[12.5px] font-semibold tabular-nums text-navy-900">{value}</dd></div> : null)

// Your recent receipts that cannot be refunded, each with LAS's reason (so an empty list is never a mystery).
function NotAvailableList({ rows }) {
  if (!rows.length) return null
  return (
    <section className="mt-4" aria-label="Receipts that cannot be refunded">
      <h3 className={`flex items-center gap-1.5 ${LABEL}`}>Not Available for a Refund<span className="rounded-full bg-[#eef2f7] px-1.5 text-[11px] font-semibold leading-5 text-[#5b708c]">{rows.length}</span></h3>
      <ul className="mt-1.5 grid gap-1.5">
        {rows.map((r) => (
          <li key={r.receiptId || r.srNo} className="flex items-start gap-2.5 rounded-lg border border-[#edf2f7] bg-[#f8fafc] px-3 py-2 text-[12.5px]">
            <Info size={15} className="mt-0.5 shrink-0 text-slate-400" aria-hidden="true" />
            <div className="min-w-0">
              <p className="flex flex-wrap items-baseline gap-x-2">
                <b className="text-navy-900">Receipt {r.srNo || r.receiptId}</b>
                {r.date && <span className="text-slate-500">Received {formatDate(r.date)}</span>}
                {r.amount != null && <span className="font-semibold tabular-nums text-slate-600">{formatMoney(r.amount, 'INR')}</span>}
              </p>
              <p className="mt-0.5 text-slate-500">{r.reason}</p>
            </div>
          </li>
        ))}
      </ul>
    </section>
  )
}

// One receipt the customer may ask a refund for: its facts as labelled columns, what can be refunded, and, once picked, the amount to refund.
function ReceiptOption({ r, on, busy, err, value, onToggle, onAmount }) {
  const no = r.srNo || r.receiptId
  const open = Boolean(r.open)
  const sym = symbolOf(r.currency)
  const frame = open ? 'border-[#edf2f7] bg-[#f6f8fb]' : on ? 'border-brand-600 bg-white shadow-[0_0_0_1px_#1769e8]' : 'border-[#dce5ef] bg-white hover:border-[#b7d4f5]'
  return (
    <li className={`overflow-hidden rounded-xl border transition ${frame}`}>
      <label className={`flex items-start gap-3 px-3.5 pt-3 ${open ? 'cursor-not-allowed' : 'cursor-pointer'}`}>
        <input type="checkbox" className="mt-0.5 size-4 shrink-0 accent-brand-600" checked={on} disabled={open || busy} onChange={onToggle} aria-label={`Select receipt ${no}`} />
        <span className="min-w-0 flex-1">
          <b className={`block text-[13.5px] ${open ? 'text-slate-500' : 'text-navy-900'}`}>Receipt {no}</b>
          {r.date && <span className="mt-0.5 block text-[12px] text-slate-500">Received {formatDate(r.date)}</span>}
        </span>
        <span className="shrink-0 text-right">
          <span className={`block ${LABEL}`}>Can Be Refunded</span>
          <b className={`mt-0.5 block text-[15px] tabular-nums ${open ? 'text-slate-500' : 'text-emerald-700'}`}>{formatMoney(r.excess, r.currency)}</b>
        </span>
      </label>
      <dl className="mx-3.5 mt-3 grid grid-cols-2 gap-x-4 gap-y-2.5 border-t border-[#edf2f7] pb-3 pt-3 sm:grid-cols-4">
        <Fact label="UTR" value={r.utrNo} wide />
        <Fact label="Sanction No." value={r.sanctionNo} />
        <Fact label="Drawdown No." value={r.disbursementNo} />
        <Fact label="Receipt Amount" value={formatMoney(r.amount, r.currency)} wide />
        <Fact label="Kept for Dues" value={formatMoney(r.dues, r.currency)} wide />
      </dl>
      {open && <div className="border-t border-[#edf2f7] px-3.5 py-2"><StatusBadge tone="review" size="xs">Request In Progress</StatusBadge></div>}
      {on && !open && (
        <div className="border-t border-[#cfe0f5] bg-[#f1f7fe] px-3.5 py-2.5">
          <div className="flex flex-wrap items-center justify-between gap-x-3 gap-y-1.5">
            <span className="text-[12.5px] font-semibold text-navy-900">Refund Amount <span className="font-normal text-slate-500">(up to {formatMoney(r.excess, r.currency)})</span></span>
            <span className={`refund-amount flex h-9 w-44 shrink-0 items-center gap-1.5 rounded-lg border bg-white pl-2.5 focus-within:ring-2 focus-within:ring-brand-600/25 ${err ? 'border-red-400' : 'border-[#c5d5e5] focus-within:border-brand-600'}`}>
              <span className="text-[13px] font-semibold text-slate-500" aria-hidden="true">{sym}</span>
              <input className="text-[13px] font-semibold tabular-nums text-navy-900" inputMode="decimal" value={value} disabled={busy}
                aria-invalid={Boolean(err)} aria-label={`Refund amount for receipt ${no}`} onChange={(e) => onAmount(e.target.value)} />
            </span>
          </div>
          {err && <p role="alert" className="mt-1.5 text-right text-[11.5px] font-medium text-red-600">{err}</p>}
        </div>
      )}
    </li>
  )
}

// What the dialog's banner shows for the customer's total outstanding (LAS's summary.outstanding, from the finance answer
// fetched when the dialog opens). Returns { value, note } to show it, or null to show nothing.
// TODO(human): implement outstandingOf(finance) below.
function outstandingOf(finance) {
  return null
}

// The Request a Refund dialog:the customer's receipts with what each can refund; pick receipts, adjust amounts, send to LAS.
// With `request` (a returned one, Pushback to Customer) the dialog corrects that request: its receipts and amounts and note are filled in, and it is
// sent back as the same request.
export function RequestRefundDialog({ onClose, onSent, request = null }) {
  const [load, setLoad] = useState({ loading: true, error: '', data: null })
  const [picked, setPicked] = useState(() => Object.fromEntries((request?.lines || []).map((l) => [String(l.receiptId), String(l.amount ?? '')]))) // receiptId -> amount text
  const [note, setNote] = useState(request?.note || '')
  const [busy, setBusy] = useState(false)
  const [refusal, setRefusal] = useState('')
  const [tried, setTried] = useState(false)

  const fetchOptions = () => {
    setLoad({ loading: true, error: '', data: null })
    getRefundOptions()
      .then((data) => setLoad({ loading: false, error: '', data: data || { receipts: [], unavailable: false } }))
      .catch((err) => setLoad({ loading: false, error: err?.message || 'Your receipts can’t be loaded right now. Please try again.', data: null }))
  }
  // The total outstanding is read fresh (not from the shared minute-old cache) so the figure is what the customer owes as they ask.
  const [finance, setFinance] = useState({ loading: true, data: null })
  const fetchFinance = () => {
    setFinance({ loading: true, data: null })
    loadFinance({ fresh: true })
      .then((data) => setFinance({ loading: false, data }))
      .catch(() => setFinance({ loading: false, data: null }))
  }
  useEffect(() => { fetchOptions(); fetchFinance() }, [])

  const receipts = useMemo(() => (Array.isArray(load.data?.receipts) ? load.data.receipts.filter((r) => Number(r.excess) > 0) : []), [load.data])
  const byId = useMemo(() => new Map(receipts.map((r) => [r.receiptId, r])), [receipts])
  const notAvailable = useMemo(() => (Array.isArray(load.data?.notAvailable) ? load.data.notAvailable : []), [load.data])

  const problem = (receiptId) => {
    const r = byId.get(receiptId)
    const text = String(picked[receiptId] ?? '').trim().replace(/,/g, '')
    if (!text || !/^\d+(\.\d+)?$/.test(text)) return 'Enter an amount.'
    if (!/^\d+(\.\d{1,2})?$/.test(text)) return 'Use at most 2 decimals.'
    const value = Number(text)
    if (value <= 0) return 'The amount must be more than 0.'
    if (cents(value) > cents(r.excess)) return `The most you can refund here is ${formatMoney(r.excess, r.currency)}.`
    return ''
  }
  const ids = Object.keys(picked).filter((id) => byId.has(id))
  const total = ids.reduce((a, id) => a + (problem(id) ? 0 : cents(String(picked[id]).replace(/,/g, ''))), 0) / 100
  const currency = receipts[0]?.currency || 'INR'

  const toggle = (r) => setPicked((p) => {
    const next = { ...p }
    if (r.receiptId in next) delete next[r.receiptId]
    else next[r.receiptId] = Number(r.excess).toFixed(2)
    return next
  })
  const submit = async () => {
    setRefusal('')
    setTried(true)
    if (!ids.length || ids.some(problem)) return
    setBusy(true)
    try {
      const lines = ids.map((id) => ({ receiptId: id, amount: Number(String(picked[id]).replace(/,/g, '')) }))
      const result = request ? await resubmitRefundRequest(request.id, { lines, note: note.trim() }) : await submitRefundRequest({ lines, note: note.trim() })
      onSent(result?.request)
    } catch (err) {
      setRefusal(err?.message || (request ? 'Your corrected refund request could not be sent right now. Please try again in a little while.' : 'Your refund request could not be sent right now. Please try again in a little while.'))
      setBusy(false)
    }
  }

  let body
  if (load.loading) {
    body = <SkeletonRegion label="Loading Your Receipts…" className="grid gap-3"><SkeletonTable rows={3} cols={3} /></SkeletonRegion>
  } else if (load.error) {
    body = <p role="alert" className="text-xs font-semibold text-red-700">{load.error} <button type="button" onClick={fetchOptions} className="underline">Try again</button></p>
  } else if (load.data?.unavailable) {
    body = <p role="status" className="rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-xs text-amber-900">{LAS_DOWN}</p>
  } else if (!receipts.length) {
    body = <><EmptyState compact art="search" detail="You Have No Receipts With an Excess Amount to Refund Right Now." /><NotAvailableList rows={notAvailable} /></>
  } else {
    body = (
      <>
        {load.data?.outstanding != null && (
          <p className="mb-2 flex items-center justify-between rounded-lg border border-[#dce5ef] bg-[#f7f9fc] px-3 py-2 text-[12.5px] text-slate-600">
            <span>Outstanding on your loans</span>
            <b className="tabular-nums text-navy-900">{formatMoney(load.data.outstanding, 'INR')}</b>
          </p>
        )}
        <p className="mb-3 text-[12.5px] text-slate-600">Choose the receipts to refund. You can ask for less than the full excess on a receipt.</p>
        <ul className="grid gap-3" aria-label="Your receipts">
          {receipts.map((r) => (
            <ReceiptOption key={r.receiptId} r={r} on={r.receiptId in picked} busy={busy} value={picked[r.receiptId] ?? ''}
              err={r.receiptId in picked && tried ? problem(r.receiptId) : ''} onToggle={() => toggle(r)}
              onAmount={(v) => setPicked((p) => ({ ...p, [r.receiptId]: v }))} />
          ))}
        </ul>
        <NotAvailableList rows={notAvailable} />
        <label className="mt-4 block text-[12.5px] font-semibold text-navy-900">Note (Optional)
          <textarea className="app-field mt-1 h-16 min-h-0! w-full resize-y text-[12.5px] font-normal" maxLength={MAX_NOTE} value={note} disabled={busy} onChange={(e) => setNote(e.target.value)} />
        </label>
        {refusal && <p role="alert" className="mt-3 flex items-start gap-1.5 rounded-lg border border-red-200 bg-red-50 px-3 py-2 text-xs font-semibold text-red-700"><AlertCircle size={14} className="mt-px shrink-0" aria-hidden="true" /> {refusal}</p>}
        {/* The total and the button stay in view while the list scrolls. */}
        <div className="sticky bottom-0 -mx-4 -mb-4 mt-4 flex flex-wrap items-center justify-between gap-x-4 gap-y-2 border-t border-[#edf0f4] bg-white px-4 py-3">
          <div>
            <p className="text-[13px] text-slate-600">Total Refund Requested <b className="ml-1 text-[15px] tabular-nums text-navy-900">{formatMoney(total, currency)}</b></p>
            <span className="text-[11.5px] text-slate-500">{ids.length === 0 ? 'No receipt selected' : `${ids.length} of ${receipts.length} receipt${receipts.length === 1 ? '' : 's'} selected`}</span>
          </div>
          <Button onClick={submit} disabled={busy || !ids.length} aria-busy={busy}>{busy ? <><Loader /> Sending…</> : request ? 'Resubmit to LAS' : 'Submit Request'}</Button>
        </div>
      </>
    )
  }
  const outstanding = outstandingOf(finance.data)
  return (
    <Drawer title={request ? `Correct Refund Request ${request.id}` : 'Request a Refund'} titleId="refund-request-title" wide onClose={() => { if (!busy) onClose() }}>
      {outstanding && (
        <div className="mb-3 flex flex-wrap items-center justify-between gap-2 rounded-lg border border-[#cfe0f5] bg-[#f1f7fe] px-3.5 py-2.5">
          <span className="text-[12.5px] font-semibold text-navy-900">Total Outstanding on Your Loans</span>
          <span className="text-right">
            <b className="text-[15px] tabular-nums text-navy-900">{outstanding.value}</b>
            {outstanding.note && <span className="block text-[11.5px] text-slate-500">{outstanding.note}</span>}
          </span>
        </div>
      )}
      {body}
    </Drawer>
  )
}

// The refund the bank approved for this request, if the Refunds list has it: by the request's own id, else the same receipts.
function refundFor(request, refunds) {
  if (request.status !== 'Approved') return null
  const byId = refunds.find((f) => String(f.id) === String(request.id) || String(f.refundNo) === String(request.id))
  if (byId) return byId
  const want = (request.lines || []).map((l) => String(l.srNo ?? l.receiptId)).sort().join('|')
  return want ? refunds.find((f) => (f.receipts || []).map((x) => String(x.receiptNo)).sort().join('|') === want) || null : null
}

function RequestRow({ request: r, refunds, onOpenRefund, onCorrect }) {
  const status = statusOf(r)
  const refund = refundFor(r, refunds)
  const remark = (r.status === 'Declined' || r.status === 'Rejected') && r.remark
  return (
    <li className="py-2.5 first:pt-0 last:pb-0">
      <div className="flex flex-wrap items-center justify-between gap-x-3 gap-y-1">
        <span className="flex flex-wrap items-center gap-2">
          <StatusBadge tone={status.tone}>{status.pill}</StatusBadge>
          <span className="text-xs font-semibold text-navy-900">{status.stage}</span>
        </span>
        <b className="text-[13px] tabular-nums text-navy-900">{formatMoney(r.amount, r.currency)}</b>
      </div>
      <p className="mt-1 text-[11.5px] text-slate-600">
        {[r.requestedAt && `Requested ${formatDate(r.requestedAt)}`, (r.lines || []).length > 0 && `Receipts: ${r.lines.map((l) => `${l.srNo ?? l.receiptId} (${formatMoney(l.amount, r.currency)})`).join(', ')}`].filter(Boolean).join(' · ')}
      </p>
      {/* Returned by LAS's maker or checker: the remark and who sent it back. Its receipts, amounts and note can be corrected and sent back as the same request. */}
      <PushbackNotice row={r} noun="request" onCorrect={onCorrect ? () => onCorrect(r) : undefined} />
      {remark && <p className="mt-1 rounded-md border border-red-200 bg-red-50 px-2.5 py-1 text-xs text-red-800"><b>{r.status === 'Declined' ? 'Declined.' : 'Not approved.'}</b> Reason: {r.remark}</p>}
      {refund && <button type="button" onClick={() => onOpenRefund(refund)} className="mt-1 text-xs font-semibold text-brand-700 underline">View Refund {refund.refundNo}</button>}
    </li>
  )
}

// My Refund Requests: every request the customer raised (and any LAS raised for them), newest first, with where each stands.
// The "Request a Refund" button, shared by the merged Refunds panel and the standalone request panel.
export function RequestRefundButton({ onRequest }) {
  return <Button className="min-h-8! px-3! py-1! text-[12.5px]!" onClick={onRequest}><Plus size={14} /> Request a Refund</Button>
}

// The customer's refund requests (open ones with LAS), as a list. Used inside the merged Refunds panel.
export function RefundRequestsList({ requests, loading, error, refunds, onOpenRefund, onCorrect }) {
  const list = Array.isArray(requests?.requests) ? requests.requests : []
  if (loading && !requests) {
    return <SkeletonRegion label="Loading Your Refund Requests…"><SkeletonTable rows={2} cols={3} /></SkeletonRegion>
  }
  if (error && !requests) return <p role="alert" className="text-xs font-semibold text-red-700">{error}</p>
  if (requests?.unavailable) return <Unavailable what="Your refund requests" />
  if (!list.length) return null
  return <ul className="divide-y divide-[#edf0f4]" aria-label="Refund requests">{list.map((r) => <RequestRow key={r.id} request={r} refunds={refunds} onOpenRefund={onOpenRefund} onCorrect={onCorrect} />)}</ul>
}

export function MyRefundRequests({ requests, loading, error, refunds, onRequest, onOpenRefund, onCorrect }) {
  let body = <RefundRequestsList requests={requests} loading={loading} error={error} refunds={refunds} onOpenRefund={onOpenRefund} onCorrect={onCorrect} />
  if (!body) body = <EmptyState compact art="drawdown" detail="No Refund Requests Yet. Choose Request a Refund to Raise One." />
  return <Panel title="My Refund Requests" subtitle="Excess you have paid can be refunded to your registered bank account once the bank approves it." action={<RequestRefundButton onRequest={onRequest} />}>{body}</Panel>
}
