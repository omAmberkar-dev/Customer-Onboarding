import { useEffect, useId, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import { Info } from 'lucide-react'

// An info icon beside a heading or value; its text shows on hover, keyboard focus or a tap. For guidance that matters but would
// clutter the screen as a sentence (what a figure means, where to act next). Same look as a field's tip (FieldTip).
// The text is drawn in a layer on the page itself, placed beside its icon, so no table, scrolling frame or sticky cell can cut it off.
// `align="end"` opens it to the left of the icon (for an icon at the right edge of the screen or of a table).
const WIDTH = 260
const GAP = 8

export default function InfoTip({ children, label = 'More Information', align }) {
  const [pos, setPos] = useState(null) // { top, left } of the open tip, or null when shut
  const anchor = useRef(null)
  const id = useId()

  const show = () => {
    const r = anchor.current?.getBoundingClientRect()
    if (!r) return
    const vw = document.documentElement.clientWidth
    const left = align === 'end' ? r.right - WIDTH : r.left - GAP
    setPos({ top: r.bottom + 6, left: Math.max(GAP, Math.min(left, vw - WIDTH - GAP)) })
  }
  const hide = () => setPos(null)

  // A tip follows its icon: it shuts when the page or a frame scrolls or the window is resized.
  useEffect(() => {
    if (!pos) return undefined
    window.addEventListener('scroll', hide, true)
    window.addEventListener('resize', hide)
    return () => { window.removeEventListener('scroll', hide, true); window.removeEventListener('resize', hide) }
  }, [pos])

  if (!children) return null
  return (
    <span className="field-tip field-tip--inline">
      <button
        ref={anchor}
        type="button"
        className="field-tip-btn"
        aria-label={label}
        aria-describedby={pos ? id : undefined}
        onMouseEnter={show}
        onMouseLeave={hide}
        onFocus={show}
        onBlur={hide}
        onClick={() => (pos ? hide() : show())}
        onKeyDown={(e) => { if (e.key === 'Escape') hide() }}
      >
        <Info size={14} aria-hidden="true" />
      </button>
      {createPortal(
        <span
          role="tooltip"
          id={id}
          className="field-tip-pop"
          style={pos
            ? { position: 'fixed', top: pos.top, left: pos.left, right: 'auto', width: WIDTH, maxWidth: WIDTH, margin: 0, zIndex: 3000, visibility: 'visible', opacity: 1, transform: 'none' }
            : { position: 'fixed', top: 0, left: 0, right: 'auto', width: WIDTH, maxWidth: WIDTH, margin: 0, zIndex: 3000, visibility: 'hidden', opacity: 0 }}
        >
          {children}
        </span>,
        document.body,
      )}
    </span>
  )
}
