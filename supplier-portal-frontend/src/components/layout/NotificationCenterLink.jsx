import { useCallback, useEffect, useState } from 'react'
import { Link, useLocation } from 'react-router-dom'
import { Inbox } from 'lucide-react'
import { NOTIFICATION_CENTER_CHANGED_EVENT, getNotificationCenter } from '../../api/vendorApi'

const REFRESH_MS = 60000

// The header's Notification Center icon (beside the bell): every communication sent to the customer, with the unread
// count. Like the bell it loads with the page; it also refreshes when the tab comes back into view, once a minute while
// visible, and as soon as the Notification Center marks items read.
export default function NotificationCenterLink() {
  const location = useLocation()
  const [unread, setUnread] = useState(0)

  const load = useCallback(() => {
    // Only the unread items are asked for: the count is all the icon needs.
    // Started inside a promise so the shell never breaks on a failed (or, in page tests, stubbed-out) call.
    Promise.resolve()
      .then(() => getNotificationCenter({ unread: true }))
      .then((body) => setUnread(Number(body?.unread) || 0))
      .catch(() => {}) // the icon stays usable; the page itself says when it cannot load
  }, [])

  useEffect(() => {
    load()
    const refresh = () => { if (document.visibilityState === 'visible') load() }
    const timer = setInterval(refresh, REFRESH_MS)
    document.addEventListener('visibilitychange', refresh)
    window.addEventListener(NOTIFICATION_CENTER_CHANGED_EVENT, load)
    return () => {
      clearInterval(timer)
      document.removeEventListener('visibilitychange', refresh)
      window.removeEventListener(NOTIFICATION_CENTER_CHANGED_EVENT, load)
    }
  }, [load])

  const here = location.pathname === '/notifications'
  return (
    <Link
      to="/notifications"
      title="Notification Center"
      aria-label={unread ? `Notification Center: ${unread} unread` : 'Notification Center'}
      aria-current={here ? 'page' : undefined}
      className={`interactive-icon relative ${here ? 'bg-[#eef2fb] text-brand-700' : ''}`}
    >
      <Inbox size={17} />
      {unread > 0 && <b className="absolute -right-0.5 -top-0.5 grid min-w-4 place-items-center rounded-full bg-red-600 px-1 text-[9.5px] font-bold leading-4 text-white" aria-hidden="true">{unread > 99 ? '99+' : unread}</b>}
    </Link>
  )
}
