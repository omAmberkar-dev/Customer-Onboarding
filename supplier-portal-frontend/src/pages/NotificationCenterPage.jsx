import { useCallback, useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { AlertCircle, ArrowRight, CheckCheck, ChevronDown, Download, Eye, FileSignature, FileText, Mail, Paperclip, Receipt, RefreshCw } from 'lucide-react'
import AppShell from '../components/layout/AppShell'
import { Illustration } from '../components/common/Illustration'
import PageContainer from '../components/layout/PageContainer'
import Button from '../components/common/Button'
import Loader from '../components/common/Loader'
import SafeHtml from '../components/common/SafeHtml'
import LoanDocumentDialog from '../components/loans/LoanDocumentDialog'
import {
  NOTIFICATION_CENTER_ARRIVED_EVENT, downloadLoanDocument, downloadNotificationFile, fetchNotificationFileUrl, getNotificationCenter,
  getNotificationCenterItem, markNotificationCenterRead,
} from '../api/vendorApi'
import { DOCUMENTS } from '../utils/loans'
import { formatServerDateTime } from '../utils/serverTime'

const card = 'rounded-[10px] border border-[#e6ebf2] bg-white shadow-[0_1px_2px_rgb(11_55_104/0.06),0_2px_6px_rgb(11_55_104/0.05)]'

const TYPES = {
  email: { label: 'Email', plural: 'Emails', icon: Mail, tone: 'bg-slate-100 text-slate-700' },
  memo: { label: 'Memo', plural: 'Memos', icon: FileText, tone: 'bg-[#eaf3ff] text-brand-700' },
  invoice: { label: 'Invoice', plural: 'Invoices', icon: Receipt, tone: 'bg-violet-50 text-violet-700' },
  agreement: { label: 'Agreement', plural: 'Agreements', icon: FileSignature, tone: 'bg-emerald-50 text-emerald-700' },
}
const FILTERS = [['all', 'All'], ...Object.entries(TYPES).map(([key, t]) => [key, t.plural])]
const SOURCES = { communications: 'Messages From LAS (Memos, Invoices and Emails)', agreements: 'Agreement Updates' }
const PAGES = { '/loans': 'Loans & Sanctions', '/agreements': 'Agreements', '/agreement': 'your agreement' }

const TypeChip = ({ type }) => {
  const t = TYPES[type] || { label: type, icon: Mail, tone: 'bg-slate-100 text-slate-700' }
  const Icon = t.icon
  return <span className={`inline-flex shrink-0 items-center gap-1 rounded px-1.5 text-[10px] font-bold leading-4 ${t.tone}`}><Icon size={11} aria-hidden="true" />{t.label}</span>
}

// The application, sanction and drawdown an item is about.
function references(item) {
  return [['Application', item.applicationRef], ['Sanction', item.sanctionNo], ['Drawdown', item.drawdownNo]].filter(([, value]) => value)
}
const RefChip = ({ label, value }) => (
  <span className="inline-flex shrink-0 items-center gap-1 rounded border border-[#e3e8ef] bg-[#f7fafd] px-1.5 text-[10.5px] leading-4 text-slate-600">
    <span className="text-slate-400">{label}</span><b className="font-semibold text-navy-900">{value}</b>
  </span>
)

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
    if (!detail || detail.loading) return <p role="status" className="flex items-center gap-2 text-xs text-slate-500"><Loader /> Loading the message…</p>
    if (detail.error) return <p role="alert" className="text-xs font-semibold text-red-700">{detail.error}</p>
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
    <div id={`nc-item-${item.id}`} className="border-t border-[#edf0f4] bg-[#fafcfe] px-4 pb-3 pl-9 pt-2">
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
              Go to {PAGES[item.link] || 'the page'} <ArrowRight size={13} />
            </Link>
          )}
        </div>
      )}
      {error && <p role="alert" className="mt-1.5 text-xs font-semibold text-red-700">{error}</p>}
    </div>
  )
}

// The Notification Center: every communication sent to the customer in one place: LAS's emails (customer creation,
// sanction, drawdown, approvals and other notices) with their content, Sanction and Drawdown Memos, invoices (view and
// download only), and agreement events (notification_center.py). Opening an item marks it read and expands it in place.
export default function NotificationCenterPage() {
  const [filter, setFilter] = useState('all')
  const [unreadOnly, setUnreadOnly] = useState(false)
  const [data, setData] = useState(null)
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
    getNotificationCenter({ type: filter === 'all' ? '' : filter, unread: unreadOnly })
      .then((body) => {
        if (ignore) return
        setData({
          items: Array.isArray(body?.items) ? body.items : [],
          unread: Number(body?.unread) || 0,
          counts: body?.counts || {},
          readState: body?.readState !== false,
          unavailable: Array.isArray(body?.unavailable) ? body.unavailable : [],
        })
      })
      .catch((err) => { if (!ignore) setError(err?.message || 'Your Notifications Can’t Be Loaded Right Now. Please Try Again.') })
      .finally(() => { if (!ignore) setLoading(false) })
    return () => { ignore = true }
  }, [filter, unreadOnly])
  useEffect(() => load(), [load])
  // A message LAS sent while this page is open (the header icon saw it): shown at once, no Refresh needed.
  useEffect(() => {
    window.addEventListener(NOTIFICATION_CENTER_ARRIVED_EVENT, load)
    return () => window.removeEventListener(NOTIFICATION_CENTER_ARRIVED_EVENT, load)
  }, [load])

  // Marks items read here at once, then saves it; when saving fails, says so and reloads what the server holds.
  const markRead = (ids) => {
    setMarkError('')
    setData((d) => {
      if (!d) return d
      const items = d.items.map((i) => (ids === 'all' || ids.includes(i.id) ? { ...i, read: true } : i))
      const newlyRead = ids === 'all' ? d.unread : d.items.filter((i) => ids.includes(i.id) && !i.read).length
      return { ...d, items, unread: Math.max(0, d.unread - newlyRead) }
    })
    markNotificationCenterRead(ids).catch((err) => {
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
  const toggle = (item) => {
    if (openId === item.id) { setOpenId(null); return }
    setOpenId(item.id)
    if (!item.read && data?.readState) markRead([item.id])
    if (item.hasBody && (!details[item.id] || details[item.id].error)) loadDetail(item)
  }

  const counts = data?.counts || {}
  const total = Object.values(counts).reduce((sum, n) => sum + (Number(n) || 0), 0)
  const items = data?.items || []
  const chip = (active) => `inline-flex min-h-8 items-center gap-1.5 rounded-full border px-3 text-xs transition ${active ? 'border-[#1265c8] bg-[#1265c8] font-bold text-white' : 'border-[#c5d5e5] bg-white font-medium text-[#637690] hover:border-[#1265c8] hover:text-[#1265c8]'}`
  const count = (active, n) => <span className={active ? 'text-white/85' : 'text-[#8a94a6]'}>{n}</span>

  return (
    <AppShell breadcrumb="Notification Center">
      <PageContainer className="pb-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="min-w-0">
            <h1 className="text-base font-extrabold text-[#22354c]">Notification Center</h1>
            <p className="text-xs text-[#637690]">Every Email, Memo, Invoice and Agreement Update Sent to You, in One Place.</p>
          </div>
          <div className="flex items-center gap-2">
            {data?.readState && data.unread > 0 && (
              <Button variant="secondary" className="min-h-8! px-3! text-[12.5px]!" onClick={() => markRead('all')}><CheckCheck size={16} /> Mark all read</Button>
            )}
            <Button variant="secondary" className="min-h-8! px-3! text-[12.5px]!" onClick={load} disabled={loading}>{loading ? <Loader /> : <RefreshCw size={16} />} Refresh</Button>
          </div>
        </div>

        <div className="mt-3 flex flex-wrap items-center gap-1.5" role="group" aria-label="Filter Notifications">
          {FILTERS.map(([key, label]) => (
            <button key={key} type="button" aria-pressed={filter === key} onClick={() => setFilter(key)} className={chip(filter === key)}>
              {label}{data && count(filter === key, key === 'all' ? total : Number(counts[key]) || 0)}
            </button>
          ))}
          <span className="mx-1 hidden h-5 w-px bg-[#e6ebf2] sm:block" aria-hidden="true" />
          <button type="button" aria-pressed={unreadOnly} onClick={() => setUnreadOnly((v) => !v)} className={chip(unreadOnly)}>
            Unread{data && count(unreadOnly, data.unread)}
          </button>
        </div>

        {data?.unavailable.length > 0 && (
          <p role="status" className="mt-2 rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-xs text-amber-900">
            {data.unavailable.map((s) => SOURCES[s] || s).join(' and ')} can’t be loaded right now, so some items may be missing.
          </p>
        )}
        {markError && <p role="alert" className="mt-2 text-xs font-semibold text-red-700">{markError}</p>}

        <section className={`${card} mt-2 overflow-hidden`} aria-label="Notifications">
          {loading && !data ? (
            <p role="status" className="flex items-center justify-center gap-2 px-4 py-5 text-sm font-semibold text-slate-600"><Loader /> Loading your notifications…</p>
          ) : error && !data ? (
            <div className="px-4 py-5 text-center">
              <p role="alert" className="flex items-center justify-center gap-1.5 text-sm font-semibold text-red-700"><AlertCircle size={16} /> {error}</p>
              <Button variant="secondary" className="mt-3 min-h-8! text-[12.5px]!" onClick={load}><RefreshCw size={15} /> Try again</Button>
            </div>
          ) : items.length === 0 ? (
            <div className="flex flex-col items-center gap-1.5 px-4 py-4 text-center">
              <Illustration name="empty" size={110} />
              <p className="text-sm font-bold text-[#22354c]">{filter !== 'all' || unreadOnly ? 'Nothing in this view' : 'No notifications yet'}</p>
              <p className="max-w-md text-xs text-slate-500">{filter !== 'all' || unreadOnly ? 'Try another filter to see your other notifications.' : 'Emails, memos, invoices and agreement updates sent to you will appear here.'}</p>
            </div>
          ) : (
            <>
              {error && <p role="alert" className="border-b border-red-100 bg-red-50 px-4 py-2 text-xs font-semibold text-red-700">{error}</p>}
              <ul className="divide-y divide-[#f4f7fb]">
                {items.map((item) => {
                  const open = openId === item.id
                  const refs = references(item)
                  return (
                    <li key={item.id} data-testid="nc-item">
                      <button type="button" onClick={() => toggle(item)} aria-expanded={open} aria-controls={open ? `nc-item-${item.id}` : undefined}
                        className={`flex w-full items-start gap-2.5 px-4 py-2 text-left transition hover:bg-[#f0f6fd] focus-visible:bg-[#f0f6fd] focus-visible:outline-none ${item.read ? '' : 'bg-[#f7fafd]'}`}>
                        <i className={`mt-1.5 size-2 shrink-0 rounded-full ${item.read ? 'bg-transparent' : 'bg-brand-600'}`} aria-hidden="true" />
                        <span className="min-w-0 flex-1">
                          <span className="flex flex-wrap items-center gap-x-2 gap-y-0.5">
                            <TypeChip type={item.type} />
                            <b className={`min-w-0 break-words text-[12.5px] leading-5 text-navy-900 ${item.read ? 'font-semibold' : 'font-extrabold'}`}>{item.subject}{!item.read && <span className="sr-only"> (unread)</span>}</b>
                            {(item.document || item.attachment || item.files?.length > 0) && <Paperclip size={12} className="text-slate-400" aria-label="Has an Attachment" />}
                          </span>
                          {(refs.length > 0 || (!open && item.summary)) && (
                            <span className="mt-0.5 flex min-w-0 flex-wrap items-center gap-1">
                              {refs.map(([label, value]) => <RefChip key={label} label={label} value={value} />)}
                              {!open && item.summary && <small className="min-w-0 flex-1 basis-40 truncate text-[11px] text-slate-500">{item.summary}</small>}
                            </span>
                          )}
                        </span>
                        <time dateTime={item.at || undefined} className="shrink-0 whitespace-nowrap text-[11px] text-slate-500">{formatServerDateTime(item.at)}</time>
                        <ChevronDown size={15} className={`mt-0.5 shrink-0 text-slate-400 transition ${open ? 'rotate-180' : ''}`} aria-hidden="true" />
                      </button>
                      {open && <Expanded item={item} detail={details[item.id]} onView={setViewing} />}
                    </li>
                  )
                })}
              </ul>
            </>
          )}
        </section>
        {data && !data.readState && <p className="mt-1.5 px-1 text-[11px] text-slate-500">Read Marks Can’t Be Saved Right Now, So Items May Show as Unread Again.</p>}
      </PageContainer>
      <LoanDocumentDialog document={viewing} onClose={closeViewer} />
    </AppShell>
  )
}
