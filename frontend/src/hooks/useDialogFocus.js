import { useEffect, useRef } from 'react'

const FOCUSABLE = 'button:not([disabled]), [href], input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])'

// Gives portal dialogs the behaviour their visual treatment promises: focus starts inside,
// Tab stays inside, Escape closes (unless the dialog is busy), and focus returns to its trigger.
// The latest onClose and busy are read through a ref: callers pass inline functions, and a new one on every render must not restart
// the effect, which would pull focus back to the trigger and then to the first control while the user is typing.
export default function useDialogFocus({ open, dialogRef, onClose, busy = false, initialFocusRef }) {
  const latest = useRef({ onClose, busy })
  useEffect(() => { latest.current = { onClose, busy } })
  useEffect(() => {
    if (!open) return undefined
    const previous = document.activeElement
    const focusInitial = () => (initialFocusRef?.current || dialogRef.current?.querySelector(FOCUSABLE))?.focus()
    const timer = window.setTimeout(focusInitial, 0)
    const onKeyDown = (event) => {
      if (event.key === 'Escape' && !latest.current.busy) { event.preventDefault(); latest.current.onClose(); return }
      if (event.key !== 'Tab') return
      const items = [...(dialogRef.current?.querySelectorAll(FOCUSABLE) || [])]
      if (!items.length) return
      const first = items[0]
      const last = items[items.length - 1]
      if (event.shiftKey && (document.activeElement === first || document.activeElement === dialogRef.current)) {
        event.preventDefault(); last.focus()
      } else if (!event.shiftKey && document.activeElement === last) {
        event.preventDefault(); first.focus()
      }
    }
    document.addEventListener('keydown', onKeyDown)
    return () => {
      window.clearTimeout(timer)
      document.removeEventListener('keydown', onKeyDown)
      previous?.focus?.()
    }
  }, [open, dialogRef, initialFocusRef])
}
