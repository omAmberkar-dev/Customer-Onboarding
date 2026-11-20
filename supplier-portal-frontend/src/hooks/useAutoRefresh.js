import { useEffect, useRef } from 'react'

// How often a live screen asks again while the tab is in view. The dashboard's figures come from LAS and SAP (several reads), and
// some of them change with no message sent to the customer (utilisation, a due date passing, collateral), so a push alone cannot
// keep them current; this is the safety net under it. Kept well above the header icon's cheap 10 s check.
export const AUTO_REFRESH_MS = 30000

// Runs `refresh` every `ms` while the tab is visible, and straight away when the customer comes back to it. `refresh` should update
// quietly (no spinner over what is being read) and may return a promise: a tick is skipped while the last one is still running, so a
// slow answer never piles requests up. The latest function is always the one called.
export default function useAutoRefresh(refresh, ms = AUTO_REFRESH_MS) {
  const latest = useRef(refresh)
  const running = useRef(false)
  useEffect(() => { latest.current = refresh })
  useEffect(() => {
    const tick = () => {
      if (document.visibilityState !== 'visible' || running.current) return
      running.current = true
      Promise.resolve()
        .then(() => latest.current?.())
        .catch(() => {}) // a failed quiet refresh leaves what is on screen as it is
        .finally(() => { running.current = false })
    }
    const interval = setInterval(tick, ms)
    document.addEventListener('visibilitychange', tick)
    return () => { clearInterval(interval); document.removeEventListener('visibilitychange', tick) }
  }, [ms])
}
