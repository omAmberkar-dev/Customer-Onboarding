import FieldTip from './FieldTip'
import { useState } from 'react'
import { Eye, EyeOff } from 'lucide-react'
import { maskAadhaarInput } from '../../utils/formatters'
import FlagNote from './FlagNote'
import { VerifyMark } from '../vendor-request/VerifyControls'
import { flagClass, useFlag, useLocked } from '../../context/flags-context'

// One field that groups what is typed or pasted into three sets of four digits ("1234 5678 9012").
// The value kept in the form carries the spaces; strip them before sending it anywhere.
// The digits are hidden (dots) until the eye is pressed; `verify` ('busy' | 'verified') shows the check's state inside the box, left of the eye.
export default function AadhaarInput({ tooltip, label, name, register, error, alert, required, action, verify, className = '' }) {
  const field = register(name)
  const errorId = error ? `${name}-error` : undefined
  const flag = useFlag(name)
  const locked = useLocked(name)
  const [revealed, setRevealed] = useState(false)

  const handleChange = (event) => {
    maskAadhaarInput(event.target)
    field.onChange(event)
  }

  return (
    <div className={`relative ${className}`}>
      <label className="mb-1.5 block text-[13px] font-semibold text-navy-900" htmlFor={name}>
        {label}{required && <span className="ml-1 text-red-600" aria-hidden="true">*</span>}
      </label>
      <FieldTip name={name} tooltip={tooltip} />
      <div className={action ? 'flex items-center gap-2' : undefined}>
        <div className={`relative min-w-0 flex-1${verify ? ' has-vmark has-vmark--shifted' : ''}`}>
          <input
            id={name}
            className={`app-field min-w-0 pr-11 tracking-wider tabular-nums ${locked ? 'app-field--locked' : ''} ${flagClass(flag)}`}
            style={revealed ? undefined : { WebkitTextSecurity: 'disc' }}
            type="text"
            inputMode="numeric"
            autoComplete="off"
            placeholder="XXXX XXXX XXXX"
            maxLength={14}
            aria-invalid={Boolean(error)}
            aria-required={required}
            aria-describedby={errorId}
            {...field}
            onChange={handleChange}
            readOnly={locked}
            aria-readonly={locked || undefined}
          />
          <button
            type="button"
            onClick={() => setRevealed((shown) => !shown)}
            className="absolute inset-y-0 right-1 my-auto grid size-8 place-items-center rounded-md text-slate-500 transition hover:bg-slate-100 hover:text-navy-900"
            aria-label={revealed ? 'Hide Aadhaar number' : 'Show Aadhaar number'}
            aria-pressed={revealed}
          >
            {revealed ? <EyeOff size={16} /> : <Eye size={16} />}
          </button>
          <VerifyMark state={verify} shifted />
        </div>
        {action}
      </div>
      {alert && !error && <p className="mt-1 text-[11px] font-medium leading-4 text-amber-700" role="alert">{alert}</p>}
      {error && <p id={errorId} className="mt-1 text-[11px] font-medium text-red-600">{error.message}</p>}
      <FlagNote name={name} />
    </div>
  )
}
