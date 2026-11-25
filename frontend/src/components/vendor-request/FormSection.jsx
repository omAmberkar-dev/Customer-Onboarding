import { useState } from 'react'
import { ChevronDown } from 'lucide-react'
import { statusText } from '../../utils/formSections'

// A section of the form in LAS's look (LAS Central's Request customer account): a heading over a thin rule (no bar before
// it), then its fields. Sections are separated by space, never by another box.
// `status` ({ state, missing }, see utils/formSections.js) shows a chip beside the heading. `collapsible` (the review) makes the
// heading a button that folds the section's body away; `defaultOpen` sets whether it starts open. `icon` is accepted and not drawn.
export default function FormSection({ id, title, description, action, status, collapsible = false, defaultOpen = true, children }) {
  const [open, setOpen] = useState(defaultOpen)
  const bodyId = id ? `${id}-body` : undefined
  const chip = status ? (
    status.missing?.length ? (
      // What is still to fill, in the form's own tooltip rather than the browser's plain one.
      <span className="field-tip field-tip--inline">
        <span className={`vr-status vr-status-${status.state}`} tabIndex={collapsible ? undefined : 0}>{statusText(status)}</span>
        <span role="tooltip" className="field-tip-pop">
          <span className="field-tip-line">Still to fill:</span>
          {status.missing.map((line) => <span key={line} className="field-tip-line">· {line}</span>)}
        </span>
      </span>
    ) : (
      <span className={`vr-status vr-status-${status.state}`}>{statusText(status)}</span>
    )
  ) : null
  const heading = (
    <>
      <h2 className="section-label">{title}</h2>
      {description && <p>{description}</p>}
    </>
  )
  return (
    <section id={id} className={`vr-section${collapsible && !open ? ' is-folded' : ''}`} aria-label={title}>
      <header className="vr-section-head">
        {collapsible ? (
          <button type="button" className="vr-section-toggle" aria-expanded={open} aria-controls={bodyId} onClick={() => setOpen((value) => !value)}>
            <div className="min-w-0">{heading}</div>
            {chip}
            <ChevronDown size={16} aria-hidden="true" className={`vr-section-chevron${open ? ' is-open' : ''}`} />
          </button>
        ) : (
          <>
            <div className="min-w-0">{heading}</div>
            {chip}
          </>
        )}
        {action}
      </header>
      {open && <div id={bodyId} className="vr-section-body">{children}</div>}
    </section>
  )
}
