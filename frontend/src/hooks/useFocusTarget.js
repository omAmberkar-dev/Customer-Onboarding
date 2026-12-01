import { useEffect, useRef } from 'react'

// A notification opens its record, not just its page (/drawdowns?request=<id>, /loans?sanction=<id>, ...). Once the screen has
// what it needs (`ready`), this scrolls to the element with `targetId` and rings it for a few seconds, so the customer sees which
// record the notification was about. It does so once per target: later refreshes of the same screen leave the page where it is.
// The record may be drawn a moment after the screen is ready (a table that loads its own rows), so the element is waited for, for up to
// WAIT_MS. An id that is not on the screen (a record that is not there any more) does nothing: the page simply opens.
const RING = ['outline', 'outline-2', 'outline-offset-2', 'outline-brand-600', 'bg-[#e8f1fc]']
export const FOCUS_MS = 4000
export const WAIT_MS = 10000

export default function useFocusTarget(targetId, ready = true) {
  const done = useRef('')
  useEffect(() => {
    if (!targetId || !ready || done.current === targetId) return undefined
    let ringTimer
    let observer
    let giveUp
    const ring = (el) => {
      done.current = targetId
      el.scrollIntoView?.({ block: 'center', behavior: 'smooth' })
      el.classList.add(...RING)
      ringTimer = setTimeout(() => el.classList.remove(...RING), FOCUS_MS)
    }
    const el = document.getElementById(targetId)
    if (el) {
      ring(el)
    } else if (typeof MutationObserver !== 'undefined') {
      observer = new MutationObserver(() => {
        const found = document.getElementById(targetId)
        if (!found) return
        observer.disconnect()
        clearTimeout(giveUp)
        ring(found)
      })
      observer.observe(document.body, { childList: true, subtree: true })
      giveUp = setTimeout(() => observer.disconnect(), WAIT_MS)
    }
    return () => {
      clearTimeout(ringTimer)
      clearTimeout(giveUp)
      observer?.disconnect()
    }
  }, [targetId, ready])
}
