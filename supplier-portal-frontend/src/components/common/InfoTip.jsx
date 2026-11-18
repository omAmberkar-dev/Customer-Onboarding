import { Info } from 'lucide-react'

// An info icon beside a heading or value; its text shows on hover or keyboard focus. For guidance that matters but would
// clutter the screen as a sentence (what a figure means, where to act next). Same look as a field's tip (FieldTip).
export default function InfoTip({ children, label = 'More Information' }) {
  if (!children) return null
  return (
    <span className="field-tip field-tip--inline">
      <button type="button" className="field-tip-btn" aria-label={label}>
        <Info size={14} aria-hidden="true" />
      </button>
      <span role="tooltip" className="field-tip-pop">{children}</span>
    </span>
  )
}
