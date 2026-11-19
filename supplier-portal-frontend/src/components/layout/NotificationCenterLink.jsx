import { useCallback, useEffect, useRef, useState } from 'react'
import { Link, useLocation } from 'react-router-dom'
import { Inbox, Paperclip, X } from 'lucide-react'
import { NOTIFICATION_CENTER_CHANGED_EVENT, getNotificationCenter } from '../../api/vendorApi'
import { NOTIFICATION_CENTER_ARRIVED_EVENT } from '../../utils/liveEvents'

// Every 10 seconds while the tab is visible: it asks only for the unread messages (one cheap database read on the backend), and
// LAS pushes each maker or checker action the moment it happens, so this is how long the customer waits to hear of it.
export const REFRESH_MS = 10000
export const ALERT_MS = 10000

// The header's Notification Center icon (beside the bell): every communication sent to the customer, with the unread
// count. Like the bell it loads with the page; it also refreshes when the tab comes back into view, every 10 seconds
// while visible, and as soon as the Notification Center marks items read.
// When a message LAS emailed arrives while the customer is signed in (an unread item not seen on an earlier check), it
// says so at once: a short alert under the icon naming the message (and its PDF) with a link to open it, and an open
// Notification Center reloads (NOTIFICATION_CENTER_ARRIVED_EVENT). What was already unread at sign-in only shows as the
// count: the alert is for what is new.
export default function NotificationCenterLink() {
  const location = useLocation()
  const [unread, setUnread] = useState(0)
  const [alert, setAlert] = useState(null)
  const seen = useRef(null) // the unread ids of the last check; null until the first one
  const timer = useRef(null)

  const dismiss = useCallback(() => {
    clearTimeout(timer.current)
    setAlert(null)
  }, [])

  const load = useCallback(() => {
    // Only the unread items are asked for: the count and what is new are all the icon needs.
    // Started inside a promise so the shell never breaks on a failed (or, in page tests, stubbed-out) call.
    Promise.resolve()
      .then(() => getNotificationCenter({ unread: true }))
      .then((body) => {
        setUnread(Number(body?.unread) || 0)
        const items = Array.isArray(body?.items) ? body.items : []
        const before = seen.current
        seen.current = new Set(items.map((i) => i.id))
        if (!before) return
        const fresh = items.filter((i) => !before.has(i.id) && i.source === 'LAS')
        if (!fresh.length) return
        window.dispatchEvent(new Event(NOTIFICATION_CENTER_ARRIVED_EVENT))
        clearTimeout(timer.current)
        setAlert({ count: fresh.length, latest: fresh[0] })
        timer.current = setTimeout(() => setAlert(null), ALERT_MS)
      })
      .catch(() => {}) // the icon stays usable; the page itself says when it cannot load
  }, [])

  useEffect(() => {
    load()
    const refresh = () => { if (document.visibilityState === 'visible') load() }
    const interval = setInterval(refresh, REFRESH_MS)
    document.addEventListener('visibilitychange', refresh)
    window.addEventListener(NOTIFICATION_CENTER_CHANGED_EVENT, load)
    return () => {
      clearInterval(interval)
      clearTimeout(timer.current)
      document.removeEventListener('visibilitychange', refresh)
      window.removeEventListener(NOTIFICATION_CENTER_CHANGED_EVENT, load)
    }
  }, [load])

  const here = location.pathname === '/notifications'
  const latest = alert?.latest
  const files = latest?.files?.length || 0
  return (
    <div className="relative">
      <Link
        to="/notifications"
        title="Notification Center"
        aria-label={unread ? `Notification Center: ${unread} unread` : 'Notification Center'}
        aria-current={here ? 'page' : undefined}
        className={`interactive-icon relative ${here ? 'bg-[#eaf3ff] text-brand-700' : ''}`}
      >
        <Inbox size={17} />
        {unread > 0 && <b className={`absolute -right-0.5 -top-0.5 grid min-w-4 place-items-center rounded-full bg-red-600 px-1 text-[9.5px] font-bold leading-4 text-white ${alert ? 'animate-pulse' : ''}`} aria-hidden="true">{unread > 99 ? '99+' : unread}</b>}
      </Link>
      <div role="status" aria-live="polite" className="contents">
        {alert && (
          // On a phone the alert spans the screen under the header (8px each side); from sm up it hangs from the icon.
          <div data-testid="nc-alert" className="fixed inset-x-2 top-16 z-40 rounded-[10px] border border-[#b7d4f5] bg-white p-3 shadow-[0_12px_32px_rgba(11,55,104,0.16)] sm:absolute sm:inset-x-auto sm:right-0 sm:top-11 sm:w-[22rem]">
            <div className="flex items-start gap-2.5">
              <span className="mt-0.5 grid size-7 shrink-0 place-items-center rounded-md bg-[#eaf3ff] text-brand-700"><Inbox size={14} aria-hidden="true" /></span>
              <div className="min-w-0 flex-1">
                <p className="text-[11px] font-bold uppercase tracking-[0.05em] text-brand-700">{alert.count > 1 ? `${alert.count} new messages` : 'New message'}</p>
                <p className="mt-0.5 break-words text-[12.5px] font-extrabold leading-5 text-navy-900">{latest.subject}</p>
                {files > 0 && (
                  <p className="mt-0.5 flex items-center gap-1 text-[11px] text-slate-500"><Paperclip size={11} aria-hidden="true" />{files === 1 ? latest.files[0].fileName : `${files} PDFs attached`}</p>
                )}
                <Link to="/notifications" onClick={dismiss} className="mt-1.5 inline-block text-[12px] font-semibold text-brand-700 hover:underline">
                  {here ? 'Shown Below' : 'Open in Notification Center'}
                </Link>
              </div>
              <button type="button" onClick={dismiss} className="interactive-icon -m-1 shrink-0" aria-label="Dismiss"><X size={15} /></button>
            </div>
          </div>
        )}
      </div>
    </div>
  )
}
