import { useEffect, useMemo, useState } from 'react'
import Badge from '../components/common/StatusBadge'
import { AlertCircle, CheckCircle2, Check, ChevronLeft, ChevronRight, ChevronsLeft, ChevronsRight, ClipboardList, Clock, FilePenLine, ShieldCheck, Undo2, UserCheck, X, XCircle } from 'lucide-react'
import AppShell from '../components/layout/AppShell'
import { Illustration } from '../components/common/Illustration'
import PageContainer from '../components/layout/PageContainer'
import useAuth from '../hooks/useAuth'
import { getUpdateRequests, UPDATE_REQUESTS_CHANGED_EVENT } from '../api/vendorApi'
import { SkeletonList, SkeletonRegion } from '../components/common/Skeleton'
import RecordCard from '../components/common/RecordCard'
import usePhoneLayout from '../hooks/usePhoneLayout'
import { formatServerDate, formatServerDateTime, parseServerTime } from '../utils/serverTime'

const POLL_INTERVAL_MS = 10000
const PAGE_SIZES = [5, 10, 20, 50]

const FIELD_LABELS = {
  vendor_legal_name: 'Customer Legal Name', contact_no: 'Phone Number', vendor_type: 'Customer Type', year_established: 'Year Established',
  currency: 'Transaction currency', registration_number: 'Company registration number', msme_status: 'MSME status', udyam_number: 'MSME / Udyam number',
  gstin: 'GSTIN', pan: 'PAN', aadhaar_no: 'Aadhaar Number', cin: 'CIN',
  street: 'Address Line 1', city: 'City', district: 'District / County', region: 'State', postal_code: 'Postal / PIN Code',
  depository: 'Depository', demat_id: 'Demat ID', dp_id: 'DP ID', bo_id: 'BO ID',
  account_holder_name: 'Account Holder Name', bank_name: 'Bank Name', branch_name: 'Branch Name', bank_account_no: 'Account Number', ifsc_code: 'IFSC Code',
}

// Same colours and shape as the status badges on the maker/checker vendor screens. The badge says "Pending",
// "Approved", "Rejected" or "Returned"; the timeline shows whether a pending request is with the LAS maker or checker.
const STATUS_STYLES = {
  'update requested': { label: 'Requested', tone: 'pending' },
  'sent for approval': { label: 'Forwarded', tone: 'review' },
  approved: { label: 'Approved', tone: 'success' },
  rejected: { label: 'Rejected', tone: 'failed' },
  returned: { label: 'Returned', tone: 'returned' },
  cancelled: { label: 'Cancelled', tone: 'neutral' },
}

function StatusBadge({ status }) {
  const style = STATUS_STYLES[status] || { label: status, tone: 'neutral' }
  return <Badge tone={style.tone}>{style.label}</Badge>
}

const IN_REVIEW = ['update requested', 'sent for approval']

const STATUS_MESSAGES = {
  'update requested': 'With the LAS Maker, Who Verifies Your Request. Your Current Details Stay Active Until It Is Approved.',
  'sent for approval': 'Verified by the LAS Maker and Now With the LAS Checker for Approval. Your Current Details Stay Active Until Then.',
  approved: 'Approved — Your Customer Details Have Been Updated.',
  rejected: 'This Request Was Rejected. Your Existing Details Are Unchanged.',
  returned: 'Returned for Correction — Your Existing Details Are Unchanged. You Can Send a New Request.',
  cancelled: 'This Request Was Cancelled. Your Existing Details Are Unchanged.',
}

// The line under a request's status. A forwarded request names the checker it is with, when LAS says who.
const statusMessage = (request) => (request.status === 'sent for approval' && request.checker_actor
  ? `Verified by the LAS Maker and Now With the LAS Checker (${request.checker_actor}) for Approval. Your Current Details Stay Active Until Then.`
  : STATUS_MESSAGES[request.status])

// Why a returned or rejected request was sent back (the reviewer's words), or ''.
const reasonOf = (request) => (['returned', 'rejected'].includes(request.status) ? String(request.rejection_reason || '').trim() : '')

const FILTERS = [
  ['all', 'All'],
  ['review', 'Pending'],
  ['approved', 'Approved'],
  ['returned', 'Returned'],
  ['rejected', 'Rejected'],
]

const HOW_IT_WORKS = [
  { icon: FilePenLine, title: 'You Send a Request', text: 'Edit Your Details From Your Profile and Click Send Request. Your Identity and Registered Address Details Can’t Be Changed.' },
  { icon: UserCheck, title: 'A LAS Maker Verifies It', text: 'The LAS Maker Checks the Changes You Asked for, and May Return the Request to You for Correction.' },
  { icon: ShieldCheck, title: 'A LAS Checker Approves It', text: 'Once the LAS Checker Approves, Your Customer Details Are Updated Everywhere.' },
]

// The database stores timestamps in UTC without a timezone marker ("2026-10-01 05:54:31"); utils/serverTime reads
// them as UTC and shows them in IST.
const formatDate = (value) => {
  return parseServerTime(value) ? formatServerDate(value) : String(value || '')
}

const timeAgo = (value) => {
  const date = parseServerTime(value)
  if (!date) return ''
  const minutes = Math.max(0, Math.round((Date.now() - date.getTime()) / 60000))
  if (minutes < 1) return 'just now'
  if (minutes < 60) return `${minutes} min ago`
  const hours = Math.round(minutes / 60)
  if (hours < 24) return `${hours} hr ago`
  const days = Math.round(hours / 24)
  return `${days} day${days === 1 ? '' : 's'} ago`
}

const fieldNames = (request) => request.changed_fields.map((field) => FIELD_LABELS[field] || field)

export default function UpdateRequestsPage() {
  const phone = usePhoneLayout()
  const { user } = useAuth()
  const [requests, setRequests] = useState([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [selected, setSelected] = useState(null)
  const [filter, setFilter] = useState('all')
  const [page, setPage] = useState(0)
  const [rowsPerPage, setRowsPerPage] = useState(PAGE_SIZES[0])

  // Loads once with a spinner, then keeps the list fresh without one: on a timer, when the tab
  // regains focus, and straight away when a request is sent from the profile panel.
  useEffect(() => {
    if (!user?.vendor_id) return undefined
    let ignore = false
    const load = (initial) => {
      if (initial) setLoading(true)
      getUpdateRequests(user.vendor_id)
        .then((rows) => { if (!ignore) { setRequests(rows); setError('') } })
        .catch((requestError) => { if (!ignore && initial) setError(requestError?.message || 'Unable to Load Update Requests.') })
        .finally(() => { if (!ignore && initial) setLoading(false) })
    }
    load(true)
    const refresh = () => { if (document.visibilityState === 'visible') load(false) }
    const timer = setInterval(refresh, POLL_INTERVAL_MS)
    window.addEventListener('focus', refresh)
    document.addEventListener('visibilitychange', refresh)
    window.addEventListener(UPDATE_REQUESTS_CHANGED_EVENT, refresh)
    return () => {
      ignore = true
      clearInterval(timer)
      window.removeEventListener('focus', refresh)
      document.removeEventListener('visibilitychange', refresh)
      window.removeEventListener(UPDATE_REQUESTS_CHANGED_EVENT, refresh)
    }
  }, [user?.vendor_id])

  // Keep an open details popup in step with the latest data (e.g. its status moving on).
  useEffect(() => {
    setSelected((current) => (current ? requests.find((item) => item.request_id === current.request_id) || current : current))
  }, [requests])

  const counts = useMemo(() => ({
    total: requests.length,
    review: requests.filter((item) => IN_REVIEW.includes(item.status)).length,
    approved: requests.filter((item) => item.status === 'approved').length,
    rejected: requests.filter((item) => item.status === 'rejected').length,
    returned: requests.filter((item) => item.status === 'returned').length,
  }), [requests])

  const openRequest = requests.find((item) => IN_REVIEW.includes(item.status))
  const matching = requests.filter((item) => filter === 'all' || (filter === 'review' ? IN_REVIEW.includes(item.status) : item.status === filter))
  const pageCount = Math.max(1, Math.ceil(matching.length / rowsPerPage))
  const currentPage = Math.min(page, pageCount - 1)
  const visible = matching.slice(currentPage * rowsPerPage, (currentPage + 1) * rowsPerPage)
  const rangeStart = matching.length ? currentPage * rowsPerPage + 1 : 0
  // Up to five page numbers, centred on the current page where there are enough pages.
  const windowStart = Math.max(0, Math.min(currentPage - 2, pageCount - 5))
  const pageNumbers = Array.from({ length: Math.min(5, pageCount) }, (_, index) => windowStart + index)
  const rangeEnd = Math.min((currentPage + 1) * rowsPerPage, matching.length)

  return (
    <AppShell breadcrumb="Change Requests">
      <PageContainer wide className="vendor-workspace h-full">
        <div className="mx-auto flex h-full max-w-[1820px] min-h-0 flex-col gap-3 overflow-y-auto px-1 pb-3 sm:px-2">
          <div className="grid shrink-0 gap-3 sm:grid-cols-3 xl:grid-cols-5">
            <StatTile icon={ClipboardList} tone="text-[#1769e8] bg-[#f4f8fc]" label="Total Requests" value={counts.total} />
            <StatTile icon={Clock} tone="text-amber-600 bg-amber-50" label="Pending" value={counts.review} />
            <StatTile icon={CheckCircle2} tone="text-emerald-600 bg-emerald-50" label="Approved" value={counts.approved} />
            <StatTile icon={Undo2} tone="text-orange-600 bg-orange-50" label="Returned" value={counts.returned} />
            <StatTile icon={XCircle} tone="text-red-500 bg-red-50" label="Rejected" value={counts.rejected} />
          </div>

          {openRequest && (
            <section className="shrink-0 rounded-xl border border-[#b7d4f5] bg-[#f7fafd] px-4 py-3 shadow-[0_1px_3px_rgb(16_42_76/0.04)]">
              <div className="flex flex-wrap items-start justify-between gap-2">
                <div>
                  <p className="text-[11px] font-bold uppercase tracking-[0.05em] text-[#1769e8]">Current Request</p>
                  <h2 className="mt-0.5 text-sm font-extrabold text-[#243e58]">Request #{openRequest.request_id} · sent {timeAgo(openRequest.requested_at)}</h2>
                  <p className="mt-0.5 text-xs text-[#5b708c]">{statusMessage(openRequest)}</p>
                </div>
                <button type="button" onClick={() => setSelected(openRequest)} className="inline-flex h-8 shrink-0 items-center rounded-lg border border-[#3f8fe0] bg-white px-3.5 text-[#1769e8] transition hover:bg-[#e8f1fc]"><span className="text-xs font-bold">View Details</span></button>
              </div>
              <div className="mt-3"><StatusTimeline request={openRequest} /></div>
              <div className="mt-3 flex flex-wrap items-center gap-1.5 text-xs">
                <span className="text-[#5b708c]">Changing:</span>
                {fieldNames(openRequest).map((name) => <span key={name} className="rounded-full border border-[#c5d5e5] bg-white px-2.5 py-0.5 font-medium text-[#3d5068]">{name}</span>)}
              </div>
            </section>
          )}

          {!openRequest && ['returned', 'rejected'].includes(requests[0]?.status) && (
            <section className="shrink-0 rounded-xl border border-orange-200 bg-orange-50 px-4 py-2.5 text-xs text-orange-900" aria-label={requests[0].status === 'returned' ? 'Latest Request Returned' : 'Latest Request Rejected'}>
              <div className="flex flex-wrap items-start justify-between gap-2">
                <p className="min-w-0 flex-1">
                  <b>Request #{requests[0].request_id} was {requests[0].status === 'returned' ? 'returned for correction' : 'rejected'}.</b> {reasonOf(requests[0]) ? <>Reason: “{reasonOf(requests[0])}”. </> : ''}Your existing details are unchanged. You can send a new request from your profile.
                </p>
                <button type="button" onClick={() => setSelected(requests[0])} className="inline-flex h-7 shrink-0 items-center rounded-lg border border-orange-300 bg-white px-3 text-xs font-bold text-orange-800 transition hover:bg-orange-100">View Details</button>
              </div>
            </section>
          )}

          <section className="shrink-0 overflow-hidden rounded-[10px] border border-[#dce5ef] bg-white shadow-[0_1px_3px_rgb(16_42_76/0.04)]">
            <div className="flex flex-wrap items-center justify-between gap-3 px-4 pb-2 pt-3 sm:px-5">
              <div className="flex items-center gap-2">
                <h2 className="text-[13px] font-extrabold text-[#243e58]">Request History</h2>
                <span className="grid min-w-5 place-items-center rounded-full bg-[#f4f8fc] px-1.5 py-0.5 text-[11px] font-bold text-[#1769e8]">{matching.length}</span>
              </div>
              <div className="flex gap-1.5 text-xs" role="tablist" aria-label="Filter Requests">
                {FILTERS.map(([value, label]) => (
                  <button key={value} type="button" role="tab" aria-selected={filter === value} onClick={() => { setFilter(value); setPage(0) }} className={`min-h-10 rounded-full border px-3.5 py-1 transition sm:min-h-0 sm:px-3 ${filter === value ? 'border-[#1769e8] bg-[#1769e8] text-white' : 'border-[#c5d5e5] bg-white text-[#5b708c] hover:border-[#1769e8] hover:text-[#1769e8]'}`}>
                    <span className={filter === value ? 'font-bold' : 'font-medium'}>{label}</span>
                  </button>
                ))}
              </div>
            </div>

            {loading ? (
              <SkeletonRegion label="Loading requests…" className="border-t border-[#dce5ef]"><SkeletonList rows={5} bare /></SkeletonRegion>
            ) : error ? (
              <div role="alert" className="m-5 flex items-center gap-2 rounded-lg border border-red-200 bg-red-50 px-4 py-4 text-sm font-semibold text-red-800"><AlertCircle size={18} /> {error}</div>
            ) : matching.length === 0 ? (
              <div className="flex flex-col items-center justify-center gap-1.5 border-t border-[#dce5ef] px-4 py-4 text-center">
                <Illustration name="empty" size={110} />
                <p className="text-sm font-bold text-[#243e58]">{requests.length ? 'No Requests in This View' : 'No Update Requests Yet'}</p>
                <p className="max-w-md text-xs text-slate-500">{requests.length ? 'Try Another Filter to See Your Other Requests.' : 'When You Edit Your Details From Your Profile and Send a Request, It Will Show Up Here So You Can Follow Its Progress.'}</p>
              </div>
            ) : phone ? (
              <div role="list" aria-label="Request history" className="grid gap-2 border-t border-[#dce5ef] p-3">
                {visible.map((item, index) => (
                  <RecordCard key={item.request_id} role="listitem" index={index} onOpen={() => setSelected(item)} eyebrow="Update request" title={`Request #${item.request_id}`}
                    badge={<StatusBadge status={item.status} />}
                    fields={[{ label: 'Requested on', value: formatDate(item.requested_at) }, { label: 'Changes', value: fieldNames(item).join(', ') }, ...(reasonOf(item) ? [{ label: 'Reason', value: reasonOf(item) }] : [])]} />
                ))}
              </div>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full min-w-[760px] border-collapse border-t border-[#dce5ef] text-left">
                  <thead className="bg-[#f7fafd] text-[9px] font-extrabold uppercase tracking-[0.04em] text-[#5b708c]">
                    <tr>
                      <th className="px-5 py-2">Request</th>
                      <th className="px-4 py-2">Requested on</th>
                      <th className="px-4 py-2">Changes</th>
                      <th className="px-4 py-2">Status</th>
                      <th className="px-5 py-2 text-right">Details</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-[#f4f8fc]">
                    {visible.map((item) => {
                      return (
                        <tr key={item.request_id} className="cursor-pointer transition hover:bg-[#e8f1fc]/35" onClick={() => setSelected(item)}>
                          <td className="px-5 py-2 text-xs font-extrabold text-[#243e58]">#{item.request_id}</td>
                          <td className="whitespace-nowrap px-4 py-2 text-xs text-[#243e58]">{formatDate(item.requested_at)}</td>
                          <td className="max-w-md truncate px-4 py-2 text-xs text-[#243e58]">{fieldNames(item).join(', ')}</td>
                          <td className="px-4 py-2">
                            <StatusBadge status={item.status} />
                            {reasonOf(item) && <p className="mt-1 max-w-[16rem] truncate text-[11px] text-[#5b708c]" title={reasonOf(item)}>Reason: {reasonOf(item)}</p>}
                          </td>
                          <td className="px-5 py-2 text-right text-[#1769e8]"><ChevronRight size={16} className="ml-auto" /></td>
                        </tr>
                      )
                    })}
                  </tbody>
                </table>
              </div>
            )}

            {!loading && !error && matching.length > 0 && (
              <div className="flex flex-wrap items-center justify-between gap-3 border-t border-[#dce5ef] bg-[#fafcfe] px-4 py-2 text-xs text-[#3d5068] sm:px-5">
                <span>Showing {rangeStart}–{rangeEnd} of {matching.length} request{matching.length === 1 ? '' : 's'}</span>
                <div className="flex items-center gap-1.5">
                  {[
                    [ChevronsLeft, 'First page', () => setPage(0), currentPage === 0],
                    [ChevronLeft, 'Previous page', () => setPage(currentPage - 1), currentPage === 0],
                  ].map(([Icon, label, onClick, disabled]) => (
                    <button key={label} type="button" aria-label={label} title={label} onClick={onClick} disabled={disabled} className="grid size-10 place-items-center rounded-md border border-[#c5d5e5] bg-white text-[#5b708c] sm:size-7 transition hover:border-[#1769e8] hover:text-[#1769e8] disabled:cursor-not-allowed disabled:opacity-40 disabled:hover:border-[#c5d5e5] disabled:hover:text-[#5b708c]"><Icon size={14} /></button>
                  ))}
                  {pageNumbers.map((number) => (
                    <button
                      key={number}
                      type="button"
                      onClick={() => setPage(number)}
                      aria-current={number === currentPage ? 'page' : undefined}
                      className={`grid size-10 place-items-center rounded-md border text-xs font-bold transition sm:size-7 ${number === currentPage ? 'border-[#1769e8] bg-[#1769e8] text-white' : 'border-[#c5d5e5] bg-white text-[#3d5068] hover:border-[#1769e8] hover:text-[#1769e8]'}`}
                    >
                      {number + 1}
                    </button>
                  ))}
                  {[
                    [ChevronRight, 'Next Page', () => setPage(currentPage + 1), currentPage >= pageCount - 1],
                    [ChevronsRight, 'Last Page', () => setPage(pageCount - 1), currentPage >= pageCount - 1],
                  ].map(([Icon, label, onClick, disabled]) => (
                    <button key={label} type="button" aria-label={label} title={label} onClick={onClick} disabled={disabled} className="grid size-10 place-items-center rounded-md border border-[#c5d5e5] bg-white text-[#5b708c] sm:size-7 transition hover:border-[#1769e8] hover:text-[#1769e8] disabled:cursor-not-allowed disabled:opacity-40 disabled:hover:border-[#c5d5e5] disabled:hover:text-[#5b708c]"><Icon size={14} /></button>
                  ))}
                </div>
                <label className="flex items-center gap-2">
                  Rows
                  <select value={rowsPerPage} onChange={(event) => { setRowsPerPage(Number(event.target.value)); setPage(0) }} className="h-10 rounded-md border border-[#c5d5e5] bg-white px-2 text-xs sm:h-7 text-[#3d5068] outline-none transition focus:border-[#1769e8]">
                    {PAGE_SIZES.map((size) => <option key={size} value={size}>{size}</option>)}
                  </select>
                </label>
              </div>
            )}
          </section>

          <section className="shrink-0 rounded-[10px] border border-[#dce5ef] bg-white px-4 py-3 shadow-[0_1px_3px_rgb(16_42_76/0.04)]">
            <h2 className="text-[13px] font-extrabold text-[#243e58]">How Updating Your Details Works</h2>
            <div className="mt-2 grid gap-2 md:grid-cols-3">
              {HOW_IT_WORKS.map(({ icon: Icon, title, text }, index) => (
                <div key={title} className="flex items-start gap-2.5 rounded-lg border border-[#dce5ef] bg-[#fafcfe] px-2.5 py-2">
                  <span className="grid size-7 shrink-0 place-items-center rounded-md bg-[#f4f8fc] text-[#1769e8]"><Icon size={14} /></span>
                  <div>
                    <p className="text-xs font-bold text-[#243e58]">{index + 1}. {title}</p>
                    <p className="text-[11.5px] leading-4 text-[#5b708c]">{text}</p>
                  </div>
                </div>
              ))}
            </div>
            <p className="mt-2 text-[11.5px] text-[#5b708c]">You Can Have One Request in Review at a Time. if a Request Is Returned or Rejected, You’ll See the Reason Here and Can Send a New One.</p>
          </section>
        </div>
      </PageContainer>
      <RequestDetail request={selected} onClose={() => setSelected(null)} />
    </AppShell>
  )
}

function StatTile({ icon: Icon, tone, label, value }) {
  return (
    <div className="flex items-center gap-3 rounded-[10px] border border-[#dce5ef] bg-white px-3 py-2 shadow-[0_1px_3px_rgb(16_42_76/0.04)]">
      <span className={`grid size-8 shrink-0 place-items-center rounded-lg ${tone}`}><Icon size={16} /></span>
      <div>
        <p className="text-[10.5px] font-semibold uppercase tracking-[0.03em] text-[#5b708c]">{label}</p>
        <p className="text-lg font-extrabold leading-6 text-[#243e58]">{value}</p>
      </div>
    </div>
  )
}

const formatDateTime = (value) => {
  return parseServerTime(value) ? formatServerDateTime(value) : ''
}

// One entry per stage, with when it happened once it has - so the vendor can see how far the
// request has got and how long each step took.
// LAS's maker verifies ('update requested'), then LAS's checker approves ('sent for approval'). The maker may return the
// request to the customer (returned) or reject it; the checker may approve, reject, or send it back to the maker.
function timelineSteps(request) {
  const status = request.status
  const makerAt = request.maker_actioned_at || ''
  const checkerAt = request.checker_actioned_at || ''
  // A rejection is the checker's when the checker acted last (both are stored as "YYYY-MM-DD HH:MM:SS").
  const checkerRejected = status === 'rejected' && Boolean(checkerAt) && (!makerAt || checkerAt >= makerAt)
  const sent = { title: 'Request Sent', at: request.requested_at, state: 'done' }
  const maker = { title: 'LAS Maker Review', at: '', state: 'pending', note: '' }
  const checker = { title: 'LAS Checker Review', at: '', state: 'pending', note: '' }
  const outcome = { title: 'Approved', at: '', state: 'pending' }
  if (status === 'update requested') Object.assign(maker, { state: 'active', note: 'With the LAS maker' })
  else if (status === 'sent for approval') {
    Object.assign(maker, { state: 'done', at: makerAt })
    Object.assign(checker, { state: 'active', note: request.checker_actor ? `With the LAS Checker (${request.checker_actor})` : 'With the LAS Checker' })
  } else if (status === 'approved') {
    Object.assign(maker, { state: 'done', at: makerAt })
    Object.assign(checker, { state: 'done', at: checkerAt })
    Object.assign(outcome, { state: 'done', at: request.applied_at || checkerAt || request.updated_at })
  } else if (status === 'returned') {
    Object.assign(maker, { state: 'returned', at: makerAt || request.updated_at, note: 'Returned to You' })
    Object.assign(outcome, { title: 'Returned' })
  } else if (status === 'rejected') {
    if (checkerRejected) {
      Object.assign(maker, { state: 'done', at: makerAt })
      Object.assign(checker, { state: 'failed', at: checkerAt })
    } else {
      Object.assign(maker, { state: 'failed', at: makerAt || request.updated_at })
    }
    Object.assign(outcome, { title: 'Rejected', state: 'failed', at: (checkerRejected ? checkerAt : makerAt) || request.updated_at })
  }
  return [sent, maker, checker, outcome]
}

// A light stepper: one dot per stage joined by a line, with the stage name and date underneath.
function StatusTimeline({ request }) {
  const steps = timelineSteps(request)
  return (
    <ol className="flex items-start">
      {steps.map((step, index) => {
        const dot = {
          done: 'bg-emerald-500 text-white',
          active: 'bg-[#1769e8] text-white ring-4 ring-[#1769e8]/15',
          failed: 'bg-red-500 text-white',
          returned: 'bg-orange-500 text-white',
          pending: 'border border-[#c5d5e5] bg-white text-[#9aaabd]',
        }[step.state]
        return (
          <li key={step.title} data-state={step.state} className="relative flex flex-1 flex-col items-center text-center">
            {index > 0 && <span className={`absolute right-1/2 top-3.5 h-0.5 w-full -translate-y-1/2 ${steps[index - 1].state === 'done' ? 'bg-emerald-400' : 'bg-[#dce5ef]'}`} aria-hidden="true" />}
            <span className={`relative z-10 grid size-7 place-items-center rounded-full text-xs font-bold ${dot}`}>
              {step.state === 'done' ? <Check size={14} /> : step.state === 'failed' ? <X size={14} /> : step.state === 'returned' ? <Undo2 size={13} /> : step.state === 'active' ? <Clock size={13} /> : index + 1}
            </span>
            <p className={`mt-2 text-xs font-bold ${step.state === 'pending' ? 'text-[#8a94a6]' : 'text-[#243e58]'}`}>{step.title}</p>
            <p className="mt-0.5 text-[11px] text-[#5b708c]">
              {step.state === 'active' ? step.note || 'Being reviewed' : step.state === 'pending' ? 'Not yet' : [step.note, formatDateTime(step.at)].filter(Boolean).join(' · ')}
            </p>
          </li>
        )
      })}
    </ol>
  )
}

function RequestDetail({ request, onClose }) {
  useEffect(() => {
    if (!request) return undefined
    const onKey = (event) => { if (event.key === 'Escape') onClose() }
    document.addEventListener('keydown', onKey)
    return () => document.removeEventListener('keydown', onKey)
  }, [request, onClose])

  if (!request) return null
  const rejected = request.status === 'rejected'
  const returned = request.status === 'returned'
  const fields = request.changed_fields
  const show = (value) => (value === null || value === undefined || value === '' ? '' : String(value))

  return (
    <div className="fixed inset-0 z-[1000] flex items-center justify-center bg-slate-950/50 p-2 sm:p-4" role="presentation" onMouseDown={(event) => event.target === event.currentTarget && onClose()}>
      <section className="flex max-h-[calc(100dvh-2rem)] w-full max-w-2xl flex-col overflow-hidden rounded-xl bg-white shadow-2xl" role="dialog" aria-modal="true" aria-label="Update Request Details">
        <header className="flex shrink-0 items-start justify-between gap-3 border-b-2 border-[#3f8fe0] bg-[#e8f1fc] px-4 py-4">
          <div className="min-w-0">
            <h2 className="text-[17px] font-bold text-[#243e58]">Update request #{request.request_id}</h2>
            <div className="mt-2 flex flex-wrap items-center gap-x-3 gap-y-1.5">
              <StatusBadge status={request.status} />
              <span className="text-xs text-[#5b708c]">Requested on {formatDate(request.requested_at)}</span>
            </div>
          </div>
          <button type="button" onClick={onClose} aria-label="Close" className="grid size-8 shrink-0 place-items-center rounded-full bg-white/80 text-[#5b708c] transition hover:bg-white hover:text-[#243e58]"><X size={18} /></button>
        </header>

        <div className="min-h-0 flex-1 overflow-y-auto px-4 py-4">
          <StatusTimeline request={request} />
          <p className="mt-4 text-center text-xs text-[#5b708c]">{statusMessage(request)}</p>

          {rejected && request.rejection_reason && (
            <div role="alert" className="mt-4 flex items-start gap-2 rounded-lg border border-red-200 bg-red-50 px-3 py-2.5 text-xs text-red-800"><AlertCircle size={15} className="mt-0.5 shrink-0" /><p><span className="font-bold">Reason:</span> {request.rejection_reason}</p></div>
          )}
          {returned && request.rejection_reason && (
            <div role="alert" className="mt-4 flex items-start gap-2 rounded-lg border border-orange-200 bg-orange-50 px-3 py-2.5 text-xs text-orange-900"><Undo2 size={15} className="mt-0.5 shrink-0" /><p><span className="font-bold">Reviewer’s reason:</span> {request.rejection_reason}</p></div>
          )}

          <h3 className="mb-3 mt-7 text-[11px] font-bold uppercase tracking-[0.05em] text-[#5b708c]">
            What is changing <span className="ml-1 font-semibold normal-case tracking-normal text-[#8a94a6]">({fields.length} field{fields.length === 1 ? '' : 's'})</span>
          </h3>
          <div className="overflow-hidden rounded-[10px] border border-[#dce5ef]">
            <div className="grid grid-cols-[1fr_1fr] gap-3 bg-[#f7fafd] px-5 py-2.5 text-[11px] font-bold uppercase tracking-[0.05em] sm:grid-cols-[1fr_1fr_1fr]">
              <span className="hidden text-[#5b708c] sm:block">Field</span>
              <span className="text-[#5b708c]">Current</span>
              <span className="text-[#1769e8]">Requested</span>
            </div>
            {fields.map((field) => (
              <div key={field} className="grid grid-cols-[1fr_1fr] gap-x-4 gap-y-1 border-t border-[#f4f8fc] px-5 py-3.5 sm:grid-cols-[1fr_1fr_1fr] sm:items-center">
                <p className="col-span-2 text-xs font-semibold text-[#243e58] sm:col-span-1 sm:text-[13px]">{FIELD_LABELS[field] || field}</p>
                <p className="break-words text-[13px] text-[#5b708c]">{show(request.old_values?.[field]) || '—'}</p>
                <p className="break-words text-[13px] font-bold text-[#243e58]">{show(request.new_values?.[field]) || '—'}</p>
              </div>
            ))}
          </div>
        </div>
      </section>
    </div>
  )
}
