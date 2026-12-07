import { useCallback, useEffect, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import { Link, useNavigate } from 'react-router-dom'
import { AlertTriangle, ArrowRight, Bell, CheckCircle2, Clock, Undo2, X, XCircle } from 'lucide-react'
import StatusBadge from '../common/StatusBadge'
import { NOTIFICATION_CENTER_CHANGED_EVENT, getMyNotifications, getNotificationCenter, markNotificationCenterRead, markNotificationsRead } from '../../api/vendorApi'
import { formatLoanDate } from '../../utils/loans'
import { formatServerDateTime } from '../../utils/serverTime'
import { NOTIFICATION_CENTER_ARRIVED_EVENT, NOTIFICATION_UNREAD_EVENT } from '../../utils/liveEvents'
import { isReadableNotice, mergeNotifications, markUnifiedRead, unreadOf, workflowLabel } from '../../utils/notifications'
import { typeKeyOf, typeMeta } from './notificationTypes'
import useLiveRefresh from '../../hooks/useLiveRefresh'
import { authFetch } from '../../api/client'

// The ONE notifications icon (2026-11-23; it replaces the bell and the Notification Center icon that sat beside it). On a desktop it opens a
// Windows-style panel that slides in from the right edge with the TEN newest notifications, newest at the top, and one plain link to the
// Notification Center page for the rest. Below 768 px the icon is not shown: the Notification Center is an entry at the top of the left
// navigation drawer (AppShell.jsx), with this same unread count (NOTIFICATION_UNREAD_EVENT).
//
// The ten come from the same one list as the Notification Center page (utils/notifications.js): what LAS pushed (memos, invoices,
// receipts, refunds, prepayments, loan closure ...) and the bell's own items LAS does not push (the application's stages, change requests,
// repayments). Opening one marks it read and goes to its own record; the badge counts every unread one, not only the ten shown.
// This component is also what tells every open screen that LAS sent something new (NOTIFICATION_CENTER_ARRIVED_EVENT, hooks/useLiveRefresh.js):
// one cheap read of the latest ten every REFRESH_MS while the tab is visible, an unread LAS message not seen on an earlier check raising the
// event and a short alert under the icon. The bell's own items (several SAP reads) are read when the panel opens and when the tab returns.
export const LATEST = 10
export const REFRESH_MS = 5000 // polled from SAP every 5 s while the tab is visible (2026-12-07)
export const BELL_EVERY = 6 // the bell's own items every 6th poll: 30 s
export const ALERT_MS = 10000
const ICONS = { pending: Clock, back: Undo2, rejected: XCircle, approved: CheckCircle2, overdue: AlertTriangle }
const TONES = {
  pending: 'bg-amber-50 text-amber-700', back: 'bg-violet-50 text-violet-700', rejected: 'bg-red-50 text-red-700',
  approved: 'bg-emerald-50 text-emerald-700', overdue: 'bg-red-50 text-red-700',
}

// A bell item's stage chip: its words and colour.
const STAGE_CHIPS = {
  draft: ['Draft', 'bg-slate-100 text-slate-700'],
  submitted: ['Submitted', 'bg-slate-100 text-slate-700'],
  maker: ['Maker', 'review'],
  checker: ['Checker', 'review'],
  authorizer: ['Authorizer', 'review'],
  returned: ['Returned to You', 'returned'],
  agreement: ['To Sign', 'pending'],
  approved: ['Approved', 'success'],
  account: ['Account Set Up', 'success'],
  disbursed: ['Disbursed', 'success'],
  settled: ['Settled', 'success'],
  confirmed: ['Confirmed', 'success'],
  allocated: ['Allocated', 'success'],
  issued: ['Issued', 'progress'],
  verifying: ['Verifying', 'progress'],
  due: ['Due Soon', 'pending'],
  overdue: ['Overdue', 'failed'],
  rejected: ['Not Approved', 'failed'],
}

export default function NotificationBell() {
  const navigate = useNavigate()
  const [open, setOpen] = useState(false)
  const [alert, setAlert] = useState(null)
  const [state, setState] = useState({ center: [], centerUnread: 0, bell: [], readState: true, error: '' })
  const button = useRef(null)
  const closeButton = useRef(null)
  const seen = useRef(null) // the ids of the last check; null until the first one
  const timer = useRef(null)
  const streaming = useRef(false) // true while the server's live stream is open (2026-12-07); the 5 s check then skips the list

  const dismiss = useCallback(() => {
    clearTimeout(timer.current)
    setAlert(null)
  }, [])

  // The Notification Center's latest ten: one cheap database read on the backend, so it is the one refreshed every few seconds.
  const loadCenter = useCallback(() => (
    Promise.resolve().then(() => getNotificationCenter({ limit: LATEST }))
      .then((body) => {
        const items = Array.isArray(body?.items) ? body.items : []
        setState((s) => ({ ...s, center: items, centerUnread: Number(body?.unread) || 0, readState: body?.readState !== false, error: '' }))
        // Something unread from LAS that an earlier check did not see: every open screen refreshes, and the customer is told at once.
        const before = seen.current
        seen.current = new Set(items.map((i) => i.id))
        if (!before) return
        const fresh = items.filter((i) => !before.has(i.id) && i.source === 'LAS' && !i.read)
        if (!fresh.length) return
        window.dispatchEvent(new Event(NOTIFICATION_CENTER_ARRIVED_EVENT))
        clearTimeout(timer.current)
        setAlert({ count: fresh.length, latest: fresh[0] })
        timer.current = setTimeout(() => setAlert(null), ALERT_MS)
      })
      .catch((err) => setState((s) => ({ ...s, error: err?.message || 'Unable to Load Your Notifications.' })))
  ), [])
  // The bell's own items, worked out from the records (several SAP reads), so not on every check: when opened, on focus.
  const loadBell = useCallback(() => (
    Promise.resolve().then(() => getMyNotifications())
      .then((body) => setState((s) => ({ ...s, bell: Array.isArray(body?.items) ? body.items : [] })))
      .catch(() => {}) // the pushed messages still show; the page itself says when it cannot load
  ), [])
  const loadAll = useCallback(() => { loadCenter(); loadBell() }, [loadCenter, loadBell])

  useEffect(() => { loadAll() }, [loadAll])
  useEffect(() => { if (open) loadAll() }, [open, loadAll])
  useLiveRefresh(loadCenter)
  // The live stream (notification_center.py /stream): a "change" reloads the list at once, in any tab that is open, visible or not.
  // It is refused or drops when the server is busy; then the polling above carries on and this retries every 5 s.
  useEffect(() => {
    let stop = false
    let controller = null
    let retry = null
    const connect = async () => {
      controller = new AbortController()
      try {
        const response = await authFetch('/vendors/me/notification-center/stream', { signal: controller.signal, headers: { Accept: 'text/event-stream' } })
        if (!response.ok || !response.body) throw new Error('stream refused')
        streaming.current = true
        const reader = response.body.getReader()
        const decoder = new TextDecoder()
        let buffer = ''
        while (!stop) {
          const { value, done } = await reader.read()
          if (done) break
          buffer += decoder.decode(value, { stream: true })
          let cut = buffer.indexOf('\n\n')
          while (cut !== -1) {
            const block = buffer.slice(0, cut)
            buffer = buffer.slice(cut + 2)
            if (block.includes('event: change')) loadCenter()
            cut = buffer.indexOf('\n\n')
          }
        }
      } catch {
        // refused, or the connection dropped: the polling carries on
      }
      streaming.current = false
      if (!stop) retry = setTimeout(connect, 5000)
    }
    connect()
    return () => {
      stop = true
      streaming.current = false
      clearTimeout(retry)
      controller?.abort()
    }
  }, [loadCenter])
  useEffect(() => {
    // Only the cheap read polls; the bell's own items (SAP behind them) are read again only when the customer comes back to the tab.
    // The bell's own items (agreements issued, stages, change requests) are read on the same cycle as the messages, every BELL_EVERY polls:
    // they hold SAP reads, so not every 5 s. A new agreement or stage now reaches the bell without the customer reopening it.
    let ticks = 0
    const poll = () => {
      if (document.visibilityState !== 'visible') return
      ticks += 1
      if (!streaming.current) loadCenter()
      if (ticks % BELL_EVERY === 0) loadBell()
    }
    const back = () => { if (document.visibilityState === 'visible') loadAll() }
    const interval = setInterval(poll, REFRESH_MS)
    document.addEventListener('visibilitychange', back)
    // The Notification Center page marked items read: the count follows at once.
    window.addEventListener(NOTIFICATION_CENTER_CHANGED_EVENT, loadCenter)
    return () => {
      clearInterval(interval)
      clearTimeout(timer.current)
      document.removeEventListener('visibilitychange', back)
      window.removeEventListener(NOTIFICATION_CENTER_CHANGED_EVENT, loadCenter)
    }
  }, [loadAll, loadBell, loadCenter])

  const closePanel = useCallback((refocus = true) => {
    setOpen(false)
    if (refocus) button.current?.focus()
  }, [])
  // The panel closes on Escape and takes the focus when it opens.
  useEffect(() => {
    if (!open) return undefined
    closeButton.current?.focus()
    const esc = (e) => { if (e.key === 'Escape') closePanel() }
    document.addEventListener('keydown', esc)
    return () => document.removeEventListener('keydown', esc)
  }, [open, closePanel])

  const merged = mergeNotifications(state.center, state.bell)
  // What needs the customer first (a payment due or overdue, a correction asked for), then the rest; nothing is sorted: each group keeps the
  // order the server gave it (the pushed messages newest first, then the bell's own items). So the ten shown never leave out what needs them.
  const latest = [...merged.filter((n) => n.kind === 'action'), ...merged.filter((n) => n.kind !== 'action')].slice(0, LATEST)
  // Every unread message the Notification Center holds (not only the ten fetched) and every unread bell item that is shown.
  const unread = state.centerUnread + unreadOf(merged.filter((n) => n.source === 'bell'))
  // The left navigation drawer on a phone shows the same count (AppShell.jsx).
  useEffect(() => { window.dispatchEvent(new CustomEvent(NOTIFICATION_UNREAD_EVENT, { detail: { count: unread } })) }, [unread])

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
    closePanel(false)
    if (!item.read && state.readState) markRead([item.id])
    // A Limit Monitoring notice has no screen of its own: it opens in the Notification Center's Limit Monitoring section, ready to read.
    if (item.source === 'center' && isReadableNotice(item)) navigate(`/notifications?tab=limit&notice=${encodeURIComponent(item.id)}`)
    else if (item.link) navigate(item.link)
  }

  const row = (n) => {
    const meta = n.source === 'center' ? typeMeta(typeKeyOf(n)) : null
    const Icon = meta ? meta.icon : (ICONS[n.tone] || Clock)
    const [chipText, chipTone] = meta ? [meta.label, meta.tone] : (STAGE_CHIPS[n.stage] || [])
    return (
      <li key={n.id}>
        <button type="button" onClick={() => follow(n)} className={`flex w-full items-start gap-2.5 px-3 py-2.5 text-left transition hover:bg-[#eef5fc] focus-visible:bg-[#eef5fc] focus-visible:outline-none ${n.read ? '' : 'bg-[#f7fafd]'}`}>
          <span className={`mt-0.5 grid size-8 shrink-0 place-items-center rounded-md ${meta ? meta.tone : (TONES[n.tone] || TONES.pending)}`}><Icon size={15} aria-hidden="true" /></span>
          <span className="min-w-0 flex-1">
            <b className={`block break-words text-[12.5px] leading-5 text-navy-900 ${n.read ? 'font-semibold' : 'font-extrabold'}`}>{n.title}{!n.read && <span className="sr-only"> (unread)</span>}</b>
            <span className="mt-0.5 flex flex-wrap items-center gap-x-1.5 gap-y-0.5">
              {chipText && (meta
                ? <span className={`rounded px-1.5 text-[10px] font-bold leading-4 ${chipTone}`}><span className="sr-only">Type: </span>{chipText}</span>
                : <StatusBadge size="xs" variant="soft" tone={chipTone}><span className="sr-only">Type: </span>{chipText}</StatusBadge>)}
              {n.source === 'bell' && <span className="text-[10.5px] font-semibold text-slate-500">{workflowLabel(n.workflow)}</span>}
              {n.text && <small className="block min-w-0 break-words text-[11px] text-slate-500 [overflow-wrap:anywhere] line-clamp-2">{n.text}</small>}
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

  const fresh = alert?.latest
  return (
    <div className="relative">
      {/* Not shown below 768 px: there the Notification Center is in the left navigation drawer (shell.css .shell-bell). */}
      <button ref={button} type="button" onClick={() => setOpen((v) => !v)} aria-expanded={open} aria-haspopup="dialog" title="Notifications"
        aria-label={unread ? `Notifications: ${unread} unread` : 'Notifications'} className={`interactive-icon shell-bell relative ${open ? 'bg-[#e8f1fc] text-brand-700' : ''}`}>
        <Bell size={17} />
        {unread > 0 && <b className={`absolute -right-0.5 -top-0.5 grid min-w-4 place-items-center rounded-full bg-red-600 px-1 text-[9.5px] font-bold leading-4 text-white ${alert ? 'animate-pulse' : ''}`} aria-hidden="true">{unread > 99 ? '99+' : unread}</b>}
      </button>
      <div role="status" aria-live="polite" className="contents">
        {alert && !open && (
          // On a phone the alert spans the screen under the header (8px each side); from sm up it hangs from the icon.
          // A simple one-line notice: it says something new arrived, and a click opens the Notification Center for the details.
          <div data-testid="nc-alert" className="fixed inset-x-2 top-16 z-40 flex items-center gap-2 rounded-lg border border-[#b7d4f5] bg-white py-2 pl-3 pr-1.5 shadow-[0_8px_24px_rgba(11,55,104,0.14)] sm:absolute sm:inset-x-auto sm:right-0 sm:top-11 sm:w-72">
            <Link to="/notifications" onClick={dismiss} className="flex min-w-0 flex-1 items-center gap-2 text-left">
              <Bell size={14} className="shrink-0 text-brand-700" aria-hidden="true" />
              <span className="min-w-0 flex-1 truncate text-[12.5px] font-semibold text-navy-900">
                {alert.count > 1 ? `${alert.count} new notifications` : 'New notification'}
                {alert.count === 1 && fresh?.subject ? <span className="font-normal text-slate-600"> · {fresh.subject}</span> : null}
              </span>
            </Link>
            <button type="button" onClick={dismiss} className="interactive-icon shrink-0" aria-label="Dismiss"><X size={14} /></button>
          </div>
        )}
      </div>
      {open && createPortal(
        // A panel from the right edge, the full height of the screen, as the Windows notification panel is; a click outside it closes it.
        <div className="nc-desktop-only fixed inset-0 z-50">
          <button type="button" aria-label="Close notifications" onClick={() => closePanel()} className="absolute inset-0 cursor-default" tabIndex={-1} />
          <aside role="dialog" aria-label="Notifications" className="nc-panel absolute inset-y-0 right-0 flex w-[24rem] max-w-full flex-col border-l border-[#dce5ef] bg-white shadow-[-12px_0_32px_rgba(11,55,104,0.16)]">
            <header className="flex items-center justify-between gap-2 border-b border-[#edf0f4] px-3 py-2.5">
              <h3 className="text-sm font-extrabold text-navy-950">Notifications{unread > 0 && <span className="ml-2 rounded-full bg-[#e8f1fc] px-1.5 text-[11px] font-bold text-brand-700">{unread} unread</span>}</h3>
              <span className="flex items-center gap-1">
                {state.readState && unread > 0 && <button type="button" onClick={() => markRead('all')} className="min-h-8 px-1.5 text-xs font-semibold text-brand-700 hover:underline">Mark All Read</button>}
                <button ref={closeButton} type="button" onClick={() => closePanel()} aria-label="Close" className="inline-grid size-8 place-items-center rounded-lg text-slate-500 hover:bg-[#e8f1fc] hover:text-brand-700"><X size={16} aria-hidden="true" /></button>
              </span>
            </header>
            <div className="min-h-0 flex-1 overflow-y-auto overscroll-contain" data-testid="notification-panel-list">
              {state.error && <p role="alert" className="px-3 py-2 text-xs text-red-700">{state.error}</p>}
              {latest.length
                ? <ul className="divide-y divide-[#f1f4f8]" aria-label="Latest notifications">{latest.map(row)}</ul>
                : <p className="px-3 py-3 text-xs text-slate-500">No Notifications Yet.</p>}
            </div>
            <footer className="border-t border-[#edf0f4] px-3 py-2.5">
              <Link to="/notifications" onClick={() => closePanel(false)} className="inline-flex min-h-8 items-center gap-1 text-xs font-semibold text-brand-700 hover:underline">
                Open Notification Center <ArrowRight size={13} aria-hidden="true" />
              </Link>
            </footer>
          </aside>
        </div>,
        document.body,
      )}
    </div>
  )
}
