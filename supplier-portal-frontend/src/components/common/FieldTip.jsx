import { CheckCircle2, Info, Undo2 } from 'lucide-react'
import { useFlags } from '../../context/flags-context'

// A small icon at the end of a field's label row; its text shows on hover or keyboard focus instead of taking a line under the field.
// Every shared field (Input, AadhaarInput, PhoneInput, SelectMenu, TextArea) renders one, so any of them takes a `tooltip` prop
// (plain text or elements). A field the maker or checker flagged also gets its status here once the customer has dealt with it:
// "Updated" after an edit, "Marked as correct" (with Undo) after confirming it, both in green.
// The field's wrapper must be position: relative; the tip sits at the right end of the label row.
export default function FieldTip({ name, tooltip }) {
  const { flags, unconfirm } = useFlags()
  const flag = name ? flags[name] : undefined
  const changed = flag?.status === 'changed'
  const confirmed = flag?.status === 'confirmed'
  if (!tooltip && !changed && !confirmed) return null
  const success = changed || confirmed
  const Icon = success ? CheckCircle2 : Info
  return (
    <span className={`field-tip ${success ? 'field-tip--success' : ''}`}>
      <button type="button" className="field-tip-btn" aria-label={success ? 'Field Status' : 'More Information'}>
        <Icon size={15} aria-hidden="true" />
      </button>
      <span role="tooltip" className="field-tip-pop">
        {changed && <span className="field-tip-line">Updated. It will be checked again when you resubmit.</span>}
        {confirmed && (
          <span className="field-tip-line">
            Marked as correct as entered.{' '}
            <button type="button" onClick={() => unconfirm(name)} className="field-tip-undo"><Undo2 size={11} aria-hidden="true" /> Undo</button>
          </span>
        )}
        {tooltip && <span className="field-tip-line">{tooltip}</span>}
      </span>
    </span>
  )
}
