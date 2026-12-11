import { Banknote, ClipboardCheck, FileText, Landmark, ShieldCheck, User, Wallet } from 'lucide-react'

// LAS's record pop-up building blocks (Loans-Against-Securities src/modals/details/detailsGrid.jsx), so the portal's sanction pop-up reads exactly
// like LAS's: a summary strip, then titled sections of label / value pairs. The styles are LAS's own (styles/las: .detail-strip, .detail-section,
// .details-grid). A pair with no value is left out, so a pop-up lists what the record holds rather than a column of dashes.
const shown = (v) => v !== undefined && v !== null && v !== false && v !== '' && v !== '—'

// Only prose needs a whole row (remarks, a purpose, a long value); the rest wrap inside their own column.
const needsRow = (label, value) => /address|remarks|description|purpose/i.test(label) || (typeof value === 'string' && value.length > 60)

const ICONS = [
  [/payment|receipt|amount|fee|charge|invoice/i, Wallet],
  [/collateral|security|securities|pledg/i, ShieldCheck],
  [/customer|identity|partner|borrower/i, User],
  [/workflow|approval|decision|record|status|correction|returned/i, ClipboardCheck],
  [/facility|bank/i, Landmark],
  [/terms|loan|interest|sanction|drawdown|application/i, Banknote],
]

const heading = (title) => {
  const Icon = ICONS.find(([re]) => re.test(title))?.[1] || FileText
  return (
    <>
      <span className="detail-icon" aria-hidden="true"><Icon size={14} /></span>
      {title}
    </>
  )
}

export function Details({ title, entries }) {
  const kept = entries.filter(([, v]) => shown(v))
  if (!kept.length) return null
  return (
    <section className="detail-section">
      <h3>{heading(title)}</h3>
      <dl className="details-grid">
        {kept.map(([label, value, className]) => (
          <div key={label} className={[className, needsRow(label, value) && 'detail-field-wide'].filter(Boolean).join(' ')}>
            <dt>{label}</dt><dd>{value}</dd>
          </div>
        ))}
      </dl>
    </section>
  )
}

// The summary strip at the top of a record pop-up (LAS modals/details/detailsGrid.jsx strip): the few fields that name the record, on one line.
// An entry whose third value is 'lead' is the headline figure, set large. Empty values are left out, as in Details.
export function Strip({ entries }) {
  const kept = entries.filter(([, value]) => shown(value))
  if (!kept.length) return null
  return (
    <dl className="detail-strip">
      {kept.map(([label, value, className]) => (
        <div key={label} className={className}><dt>{label}</dt><dd>{value}</dd></div>
      ))}
    </dl>
  )
}

// A titled section around anything else: a table, a list, a note.
export const Section = ({ title, children }) => (
  <section className="detail-section">
    <h3>{heading(title)}</h3>
    <div className="detail-section-body">{children}</div>
  </section>
)
