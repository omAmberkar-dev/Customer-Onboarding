import { useCallback, useEffect, useRef, useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { AlertTriangle, ArrowRight, Bell, CheckCircle2, Clock, Undo2, XCircle } from 'lucide-react'
import { getMyNotifications, getNotificationCenter, markNotificationCenterRead, markNotificationsRead } from '../../api/vendorApi'
import { formatLoanDate } from '../../utils/loans'
import { formatServerDateTime } from '../../utils/serverTime'
import { mergeNotifications, markUnifiedRead, unreadOf, workflowLabel } from '../../utils/notifications'
import { typeMeta } from './notificationTypes'
import useLiveRefresh from '../../hooks/useLiveRefresh'

// The header's Notifications panel (2026-11-19): what needs the customer first, then the LATEST TEN notifications, newest at the
// top and older below, with "View all" for the rest (the Notification Center page). The ten come from the same one list as that page
// (utils/notifications.js): what LAS pushed (memos, invoices, receipts, allocations, drawdowns, sanctions, collateral shortfalls
// and the actions on them, agreement events) and the bell's own items LAS does not push (the application's stages, change requests,
// repayments). Opening one marks it read and goes to its own record; the badge counts every unread one, not only the ten shown.
// The panel refreshes the moment the Notification Center icon sees a new message from LAS (utils/liveEvents.js), when the tab
// comes back into view, and (the cheap database read only) once a minute as a safety net.
export const LATEST = 10
export const BELL_REFRESH_MS = 60000
const ICONS = { pending: Clock, back: Undo2, rejected: XCircle, approved: CheckCircle2, overdue: AlertTriangle }
const TONES = {
  pending: 'bg-amber-50 text-amber-700', back: 'bg-violet-50 text-violet-700', rejected: 'bg-red-50 text-red-700',
  approved: 'bg-emerald-50 text-emerald-700', overdue: 'bg-red-50 text-red-700',
}

// A bell item's stage chip: its words and colour.
const STAGE_CHIPS = {
  draft: ['Draft', 'bg-slate-100 text-slate-700'],
  submitted: ['Submitted', 'bg-slate-100 text-slate-700'],
  maker: ['Maker', 'bg-[#e8f1fc] text-brand-700'],
  checker: ['Checker', 'bg-[#e8f1fc] text-brand-700'],
  authorizer: ['Authorizer', 'bg-[#e8f1fc] text-brand-700'],
  returned: ['Returned to You', 'bg-violet-50 text-violet-700'],
  agreement: ['To Sign', 'bg-amber-50 text-amber-800'],
  approved: ['Approved', 'bg-emerald-50 text-emerald-700'],
  account: ['Account Set Up', 'bg-emerald-50 text-emerald-700'],
  disbursed: ['Disbursed', 'bg-emerald-50 text-emerald-700'],
  settled: ['Settled', 'bg-emerald-50 text-emerald-700'],
  confirmed: ['Confirmed', 'bg-emerald-50 text-emerald-700'],
  allocated: ['Allocated', 'bg-emerald-50 text-emerald-700'],
  issued: ['Issued', 'bg-[#e8f1fc] text-brand-700'],
  verifying: ['Verifying', 'bg-amber-50 text-amber-800'],
  due: ['Due Soon', 'bg-amber-50 text-amber-800'],
  overdue: ['Overdue', 'bg-red-50 text-red-700'],
  rejected: ['Not Approved', 'bg-red-50 text-red-700'],
}

export default function NotificationBell() {
  const navigate = useNavigate()
  const [open, setOpen] = useState(false)
  const [state, setState] = useState({ center: [], centerUnread: 0, bell: [], readState: true, error: '' })
  const box = useRef(null)
  const button = useRef(null)

  // The Notification Center's latest messages: one cheap database read on the backend, so it is the one refreshed on every push.
  const loadCenter = useCallback(() => (
    Promise.resolve().then(() => getNotificationCenter({ limit: LATEST }))
      .then((body) => setState((s) => ({ ...s, center: Array.isArray(body?.items) ? body.items : [], centerUnread: Number(body?.unread) || 0, readState: body?.readState !== false, error: '' })))
      .catch((err) => setState((s) => ({ ...s, error: err?.message || 'Unable to Load Your Notifications.' })))
  ), [])
  // The bell's own items, worked out from the records (several SAP reads), so not on every push: when opened, on focus, each minute.
  const loadBell = useCallback(() => (
    Promise.resolve().then(() => getMyNotifications())
      .then((body) => setState((s) => ({ ...s, bell: Array.isArray(body?.items) ? body.items : [] })))
      .catch(() => {}) // the pushed messages still show; the page itself says when it cannot load
  ), [])
  const loadAll = useCallback(() => { loadCenter(); loadBell() }, [loadCenter, loadBell])

  useEffect(() => { loadAll() }, [loadAll])
  useEffect(() => { if (open) loadAll() }, [open, loadAll])
  useLiveRefresh(loadCenter)
  useEffect(() => {
    // Only the cheap read polls; the bell's own items (SAP behind them) are read again only when the customer comes back to the tab.
    const poll = () => { if (document.visibilityState === 'visible') loadCenter() }
    const back = () => { if (document.visibilityState === 'visible') loadAll() }
    const interval = setInterval(poll, BELL_REFRESH_MS)
    document.addEventListener('visibilitychange', back)
    return () => { clearInterval(interval); document.removeEventListener('visibilitychange', back) }
  }, [loadAll, loadCenter])

  // Closed by a click elsewhere or Escape (which gives the focus back to the bell).
  useEffect(() => {
    if (!open) return undefined
    const away = (e) => { if (!box.current?.contains(e.target)) setOpen(false) }
    const esc = (e) => { if (e.key === 'Escape') { setOpen(false); button.current?.focus() } }
    document.addEventListener('mousedown', away)
    document.addEventListener('keydown', esc)
    return () => { document.removeEventListener('mousedown', away); document.removeEventListener('keydown', esc) }
  }, [open])

  const merged = mergeNotifications(state.center, state.bell)
  const actions = merged.filter((n) => n.kind === 'action')
  const latest = merged.filter((n) => n.kind !== 'action').slice(0, LATEST)
  // Every unread message the Notification Center holds (not only the ten fetched) and every unread bell item that is shown.
  const unread = state.centerUnread + unreadOf(merged.filter((n) => n.source === 'bell'))

  const markRead = (ids) => {
    setState((s) => ({
      ...s,
      center: s.center.map((i) => (ids === 'all' || ids.includes(i.id) ? { ...i, read: true } : i)),
      centerUnread: ids === 'all' ? 0 : Math.max(0, s.centerUnread - s.center.filter((i) => ids.includes(i.id) && !i.read).length),
      bell: s.bell.map((i) => (ids === 'all' || ids.includes(i.id) ? { ...i, read: true } : i)),
    }))
    markUnifiedRead(merged, ids, { markNotificationCenterRead, markNotificationsRead }).catch(() => loadAll())
  }
  const follow = (item) => {
    setOpen(false)
    if (!item.read && state.readState) markRead([item.id])
    if (item.link) navigate(item.link)
  }

  const row = (n) => {
    const meta = n.source === 'center' ? typeMeta(n.type) : null
    const Icon = meta ? meta.icon : (ICONS[n.tone] || Clock)
    const [chipText, chipTone] = meta ? [meta.label, meta.tone] : (STAGE_CHIPS[n.stage] || [])
    return (
      <li key={n.id}>
        <button type="button" onClick={() => follow(n)} className={`flex w-full items-start gap-2.5 px-3 py-2 text-left transition hover:bg-[#eef5fc] focus-visible:bg-[#eef5fc] focus-visible:outline-none ${n.read ? '' : 'bg-[#f7fafd]'}`}>
          <span className={`mt-0.5 grid size-7 shrink-0 place-items-center rounded-md ${meta ? meta.tone : (TONES[n.tone] || TONES.pending)}`}><Icon size={14} aria-hidden="true" /></span>
          <span className="min-w-0 flex-1">
            <b className={`block break-words text-[12.5px] leading-5 text-navy-900 ${n.read ? 'font-semibold' : 'font-extrabold'}`}>{n.title}{!n.read && <span className="sr-only"> (unread)</span>}</b>
            <span className="mt-0.5 flex flex-wrap items-center gap-x-1.5 gap-y-0.5">
              {chipText && <span className={`rounded px-1.5 text-[10px] font-bold leading-4 ${chipTone}`}><span className="sr-only">Type: </span>{chipText}</span>}
              {n.source === 'bell' && <span className="text-[10.5px] font-semibold text-slate-500">{workflowLabel(n.workflow)}</span>}
              {n.text && <small className="min-w-0 break-words text-[11px] text-slate-500 [overflow-wrap:anywhere] line-clamp-2">{n.text}</small>}
            </span>
          </span>
          <span className="flex shrink-0 flex-col items-end gap-1">
            {n.when && <time dateTime={n.when} className="whitespace-nowrap text-[10.5px] text-slate-500">{n.source === 'center' ? formatServerDateTime(n.when) : formatLoanDate(n.when)}</time>}
            {!n.read && <i className="size-2 rounded-full bg-brand-600" aria-hidden="true" />}
          </span>
        </button>
      </li>
    )
  }
  const heading = (title, count, id) => (
    <h4 id={id} className="flex items-center gap-2 px-3 py-1 text-[10.5px] font-bold uppercase tracking-[0.05em] text-slate-500">
      {title}<span className="rounded-full bg-[#e8f1fc] px-1.5 text-brand-700">{count}</span>
    </h4>
  )

  return (
    <div className="relative" ref={box}>
      <button ref={button} type="button" onClick={() => setOpen((v) => !v)} aria-expanded={open} aria-haspopup="dialog" title="Notifications"
        aria-label={unread ? `Notifications: ${unread} unread` : 'Notifications'} className="interactive-icon relative">
        <Bell size={17} />
        {unread > 0 && <b className="absolute -right-0.5 -top-0.5 grid min-w-4 place-items-center rounded-full bg-red-600 px-1 text-[9.5px] font-bold leading-4 text-white" aria-hidden="true">{unread > 99 ? '99+' : unread}</b>}
      </button>
      {open && (
        // On a phone the panel spans the screen under the header (8px each side); from sm up it hangs from the bell.
        <div role="dialog" aria-label="Notifications" className="fixed inset-x-2 top-16 z-40 overflow-hidden rounded-[10px] border border-[#dce5ef] bg-white shadow-[0_12px_32px_rgba(11,55,104,0.16)] sm:absolute sm:inset-x-auto sm:right-0 sm:top-11 sm:w-[24rem]">
          <header className="flex items-center justify-between gap-2 border-b border-[#edf0f4] px-3 py-2">
            <h3 className="text-sm font-extrabold text-navy-950">Notifications</h3>
            {state.readState && unread > 0 && <button type="button" onClick={() => markRead('all')} className="min-h-8 text-xs font-semibold text-brand-700 hover:underline">Mark All Read</button>}
          </header>
          <div className="max-h-[min(70svh,34rem)] overflow-y-auto overscroll-contain">
            {state.error && <p role="alert" className="px-3 py-2 text-xs text-red-700">{state.error}</p>}
            {actions.length > 0 && (
              <section className="py-1" aria-labelledby="nb-actions">
                {heading('Needs Your Attention', actions.length, 'nb-actions')}
                <ul>{actions.map(row)}</ul>
              </section>
            )}
            <section className={`py-1 ${actions.length ? 'border-t border-[#edf0f4]' : ''}`} aria-labelledby="nb-latest">
              {heading('Latest', latest.length, 'nb-latest')}
              {latest.length ? <ul>{latest.map(row)}</ul> : <p className="px-3 py-2 text-xs text-slate-500">No Notifications Yet.</p>}
            </section>
          </div>
          <footer className="border-t border-[#edf0f4] px-3 py-2">
            <Link to="/notifications" onClick={() => setOpen(false)} className="inline-flex items-center gap-1 text-xs font-semibold text-brand-700 hover:underline">
              View All Notifications <ArrowRight size={13} aria-hidden="true" />
            </Link>
          </footer>
        </div>
      )}
    </div>
  )
}
