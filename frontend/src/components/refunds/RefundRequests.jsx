import { useEffect, useMemo, useState } from 'react'
import { AlertCircle, Plus } from 'lucide-react'
import Button from '../common/Button'
import Loader from '../common/Loader'
import StatusBadge from '../common/StatusBadge'
import { EmptyState } from '../common/Illustration'
import { SkeletonRegion, SkeletonTable } from '../common/Skeleton'
import { Drawer, Panel, Unavailable } from '../finance/FinanceUi'
import { getRefundOptions, submitRefundRequest } from '../../api/vendorApi'
import { formatDate, formatMoney } from '../../utils/finance'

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
const statusOf = (r) => REQUEST_STATUS[r.status] || { pill: r.status || '—', tone: 'neutral', stage: '' }

// The Request a Refund dialog: the customer's receipts with what each can refund; pick receipts, adjust amounts, send to LAS.
export function RequestRefundDialog({ onClose, onSent }) {
  const [load, setLoad] = useState({ loading: true, error: '', data: null })
  const [picked, setPicked] = useState({}) // receiptId -> amount text
  const [note, setNote] = useState('')
  const [busy, setBusy] = useState(false)
  const [refusal, setRefusal] = useState('')
  const [tried, setTried] = useState(false)

  const fetchOptions = () => {
    setLoad({ loading: true, error: '', data: null })
    getRefundOptions()
      .then((data) => setLoad({ loading: false, error: '', data: data || { receipts: [], unavailable: false } }))
      .catch((err) => setLoad({ loading: false, error: err?.message || 'Your receipts can’t be loaded right now. Please try again.', data: null }))
  }
  useEffect(() => { fetchOptions() }, [])

  const receipts = useMemo(() => (Array.isArray(load.data?.receipts) ? load.data.receipts.filter((r) => Number(r.excess) > 0) : []), [load.data])
  const byId = useMemo(() => new Map(receipts.map((r) => [r.receiptId, r])), [receipts])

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
      const result = await submitRefundRequest({ lines: ids.map((id) => ({ receiptId: id, amount: Number(String(picked[id]).replace(/,/g, '')) })), note: note.trim() })
      onSent(result?.request)
    } catch (err) {
      setRefusal(err?.message || 'Your refund request could not be sent right now. Please try again in a little while.')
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
    body = <EmptyState compact art="search" detail="You Have No Receipts With an Excess Amount to Refund Right Now." />
  } else {
    body = (
      <>
        <p className="mb-2 text-xs text-slate-600">Choose the receipts to refund. You can ask for less than the full excess on a receipt.</p>
        <ul className="grid gap-2" aria-label="Your receipts">
          {receipts.map((r) => {
            const open = Boolean(r.open)
            const on = r.receiptId in picked
            const err = on && tried ? problem(r.receiptId) : ''
            return (
              <li key={r.receiptId} className={`rounded-lg border px-3 py-2 ${open ? 'border-[#edf2f7] bg-[#f6f8fb] text-slate-500' : on ? 'border-brand-600 bg-[#f3f8fe]' : 'border-[#dce5ef] bg-white'}`}>
                <div className="flex flex-wrap items-center gap-x-3 gap-y-1.5">
                  <label className="flex min-w-0 flex-1 items-start gap-2.5">
                    <input type="checkbox" className="mt-0.5 size-4 shrink-0 accent-brand-600" checked={on} disabled={open || busy} onChange={() => toggle(r)} aria-label={`Select receipt ${r.srNo || r.receiptId}`} />
                    <span className="min-w-0 text-[12.5px]">
                      <b className="block text-navy-900">Receipt {r.srNo || r.receiptId}</b>
                      <span className="block text-[11px] text-slate-500">{[r.date && `received ${formatDate(r.date)}`, r.utrNo && `UTR ${r.utrNo}`, r.sanctionNo && `Sanction ${r.sanctionNo}`, r.disbursementNo && `Drawdown ${r.disbursementNo}`, `receipt ${formatMoney(r.amount, r.currency)}`, `dues ${formatMoney(r.dues, r.currency)}`].filter(Boolean).join(' · ')}</span>
                    </span>
                  </label>
                  <span className="text-right text-[11px] text-slate-600">Can Be Refunded<b className="block text-[13px] text-emerald-700">{formatMoney(r.excess, r.currency)}</b></span>
                  {open ? (
                    <StatusBadge tone="review" size="xs">Request In Progress</StatusBadge>
                  ) : on && (
                    <input className="app-field w-32 text-right tabular-nums" inputMode="decimal" value={picked[r.receiptId]} disabled={busy} aria-invalid={Boolean(err)} aria-label={`Refund amount for receipt ${r.srNo || r.receiptId}`}
                      onChange={(e) => setPicked((p) => ({ ...p, [r.receiptId]: e.target.value }))} />
                  )}
                </div>
                {err && <p role="alert" className="mt-1 text-[11.5px] font-medium text-red-600">{err}</p>}
              </li>
            )
          })}
        </ul>
        <label className="mt-3 block text-[12px] font-semibold text-navy-900">Note (Optional)
          <textarea className="app-field mt-1 min-h-16 w-full resize-y font-normal" maxLength={MAX_NOTE} value={note} disabled={busy} onChange={(e) => setNote(e.target.value)} />
        </label>
        <div className="mt-3 flex flex-wrap items-center justify-between gap-2 border-t border-[#edf0f4] pt-3">
          <p className="text-[13px] text-slate-600">Total Refund Requested <b className="ml-1 text-navy-900 tabular-nums">{formatMoney(total, currency)}</b></p>
          <Button onClick={submit} disabled={busy || !ids.length} aria-busy={busy}>{busy ? <><Loader /> Sending…</> : 'Submit Request'}</Button>
        </div>
        {refusal && <p role="alert" className="mt-2 flex items-start gap-1.5 rounded-lg border border-red-200 bg-red-50 px-3 py-2 text-xs font-semibold text-red-700"><AlertCircle size={14} className="mt-px shrink-0" aria-hidden="true" /> {refusal}</p>}
      </>
    )
  }
  return <Drawer title="Request a Refund" titleId="refund-request-title" wide onClose={() => { if (!busy) onClose() }}>{body}</Drawer>
}

// The refund the bank approved for this request, if the Refunds list has it: by the request's own id, else the same receipts.
function refundFor(request, refunds) {
  if (request.status !== 'Approved') return null
  const byId = refunds.find((f) => String(f.id) === String(request.id) || String(f.refundNo) === String(request.id))
  if (byId) return byId
  const want = (request.lines || []).map((l) => String(l.srNo ?? l.receiptId)).sort().join('|')
  return want ? refunds.find((f) => (f.receipts || []).map((x) => String(x.receiptNo)).sort().join('|') === want) || null : null
}

function RequestRow({ request: r, refunds, onOpenRefund }) {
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
      {remark && <p className="mt-1 rounded-md border border-red-200 bg-red-50 px-2.5 py-1 text-xs text-red-800"><b>{r.status === 'Declined' ? 'Declined.' : 'Not approved.'}</b> Reason: {r.remark}</p>}
      {refund && <button type="button" onClick={() => onOpenRefund(refund)} className="mt-1 text-xs font-semibold text-brand-700 underline">View Refund {refund.refundNo}</button>}
    </li>
  )
}

// My Refund Requests: every request the customer raised (and any LAS raised for them), newest first, with where each stands.
export function MyRefundRequests({ requests, loading, error, refunds, onRequest, onOpenRefund }) {
  const list = Array.isArray(requests?.requests) ? requests.requests : []
  const action = <Button className="min-h-8! px-3! py-1! text-[12.5px]!" onClick={onRequest}><Plus size={14} /> Request a Refund</Button>
  let body
  if (loading && !requests) {
    body = <SkeletonRegion label="Loading Your Refund Requests…"><SkeletonTable rows={2} cols={3} /></SkeletonRegion>
  } else if (error && !requests) {
    body = <p role="alert" className="text-xs font-semibold text-red-700">{error}</p>
  } else if (requests?.unavailable) {
    body = <Unavailable what="Your refund requests" />
  } else if (!list.length) {
    body = <EmptyState compact art="drawdown" detail="No Refund Requests Yet. Choose Request a Refund to Raise One." />
  } else {
    body = <ul className="divide-y divide-[#edf0f4]" aria-label="Refund requests">{list.map((r) => <RequestRow key={r.id} request={r} refunds={refunds} onOpenRefund={onOpenRefund} />)}</ul>
  }
  return <Panel title="My Refund Requests" subtitle="Excess you have paid can be refunded to your registered bank account once the bank approves it." action={action}>{body}</Panel>
}
