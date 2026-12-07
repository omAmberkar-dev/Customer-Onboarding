import { useCallback, useEffect, useRef, useState } from 'react'
import { Link, useNavigate, useSearchParams } from 'react-router-dom'
import { AlertCircle, ArrowRight, CheckCheck, ChevronDown, Download, Eye, Paperclip, RefreshCw } from 'lucide-react'
import AppShell from '../components/layout/AppShell'
import { Illustration } from '../components/common/Illustration'
import PageContainer from '../components/layout/PageContainer'
import Button from '../components/common/Button'
import Loader from '../components/common/Loader'
import SafeHtml from '../components/common/SafeHtml'
import EmailFrame from '../components/common/EmailFrame'
import LoanDocumentDialog from '../components/loans/LoanDocumentDialog'
import DocumentButtons from '../components/loans/DocumentButtons'
import { Drawer } from '../components/finance/FinanceUi'
import usePhoneLayout from '../hooks/usePhoneLayout'
import { typeKeyOf, typeMeta } from '../components/layout/notificationTypes'
import {
  NOTIFICATION_CENTER_ARRIVED_EVENT, downloadLoanDocument, downloadNotificationFile, fetchNotificationFileUrl, getNotificationCenter,
  getNotificationCenterItem, markNotificationCenterRead, markNotificationsRead,
} from '../api/vendorApi'
import { DOCUMENTS } from '../utils/loans'
import { SUBSECTIONS, isDocument, isReadableNotice, markUnifiedRead, mergeNotifications, subsectionLabel, unreadOf, workflowLabel } from '../utils/notifications'
import { formatServerDateTime } from '../utils/serverTime'
import { SkeletonLines, SkeletonList, SkeletonRegion } from '../components/common/Skeleton'

const card = 'rounded-[10px] border border-[#dce5ef] bg-white shadow-[0_1px_3px_rgb(16_42_76/0.04)]'

const SOURCES = { communications: 'Messages From LAS (Memos, Invoices, Receipts and Emails)', agreements: 'Agreement Updates', refund_requests: 'Your Refund Requests', closure_requests: 'Your Loan Closure Requests' }
const PAGES = { '/application-status': 'your application', '/repayments': 'Repayments', '/update-requests': 'Change Requests', '/loans': 'Application & Sanction', '/payments': 'Receipts', '/invoices': 'Invoices', '/drawdowns': 'Loans & Drawdown', '/home': 'your dashboard', '/agreements': 'Agreements', '/agreement': 'your agreement', '/refunds': 'Refunds', '/loan-closure': 'Loan Closure' }

// The "Open" link and the details arrow at the end of each row are hidden for now (2026-11-24). A row's title still opens its record, and a
// document's View and Download buttons stay. Build with VITE_NC_ROW_LINKS=true to bring both back, on the table and on the phone cards.
const showRowLinks = () => import.meta.env.VITE_NC_ROW_LINKS === 'true'

// What a row is, as a small label (a Notification Center message's kind, or the bell item's workflow): a label, not a category to filter by.
const TypeChip = ({ n }) => {
  if (n.source === 'bell') return <span className="inline-flex shrink-0 items-center rounded bg-slate-100 px-1.5 text-[11px] font-bold leading-5 text-slate-700">{workflowLabel(n.workflow)}</span>
  const t = typeMeta(typeKeyOf(n))
  const Icon = t.icon
  return <span className={`inline-flex shrink-0 items-center gap-1 rounded px-1.5 text-[11px] font-bold leading-5 ${t.tone}`}><Icon size={12} aria-hidden="true" />{t.label}</span>
}

// What the document viewer needs for an item's PDF: a Sanction or Drawdown Memo, or an invoice LAS sent.
const safe = (text) => String(text || '').replace(/\.pdf$/i, '').replace(/[^\w.-]+/g, '_')
function documentOf(item) {
  const doc = item.document
  if (!doc?.kind || !doc?.id) return null
  if (doc.kind === 'sanction') return DOCUMENTS.sanction({ id: doc.id, sanctionNo: item.sanctionNo, requestNo: doc.id })
  if (doc.kind === 'drawdown') return DOCUMENTS.drawdown({ id: doc.id, drawdownNo: item.drawdownNo, requestNo: doc.id })
  const title = doc.kind === 'invoice' ? 'Invoice' : item.attachment || 'Document'
  return { kind: doc.kind, id: doc.id, title, subtitle: item.subject, fileName: `${safe(item.attachment || `${doc.kind}_${doc.id}`)}.pdf` }
}

// An item's content: the email as LAS sent it (sanitised HTML, or plain text), else its summary.
function Content({ item, detail }) {
  if (item.hasBody) {
    if (!detail || detail.loading) return <SkeletonRegion label="Loading the message…"><SkeletonLines lines={4} /></SkeletonRegion>
    if (detail.error) return <p role="alert" className="text-xs font-semibold text-red-700">{detail.error}</p>
    // A whole HTML page as LAS sent it (its own styles, its tables): shown as itself in a locked-down frame, never as markup in the page.
    if (detail.bodyFormat === 'document') return <EmailFrame html={detail.body} title={item.subject || 'Message'} />
    if (detail.bodyFormat === 'html') return <SafeHtml html={detail.body} className="text-[12.5px] leading-5 text-navy-900" />
    if (detail.body) return <p className="whitespace-pre-line break-words text-[12.5px] leading-5 text-navy-900">{detail.body}</p>
  }
  return item.summary ? <p className="whitespace-pre-line break-words text-[12.5px] leading-5 text-navy-900">{item.summary}</p> : null
}

// The PDFs kept with an item: the very copies LAS emailed (notification_center.py), for the document viewer.
const sizeOf = (bytes) => (bytes >= 1024 * 1024 ? `${(bytes / (1024 * 1024)).toFixed(1)} MB` : `${Math.max(1, Math.round((bytes || 0) / 1024))} KB`)
function keptFilesOf(item) {
  return (Array.isArray(item.files) ? item.files : []).map((f) => ({
    key: `${item.id}/files/${f.index}`,
    eyebrow: 'Notification Center',
    title: f.fileName,
    subtitle: item.subject,
    fileName: f.fileName,
    size: f.size,
    load: () => fetchNotificationFileUrl(item.id, f.index),
    download: () => downloadNotificationFile(item.id, f.index, f.fileName),
  }))
}

function Expanded({ item, detail, onView }) {
  const [busy, setBusy] = useState('')
  const [error, setError] = useState('')
  const files = keptFilesOf(item)
  // An item kept with its PDFs opens those; one from before LAS sent them opens its memo or invoice from LAS.
  const doc = files.length ? null : documentOf(item)
  const save = async (key, run) => {
    setBusy(key)
    setError('')
    try { await run() } catch (err) { setError(err?.message || 'Unable to Download the Document.') } finally { setBusy('') }
  }
  const download = () => save('doc', () => downloadLoanDocument(doc.kind, doc.id, doc.fileName))
  const facts = [['Sent to', item.sentTo], ['From', item.source]].filter(([, value]) => value)

  return (
    <div id={`nc-item-${item.id}`} className="border-t border-[#edf0f4] bg-[#fafcfe] px-4 pb-3 pt-2 sm:pl-9">
      <div className="max-h-80 overflow-y-auto pr-1"><Content item={item} detail={detail} /></div>
      {facts.length > 0 && (
        <p className="mt-1.5 flex flex-wrap gap-x-3 text-[11px] text-slate-500">
          {facts.map(([term, value]) => <span key={term}>{term}: <b className="font-semibold text-navy-900">{value}</b></span>)}
        </p>
      )}
      {files.length > 0 && (
        <ul className="mt-2 space-y-1.5" aria-label="Attachments">
          {files.map((f) => (
            <li key={f.key} className="flex flex-wrap items-center gap-2">
              <span className="inline-flex min-w-0 items-center gap-1 text-[11.5px] text-slate-600">
                <Paperclip size={12} aria-hidden="true" /><span className="truncate">{f.fileName}</span><span className="text-slate-400">· {sizeOf(f.size)}</span>
              </span>
              <Button className="min-h-8! px-3! py-1! text-[12px]!" onClick={() => onView(f)} aria-label={`View ${f.fileName}`}><Eye size={14} /> View</Button>
              <Button variant="secondary" className="min-h-8! px-3! py-1! text-[12px]!" onClick={() => save(f.key, f.download)} disabled={busy === f.key} aria-label={`Download ${f.fileName}`}>
                {busy === f.key ? <Loader /> : <Download size={14} />} Download
              </Button>
            </li>
          ))}
        </ul>
      )}
      {(doc || (!files.length && item.attachment) || item.link) && (
        <div className="mt-2 flex flex-wrap items-center gap-2">
          {!files.length && item.attachment && <span className="inline-flex min-w-0 items-center gap-1 text-[11.5px] text-slate-600"><Paperclip size={12} aria-hidden="true" /><span className="truncate">{item.attachment}</span></span>}
          {doc && (
            <>
              <Button className="min-h-8! px-3! py-1! text-[12px]!" onClick={() => onView(doc)} aria-label={`View ${doc.title}`}><Eye size={14} /> View</Button>
              <Button variant="secondary" className="min-h-8! px-3! py-1! text-[12px]!" onClick={download} disabled={busy === 'doc'} aria-label={`Download ${doc.title}`}>{busy === 'doc' ? <Loader /> : <Download size={14} />} Download</Button>
            </>
          )}
          {(doc?.kind === 'invoice' || (files.length > 0 && item.type === 'invoice')) && <span className="rounded bg-slate-100 px-1.5 text-[10.5px] font-semibold leading-4 text-slate-600">View Only</span>}
          {item.link && (
            <Link to={item.link} className="ml-auto inline-flex items-center gap-1 text-[12px] font-semibold text-brand-700 hover:underline">
              Go to {pageOf(item.link)} <ArrowRight size={13} />
            </Link>
          )}
        </div>
      )}
      {error && <p role="alert" className="mt-1.5 text-xs font-semibold text-red-700">{error}</p>}
    </div>
  )
}

// Reads a Limit Monitoring notice (it has no PDF to view): the eye, as a document's View button is.
function ViewNoticeButton({ n, onView, size = 'sm' }) {
  return (
    <button type="button" onClick={() => onView(n)} aria-label={`View notice: ${n.title}`} title="View notice"
      className={`inline-grid place-items-center rounded-lg text-slate-500 hover:bg-[#e8f1fc] hover:text-brand-700 ${size === 'lg' ? 'size-10' : 'size-8'}`}>
      <Eye size={size === 'lg' ? 16 : 15} aria-hidden="true" />
    </button>
  )
}

// The page a link goes to, in words: its path without the record it names.
const pageOf = (link) => PAGES[String(link || '').split('?')[0]] || 'the page'

// The Notification Center: ONE list of every notification sent to the customer, newest first (2026-11-19): LAS's emails (customer
// creation, sanction, drawdown, approvals and other notices) with their content, Sanction and Drawdown Memos, invoices (view and
// download only), receipts, allocations, drawdowns, sanctions, collateral shortfalls and the actions taken against them, and agreement
// events (notification_center.py). There are no category tabs: each row carries a small label of what it is. Opening a row marks it
// read and takes the customer to its own record (item.link: the receipt, the drawdown, the invoice, the sanction's collateral); the
// arrow at the row's end shows its content and PDFs in place instead. A new one arrives at the top by itself (the header icon).
// One document or notice as a card on a phone: the same name, actions and details as its table row.
function NotificationCard({ n, index, open, detail, onFollow, onToggle, onView, onNotice }) {
  const rowLinks = showRowLinks()
  const item = n.raw
  const hasMore = item.hasBody || item.files?.length > 0 || item.document || item.attachment || item.summary
  const refs = [['Application', item.applicationRef], ['Sanction', item.sanctionNo], ['Drawdown', item.drawdownNo], ['Reference', item.document?.id]].filter(([, value]) => value)
  return (
    <article data-testid="nc-item" role="listitem" style={{ '--card-index': index }} className={`mobile-record-card overflow-hidden rounded-lg border shadow-[0_1px_2px_rgb(11_55_104/0.05)] ${n.read ? 'border-[#dce5ef] bg-white' : 'border-[#b7d4f5] bg-[#f7fafd]'}`}>
      <div className="p-3">
        <div className="flex items-center justify-between gap-2">
          <span className="flex min-w-0 items-center gap-2">
            <i className={`block size-2 shrink-0 rounded-full ${n.read ? 'bg-transparent' : 'bg-brand-600'}`} aria-hidden="true" />
            <TypeChip n={n} />
          </span>
          <time dateTime={n.when || undefined} className="shrink-0 text-[11px] text-slate-600">{formatServerDateTime(n.when)}</time>
        </div>
        <button type="button" onClick={() => onFollow(n)} aria-label={`${n.title}${n.read ? '' : ' (unread)'}${isReadableNotice(n) ? '. Read the notice' : n.link ? `. Open ${pageOf(n.link)}` : ''}`} className="mt-1.5 block min-h-10 w-full text-left focus-visible:outline-none">
          <b className={`block break-words text-[13px] leading-5 text-navy-900 ${n.read ? 'font-semibold' : 'font-extrabold'}`}>{n.title}{!n.read && <span className="sr-only"> (unread)</span>}{(item.document || item.attachment || item.files?.length > 0) && <Paperclip size={12} className="ml-1 inline text-slate-400" aria-label="Has an Attachment" />}</b>
          {!open && n.text && <small className="mt-0.5 line-clamp-2 block text-[11.5px] font-normal text-slate-500">{n.text}</small>}
        </button>
        {refs.length > 0 && (
          <dl className="mt-2 grid grid-cols-3 gap-x-3 border-t border-[#edf2f7] pt-2 text-xs">
            {refs.map(([term, value]) => <div key={term} className="min-w-0"><dt className="text-[10px] font-bold uppercase tracking-[0.04em] text-slate-500">{term}</dt><dd className="mt-0.5 break-words font-semibold text-navy-900">{value}</dd></div>)}
          </dl>
        )}
        <div className="mt-2 flex flex-wrap items-center justify-end gap-1.5 border-t border-[#edf2f7] pt-2">
          <DocumentButtons doc={keptFilesOf(item)[0] || documentOf(item)} onView={onView} />
          {isReadableNotice(n) && !(keptFilesOf(item)[0] || documentOf(item)) && <ViewNoticeButton n={n} onView={onNotice} size="lg" />}
          {rowLinks && n.link && <button type="button" onClick={() => onFollow(n)} className="inline-flex min-h-10 items-center gap-1 rounded-lg px-3 text-[12px] font-semibold text-brand-700 hover:bg-[#e8f1fc]">Open <ArrowRight size={13} aria-hidden="true" /><span className="sr-only"> {pageOf(n.link)}</span></button>}
          {rowLinks && hasMore && (
            <button type="button" onClick={() => onToggle(n)} aria-expanded={open} aria-controls={open ? `nc-item-${n.id}` : undefined} aria-label={`${open ? 'Hide' : 'Show'} details of ${n.title}`}
              className="inline-grid size-10 place-items-center rounded-lg text-slate-500 hover:bg-[#e8f1fc] hover:text-brand-700">
              <ChevronDown size={16} className={`transition ${open ? 'rotate-180' : ''}`} aria-hidden="true" />
            </button>
          )}
        </div>
      </div>
      {open && <div className="border-t border-[#edf2f7]"><Expanded item={item} detail={detail} onView={onView} /></div>}
    </article>
  )
}

export default function NotificationCenterPage() {
  const rowLinks = showRowLinks()
  const phone = usePhoneLayout()
  const navigate = useNavigate()
  const [unreadOnly, setUnreadOnly] = useState(false)
  // A link can name the subsection and a notice to read (/notifications?tab=limit&notice=comm-9: the bell's Limit Monitoring items).
  const [params] = useSearchParams()
  const noticeParam = params.get('notice') || ''
  // The subsection shown: 'all', or one of the nine (utils/notifications.js SUBSECTIONS). All of them live on this one page.
  const [tab, setTab] = useState(() => (SUBSECTIONS.some(([key]) => key === params.get('tab')) ? params.get('tab') : 'all'))
  const [noticeId, setNoticeId] = useState(null) // the Limit Monitoring notice open for reading
  const [autoOpened, setAutoOpened] = useState('')
  const [data, setData] = useState(null) // { center, bell, centerUnread, readState, unavailable }
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [markError, setMarkError] = useState('')
  const [openId, setOpenId] = useState(null)
  const [details, setDetails] = useState({})
  const [viewing, setViewing] = useState(null)
  const closeViewer = useCallback(() => setViewing(null), [])

  const load = useCallback(() => {
    let ignore = false
    setLoading(true)
    setError('')
    getNotificationCenter()
      .then((center) => {
        if (ignore) return
        setData({
          center: Array.isArray(center?.items) ? center.items : [],
          readState: center?.readState !== false,
          unavailable: Array.isArray(center?.unavailable) ? center.unavailable : [],
        })
      })
      .catch((err) => { if (!ignore) setError(err?.message || 'Your Notifications Can’t Be Loaded Right Now. Please Try Again.') })
      .finally(() => { if (!ignore) setLoading(false) })
    return () => { ignore = true }
  }, [])
  useEffect(() => load(), [load])
  // A message LAS sent while this page is open (the header icon saw it): shown at the top at once, no Refresh needed.
  useEffect(() => {
    window.addEventListener(NOTIFICATION_CENTER_ARRIVED_EVENT, load)
    return () => window.removeEventListener(NOTIFICATION_CENTER_ARRIVED_EVENT, load)
  }, [load])

  // The Notification Center holds documents only (2026-11-19): memos, invoices and receipts, and anything that came with a PDF.
  // Messages with no document (a drawdown raised, a due date, an application stage) are the bell's, not listed here.
  const all = data ? mergeNotifications(data.center.filter(isDocument), []) : []
  const unread = unreadOf(all)
  const inTab = tab === 'all' ? all : all.filter((n) => n.category === tab)
  const items = unreadOnly ? inTab.filter((n) => !n.read) : inTab
  const countOf = (key) => (key === 'all' ? all : all.filter((n) => n.category === key)).length
  const unreadIn = (key) => unreadOf(key === 'all' ? all : all.filter((n) => n.category === key))

  // Marks items read here at once, then saves it (each on the side that holds it); when saving fails, says so and reloads.
  const markRead = (ids) => {
    setMarkError('')
    setData((d) => d && ({
      ...d,
      center: d.center.map((i) => (ids === 'all' || ids.includes(i.id) ? { ...i, read: true } : i)),
    }))
    // 'All' means the documents listed here: the messages that are the bell's keep their own read marks.
    markUnifiedRead(all, ids === 'all' ? all.map((n) => n.id) : ids, { markNotificationCenterRead, markNotificationsRead }).catch((err) => {
      setMarkError(err?.message || 'Your Notifications Can’t Be Marked as Read Right Now.')
      load()
    })
  }
  const loadDetail = (item) => {
    setDetails((d) => ({ ...d, [item.id]: { loading: true } }))
    getNotificationCenterItem(item.id)
      .then((body) => setDetails((d) => ({ ...d, [item.id]: { body: body?.body || '', bodyFormat: body?.bodyFormat || 'text' } })))
      .catch((err) => setDetails((d) => ({ ...d, [item.id]: { error: err?.message || 'This Message Can’t Be Loaded Right Now. Please Try Again.' } })))
  }
  // The arrow: a message's content and PDFs in place (marks it read, as opening it does).
  const toggle = (n) => {
    const item = n.raw
    if (openId === n.id) { setOpenId(null); return }
    setOpenId(n.id)
    if (!n.read && data?.readState) markRead([n.id])
    if (n.source === 'center' && item.hasBody && (!details[n.id] || details[n.id].error)) loadDetail(item)
  }
  // A Limit Monitoring notice, read in place: the notice as LAS sent it (the email's own content), with a way on to the sanction's collateral.
  const viewNotice = (n) => {
    setNoticeId(n.id)
    if (!n.read && data?.readState) markRead([n.id])
    if (n.raw.hasBody && (!details[n.id] || details[n.id].error)) loadDetail(n.raw)
  }
  const closeNotice = useCallback(() => setNoticeId(null), [])
  const notice = noticeId ? all.find((n) => n.id === noticeId) : null
  // A link naming a notice (the bell's) opens it once, when the list is loaded.
  const wantedNotice = noticeParam && data ? all.find((n) => n.id === noticeParam) : null
  const latest = useRef({})
  latest.current = { wantedNotice, viewNotice }
  const wantedId = wantedNotice?.id || ''
  useEffect(() => {
    if (!wantedId || autoOpened === wantedId) return
    setAutoOpened(wantedId)
    latest.current.viewNotice(latest.current.wantedNotice)
  }, [wantedId, autoOpened])
  // The row: marks it read and goes to its own record (a Limit Monitoring notice has none: it opens to be read).
  const follow = (n) => {
    if (isReadableNotice(n)) { viewNotice(n); return }
    if (!n.read && data?.readState) markRead([n.id])
    if (n.link) navigate(n.link)
    else if (n.source === 'center') toggle(n)
  }

  // A subsection in the left sidebar (md and up: one row each, a bar on the left edge marks the open one), or in a scrolling strip above the
  // list on a phone. The open one is tinted blue with blue text; its count sits on the right in a pill, as the reference screen's sidebar does.
  const chip = (active) => `flex min-h-10 w-auto shrink-0 items-center gap-2 whitespace-nowrap rounded-lg border-l-0 px-3 py-2 text-left text-[13px] transition md:w-full md:shrink md:whitespace-normal md:border-l-[3px] ${active ? 'border-[#1769e8] bg-[#e8f1fc] font-bold text-[#1769e8]' : 'border-transparent font-medium text-[#5b708c] hover:bg-[#f3f7fc] hover:text-[#1769e8]'}`
  const count = (active, n) => <span className={`ml-auto grid min-w-6 place-items-center rounded-full px-1.5 text-[11px] font-semibold leading-5 ${active ? 'bg-white text-[#1769e8]' : 'bg-[#eef2f7] text-[#5b708c]'}`}>{n}</span>

  return (
    <AppShell
      breadcrumb="Notification Center"
      actions={(
        <>
          {data?.readState && unread > 0 && (
            <Button variant="secondary" className="min-h-8! px-3! text-[12.5px]!" onClick={() => markRead('all')}><CheckCheck size={16} /> Mark all read</Button>
          )}
          <Button variant="secondary" className="min-h-8! px-3! text-[12.5px]!" onClick={load} disabled={loading}>{loading ? <Loader /> : <RefreshCw size={16} />} Refresh</Button>
        </>
      )}
    >
      <PageContainer className="pb-4">
        {/* The sections of this one screen: a left sidebar from tablet width up (md), a scrolling strip above the list on a phone. The list takes
            the rest of the width. A document is in exactly one subsection, and All shows every notification. */}
        <div className="grid gap-3 md:grid-cols-[14.5rem_minmax(0,1fr)] md:items-start lg:grid-cols-[16rem_minmax(0,1fr)]">
          <div role="group" aria-label="Subsections" className={`${card} flex gap-1 overflow-x-auto p-1.5 md:flex-col md:overflow-visible md:p-2`}>
            {[['all', 'All'], ...SUBSECTIONS].map(([key, label]) => (
              <button key={key} type="button" aria-pressed={tab === key} onClick={() => { setTab(key); setOpenId(null) }} className={chip(tab === key)}>
                {label}{data && count(tab === key, countOf(key))}
                {data && unreadIn(key) > 0 && <span className="grid min-w-4 place-items-center rounded-full bg-red-600 px-1 text-[9.5px] font-bold leading-4 text-white"><span className="sr-only">Unread: </span>{unreadIn(key)}</span>}
              </button>
            ))}
            {/* A filter on the open section, not a section: set apart under the list. */}
            <div className="flex shrink-0 md:mt-1 md:border-t md:border-[#edf2f7] md:pt-2">
              <button type="button" aria-pressed={unreadOnly} onClick={() => setUnreadOnly((v) => !v)} className={chip(unreadOnly)}>
                Unread Only{data && count(unreadOnly, unread)}
              </button>
            </div>
          </div>

          <div className="grid min-w-0 content-start gap-2">
            {data?.unavailable.length > 0 && (
              <p role="status" className="rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-xs text-amber-900">
                {data.unavailable.map((s) => SOURCES[s] || s).join(' and ')} can’t be loaded right now, so some items may be missing.
              </p>
            )}
            {markError && <p role="alert" className="text-xs font-semibold text-red-700">{markError}</p>}

            <section className={`${card} overflow-hidden`} aria-label="Notifications">
              {loading && !data ? (
                <SkeletonRegion label="Loading your notifications…"><SkeletonList rows={5} bare /></SkeletonRegion>
              ) : error && !data ? (
                <div className="px-4 py-5 text-center">
                  <p role="alert" className="flex items-center justify-center gap-1.5 text-sm font-semibold text-red-700"><AlertCircle size={16} /> {error}</p>
                  <Button variant="secondary" className="mt-3 min-h-8! text-[12.5px]!" onClick={load}><RefreshCw size={15} /> Try again</Button>
                </div>
              ) : items.length === 0 ? (
                <div className="flex flex-col items-center gap-1.5 px-4 py-4 text-center">
                  <Illustration name="empty" size={110} />
                  <p className="text-sm font-bold text-[#243e58]">{unreadOnly ? 'Nothing unread' : tab === 'all' ? 'No notifications yet' : `No ${subsectionLabel(tab)} notifications yet`}</p>
                  <p className="max-w-md text-xs text-slate-500">{unreadOnly ? 'Turn off Unread Only to see everything sent to you.' : 'Memos, invoices, receipts and other updates sent to you will appear here.'}</p>
                </div>
              ) : (
                <>
                  {error && <p role="alert" className="border-b border-red-100 bg-red-50 px-4 py-2 text-xs font-semibold text-red-700">{error}</p>}
                  {phone ? (
                    <div role="list" aria-label="Documents" className="grid gap-2 p-3">
                      {items.map((n, index) => <NotificationCard key={n.id} n={n} index={index} open={openId === n.id} detail={details[n.id]} onFollow={follow} onToggle={toggle} onView={setViewing} onNotice={viewNotice} />)}
                    </div>
                  ) : (
                  <div className="overflow-x-auto">
                    <table className="nc-table w-full border-collapse text-left text-[12.5px]" aria-label="Documents">
                      <thead>
                        <tr className="border-b border-[#edf2f7] bg-[#f7fafd] text-[10.5px] font-bold uppercase tracking-[0.03em] text-slate-500">
                          <th scope="col" className="w-6 py-2.5 pl-4"><span className="sr-only">Unread</span></th>
                          <th scope="col" className="px-3 py-2.5">Type</th>
                          <th scope="col" className="px-3 py-2.5">Document</th>
                          <th scope="col" className="px-3 py-2.5">Application</th>
                          <th scope="col" className="px-3 py-2.5">Sanction</th>
                          <th scope="col" className="px-3 py-2.5">Drawdown</th>
                          <th scope="col" className="px-3 py-2.5">Date</th>
                          <th scope="col" className="px-3 py-2.5 text-right"><span className="sr-only">Actions</span></th>
                        </tr>
                      </thead>
                      {items.map((n) => {
                        const item = n.raw
                        const open = openId === n.id
                        const hasMore = item.hasBody || item.files?.length > 0 || item.document || item.attachment || item.summary
                        // Every cell is 12.5px (styles/index.css .nc-table): the title, the numbers and the date read at one size.
                        const cell = 'px-3 text-navy-900'
                        return (
                          <tbody key={n.id} data-testid="nc-item" className={`border-b border-[#eef3f8] last:border-0 ${n.read ? '' : 'bg-[#f7fafd]'}`}>
                            <tr className="hover:bg-[#eef5fc]">
                              <td className="pl-4"><i className={`block size-2 rounded-full ${n.read ? 'bg-transparent' : 'bg-brand-600'}`} aria-hidden="true" /></td>
                              <td className={cell}><TypeChip n={n} /></td>
                              <th scope="row" className="min-w-64 max-w-md px-3 text-left font-normal">
                                <button type="button" onClick={() => follow(n)} aria-label={`${n.title}${n.read ? '' : ' (unread)'}${isReadableNotice(n) ? '. Read the notice' : n.link ? `. Open ${pageOf(n.link)}` : ''}`} className="block w-full text-left focus-visible:outline-none">
                                  <b className={`block break-words leading-5 text-navy-900 ${n.read ? 'font-semibold' : 'font-extrabold'}`}>{n.title}{!n.read && <span className="sr-only"> (unread)</span>}{(item.document || item.attachment || item.files?.length > 0) && <Paperclip size={12} className="ml-1 inline text-slate-400" aria-label="Has an Attachment" />}</b>
                                  {!open && n.text && <small className="mt-0.5 block text-[12.5px] font-normal text-slate-500">{n.text}</small>}
                                </button>
                              </th>
                              <td className={cell}>{item.applicationRef || '—'}</td>
                              <td className={cell}>{item.sanctionNo || '—'}</td>
                              <td className={cell}>{item.drawdownNo || '—'}</td>
                              <td className={`${cell} text-slate-600`}><time dateTime={n.when || undefined}>{formatServerDateTime(n.when)}</time></td>
                              <td className="px-3 text-right">
                                <DocumentButtons doc={keptFilesOf(item)[0] || documentOf(item)} onView={setViewing} />
                                {isReadableNotice(n) && !(keptFilesOf(item)[0] || documentOf(item)) && <ViewNoticeButton n={n} onView={viewNotice} />}
                                {rowLinks && n.link && <button type="button" onClick={() => follow(n)} className="inline-flex min-h-8 items-center gap-1 rounded-lg px-2 text-[12px] font-semibold text-brand-700 hover:bg-[#e8f1fc]">Open <ArrowRight size={13} aria-hidden="true" /><span className="sr-only"> {pageOf(n.link)}</span></button>}
                                {rowLinks && hasMore && (
                                  <button type="button" onClick={() => toggle(n)} aria-expanded={open} aria-controls={open ? `nc-item-${n.id}` : undefined} aria-label={`${open ? 'Hide' : 'Show'} details of ${n.title}`}
                                    className="inline-grid size-8 place-items-center rounded-lg align-middle text-slate-500 hover:bg-[#e8f1fc] hover:text-brand-700">
                                    <ChevronDown size={15} className={`transition ${open ? 'rotate-180' : ''}`} aria-hidden="true" />
                                  </button>
                                )}
                              </td>
                            </tr>
                            {open && <tr><td colSpan={8} className="p-0"><Expanded item={item} detail={details[n.id]} onView={setViewing} /></td></tr>}
                          </tbody>
                        )
                      })}
                    </table>
                  </div>
                  )}
                </>
              )}
            </section>
            {data && !data.readState && <p className="px-1 text-[11px] text-slate-500">Read Marks Can’t Be Saved Right Now, So Items May Show as Unread Again.</p>}
          </div>
        </div>
      </PageContainer>
      <LoanDocumentDialog document={viewing} onClose={closeViewer} />
      {notice && (
        <Drawer title={notice.title} titleId="nc-notice-title" wide onClose={closeNotice} status={<TypeChip n={notice} />}>
          <p className="text-xs text-slate-500">
            <time dateTime={notice.when || undefined}>{formatServerDateTime(notice.when)}</time>
            {notice.raw.sanctionNo && <> · Sanction <b className="font-semibold text-navy-900">{notice.raw.sanctionNo}</b></>}
          </p>
          <div className="mt-3 max-h-[60svh] overflow-y-auto"><Content item={notice.raw} detail={details[notice.id]} /></div>
          {notice.link && (
            <div className="mt-3 flex justify-end border-t border-[#edf0f4] pt-3">
              <Link to={notice.link} onClick={closeNotice} className="inline-flex items-center gap-1 text-[12.5px] font-semibold text-brand-700 hover:underline">
                Go to {pageOf(notice.link)} <ArrowRight size={13} aria-hidden="true" />
              </Link>
            </div>
          )}
        </Drawer>
      )}
    </AppShell>
  )
}
