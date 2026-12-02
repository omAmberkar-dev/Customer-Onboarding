import { Check, CheckCircle2, Circle } from 'lucide-react'
import { FORM_STEPS } from '../../utils/constants'
import { STEP_WEIGHTS, sectionFields, sectionStatus, statusText, stepFraction, stepSections } from '../../utils/formSections'

const goTo = (id) => document.getElementById(id)?.scrollIntoView({ behavior: 'smooth', block: 'start' })

// The thin Application Progress bar under the page header; the percentage shows only on hover (or focus).
// Each step is worth a share of the bar (Customer 45, Bank 10, Documents 40, Review 5); inside it every field counts the same.
export function ProgressStrip({ step, values = {}, documentsMissing = [], documentsDone = 0 }) {
  const progress = { documentsMissing, documentsDone, reviewOpen: step === 4 }
  const percent = Math.round(FORM_STEPS.reduce((sum, item) => sum + (STEP_WEIGHTS[item.id] || 0) * stepFraction(item.id, values, progress), 0))
  return (
    <div className="vr-progress" role="progressbar" tabIndex={0} aria-valuemin={0} aria-valuemax={100} aria-valuenow={percent} aria-label="Application Progress" data-percent={`${percent}%`} style={{ '--vr-progress': `${percent}%` }}>
      <i style={{ width: `${percent}%` }} />
    </div>
  )
}

// The progress panel beside the form on a wide screen: the share of steps done and the steps stacked, each marked
// Completed, In Progress or Not Started (Needs Correction on a returned application). Under each step are its sections (the checklist that used to
// sit in a box on the right): ready, still to fill, or optional, following the values live. Click a step to go back to it, or on to the next;
// click a section of the current step to jump to it. Hidden on narrow screens, where the horizontal step bar above the form takes over.
export default function StepAside({ step, flaggedSteps = [], onSelect, values = {}, documentsMissing = [], documentsDone = 0 }) {
  // The share of the mandatory sections filled in, across every step (the optional bank and demat details do not count), read from the fields.
  const progress = { documentsMissing, documentsDone, reviewOpen: step === 4 }
  return (
    <aside className="vr-aside" aria-label="Application Steps">
      <ol className="vr-aside-steps">
        {FORM_STEPS.map((item) => {
          const active = item.id === step
          const flagged = flaggedSteps.includes(item.id)
          // Done is read from the fields: a step is Completed when every mandatory section of it is filled, wherever the customer is.
          const sections = stepSections(item.id, values).map((section) => ({ ...section, status: sectionStatus(section.key, values, { documentsMissing }) }))
          const done = !flagged && item.id !== 4 && stepFraction(item.id, values, progress) === 1
          const status = flagged ? 'Needs Correction' : done ? 'Completed' : active ? 'In Progress' : 'Not Started'
          return (
            <li key={item.id} className={`${done ? 'done' : ''} ${active ? 'active' : ''} ${flagged ? 'flagged' : ''}`} aria-current={active ? 'step' : undefined}>
              <button type="button" className="vr-step-btn" onClick={() => onSelect?.(item.id)} disabled={!onSelect}>
                <i>{done ? <Check size={16} aria-hidden="true" /> : item.id}</i>
                <div>
                  <strong>{item.title}</strong>
                  <small>{status}</small>
                </div>
              </button>
              {active && sections.length > 0 && (
                <ul className="vr-aside-sections" aria-label={`${item.title} checklist`}>
                  {sections.map(({ key, id, title, status: s }) => {
                    const fields = sectionFields(key, values, { documentsMissing })
                    // A step with one section (the documents) has no row of its own: its items sit straight under the step.
                    const merged = sections.length === 1
                    return (
                    <li key={key} className={`is-${s.state}${merged ? ' is-merged' : ''}`}>
                      {!merged && <button type="button" onClick={() => { if (!active) onSelect?.(item.id); setTimeout(() => goTo(id), active ? 0 : 150) }} aria-label={`${title}: ${statusText(s)}`}>
                        {s.state === 'incomplete' || s.state === 'optional' ? <Circle size={14} aria-hidden="true" /> : <CheckCircle2 size={14} aria-hidden="true" />}
                        <span>{title}</span>
                        {/* A ready section shows only its tick; the text is for what is still to fill or optional. */}
                        {s.state !== 'complete' && s.state !== 'added' && <em>{statusText(s)}</em>}
                      </button>}
                      {(merged ? fields.length > 0 : fields.length > 1) && (
                        <ul className="vr-aside-fields">
                          {fields.map((field) => (
                            <li key={field.label} className={field.done ? 'is-done' : ''}>
                              {field.done ? <Check size={12} aria-hidden="true" /> : <Circle size={10} aria-hidden="true" />}
                              <span>{field.label}</span>
                            </li>
                          ))}
                        </ul>
                      )}
                    </li>
                    )
                  })}
                </ul>
              )}
            </li>
          )
        })}
      </ol>
    </aside>
  )
}
