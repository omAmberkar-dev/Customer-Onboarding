import { Check, CheckCircle2, Circle } from 'lucide-react'
import { FORM_STEPS } from '../../utils/constants'
import { sectionStatus, statusText, stepSections } from '../../utils/formSections'

const SHOWN_MISSING = 3
const goTo = (id) => document.getElementById(id)?.scrollIntoView({ behavior: 'smooth', block: 'start' })

// The progress panel beside the form on a wide screen: the share of steps done and the steps stacked, each marked
// Completed, In Progress or Not Started (Needs Correction on a returned application). Under each step are its sections (the checklist that used to
// sit in a box on the right): ready, still to fill, or optional, following the values live. Click a step to go back to it, or on to the next;
// click a section of the current step to jump to it. Hidden on narrow screens, where the horizontal step bar above the form takes over.
export default function StepAside({ step, flaggedSteps = [], onSelect, values = {} }) {
  const percent = Math.round(((step - 1) / FORM_STEPS.length) * 100)
  return (
    <aside className="vr-aside" aria-label="Application Progress">
      <div className="vr-aside-top"><span>Application Progress</span><b>{percent}%</b></div>
      <div className="vr-aside-bar" role="progressbar" aria-valuemin={0} aria-valuemax={100} aria-valuenow={percent} aria-label="Application Progress">
        <i style={{ width: `${percent}%` }} />
      </div>
      <ol className="vr-aside-steps">
        {FORM_STEPS.map((item) => {
          const done = item.id < step
          const active = item.id === step
          const flagged = flaggedSteps.includes(item.id)
          const status = flagged ? 'Needs Correction' : done ? 'Completed' : active ? 'In Progress' : 'Not Started'
          const sections = stepSections(item.id, values).map((section) => ({ ...section, status: sectionStatus(section.key, values) }))
          return (
            <li key={item.id} className={`${done ? 'done' : active ? 'active' : ''} ${flagged ? 'flagged' : ''}`} aria-current={active ? 'step' : undefined}>
              <button type="button" className="vr-step-btn" onClick={() => onSelect?.(item.id)} disabled={!onSelect || item.id > step + 1}>
                <i>{done ? <Check size={16} aria-hidden="true" /> : item.id}</i>
                <div>
                  <strong>{item.title}</strong>
                  <small>{status}</small>
                </div>
              </button>
              {sections.length > 0 && (
                <ul className="vr-aside-sections" aria-label={`${item.title} checklist`}>
                  {sections.map(({ key, id, title, status: s }) => (
                    <li key={key} className={`is-${s.state}`}>
                      <button type="button" disabled={!active} onClick={() => goTo(id)} aria-label={`${title}: ${statusText(s)}`}>
                        {s.state === 'incomplete' || s.state === 'optional' ? <Circle size={14} aria-hidden="true" /> : <CheckCircle2 size={14} aria-hidden="true" />}
                        <span>{title}</span>
                        {/* A ready section shows only its tick; the text is for what is still to fill or optional. */}
                        {s.state !== 'complete' && s.state !== 'added' && <em>{statusText(s)}</em>}
                      </button>
                      {active && s.state === 'incomplete' && s.missing.length > 0 && (
                        <p className="vr-aside-missing">
                          {s.missing.slice(0, SHOWN_MISSING).join(', ')}{s.missing.length > SHOWN_MISSING ? ` +${s.missing.length - SHOWN_MISSING} more` : ''}
                        </p>
                      )}
                    </li>
                  ))}
                </ul>
              )}
            </li>
          )
        })}
      </ol>
    </aside>
  )
}
