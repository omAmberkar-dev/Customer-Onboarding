import { CheckCircle2, Circle } from 'lucide-react'
import { isOrganization } from '../../data/vendorTypes'
import { sectionStatus, statusText } from '../../utils/formSections'
import { roleOf } from '../../utils/keyIndividuals'

const SHOWN_MISSING = 4

// The sections of a step, in the order they are on the page: { key, id (the section's element id), title }.
function sectionsOf(step, values) {
  if (step === 1) {
    const list = [
      { key: 'contact', id: 'contact-details', title: 'Contact Details' },
      { key: 'customer', id: 'customer-information', title: 'Customer Information' },
      { key: 'address', id: 'registered-address', title: 'Registered Address' },
    ]
    const role = isOrganization(values.vendorType) ? roleOf(values.legalEntityType) : null
    if (role) list.push({ key: 'people', id: 'key-individuals', title: role.plural })
    return list
  }
  if (step === 2) {
    return [
      { key: 'bank', id: 'bank-details', title: 'Bank Details' },
      { key: 'demat', id: 'demat-details', title: 'Demat Account Details' },
    ]
  }
  return []
}

const goTo = (id) => document.getElementById(id)?.scrollIntoView({ behavior: 'smooth', block: 'start' })

// A rail beside the step's fields: each section with whether it is ready, what is still to fill and a jump to it, so the
// customer always knows what is left without scrolling for it. It follows the values live (nothing is stored).
export default function StepChecklist({ step, values }) {
  const rows = sectionsOf(step, values).map((section) => ({ ...section, status: sectionStatus(section.key, values) }))
  if (!rows.length) return null
  const toFill = rows.filter((row) => row.status.state === 'incomplete').length

  return (
    <aside className="vr-rail" aria-label="Checklist">
      <h2>Checklist</h2>
      <p className="vr-rail-sum">{toFill === 0 ? 'Everything required here is filled in.' : `${toFill} ${toFill === 1 ? 'section needs' : 'sections need'} your input.`}</p>
      <ul>
        {rows.map(({ key, id, title, status }) => (
          <li key={key} className={`vr-rail-item is-${status.state}`}>
            <button type="button" onClick={() => goTo(id)}>
              {status.state === 'incomplete' || status.state === 'optional'
                ? <Circle size={16} aria-hidden="true" />
                : <CheckCircle2 size={16} aria-hidden="true" />}
              <span className="vr-rail-title">{title}</span>
              <span className="vr-rail-state">{statusText(status)}</span>
            </button>
            {status.state === 'incomplete' && status.missing.length > 0 && (
              <ul className="vr-rail-missing">
                {status.missing.slice(0, SHOWN_MISSING).map((line) => <li key={line}>{line}</li>)}
                {status.missing.length > SHOWN_MISSING && <li>+{status.missing.length - SHOWN_MISSING} more</li>}
              </ul>
            )}
          </li>
        ))}
      </ul>
    </aside>
  )
}
