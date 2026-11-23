import { Check } from 'lucide-react'
import { FORM_STEPS } from '../../utils/constants'

// The progress panel beside the form on a wide screen: the share of steps done and the steps stacked, each marked
// Completed, In Progress or Not Started (Needs Correction on a returned application). Click a step to go back to it, or on to the next. Hidden on narrow screens, where
// the horizontal step bar above the form takes over.
export default function StepAside({ step, flaggedSteps = [], onSelect }) {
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
          return (
            <li key={item.id} className={`${done ? 'done' : active ? 'active' : ''} ${flagged ? 'flagged' : ''}`} aria-current={active ? 'step' : undefined}>
              <button type="button" className="vr-step-btn" onClick={() => onSelect?.(item.id)} disabled={!onSelect || item.id > step + 1}>
                <i>{done ? <Check size={16} aria-hidden="true" /> : item.id}</i>
                <div>
                  <strong>{item.title}</strong>
                  <small>{status}</small>
                </div>
              </button>
            </li>
          )
        })}
      </ol>
    </aside>
  )
}
