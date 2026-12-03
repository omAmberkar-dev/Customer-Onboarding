import FieldTip from './FieldTip'
import FlagNote from './FlagNote'
import { VerifyMark } from '../vendor-request/VerifyControls'
import { flagClass, useFlag, useLocked } from '../../context/flags-context'

// `verify` ('busy' | 'verified' | 'unverified') pins that state inside the right edge of the box, left of `endAdornment` when there is one.
export default function Input({ tooltip, label, name, register, error, alert, required, action, endAdornment, verify, locked: lockedProp = false, className = '', ...props }) {
  const errorId = error ? `${name}-error` : undefined
  const flag = useFlag(name)
  const locked = useLocked(name, lockedProp)
  return (
    <div className={`relative ${className}`}>
      <label className="mb-1.5 block text-[13px] font-semibold text-navy-900" htmlFor={name}>
        {label}{required && <span className="ml-1 text-red-600" aria-hidden="true">*</span>}
      </label>
      <FieldTip name={name} tooltip={tooltip} />
      <div className={action ? 'flex items-center gap-2' : undefined}>
        <div className={`relative min-w-0 flex-1${verify ? ` has-vmark${endAdornment ? ' has-vmark--shifted' : ''}` : ''}`}>
          <input
            id={name}
            className={`app-field min-w-0 ${endAdornment ? 'pr-11' : ''} ${locked ? 'app-field--locked' : ''} ${flagClass(flag)}`}
            aria-invalid={Boolean(error)}
            aria-required={required}
            aria-readonly={locked || undefined}
            {...register(name)}
            {...props}
            readOnly={locked || props.readOnly}
          />
          {endAdornment && <div className="absolute inset-y-0 right-1 flex items-center">{endAdornment}</div>}
          <VerifyMark state={verify} shifted={Boolean(endAdornment)} />
        </div>
        {action}
      </div>
      {alert && !error && <p className="mt-1.5 text-[12px] font-medium leading-4 text-amber-700" role="alert">{alert}</p>}
      {error && <p id={errorId} className="mt-1.5 text-[12px] font-medium text-red-600">{error.message}</p>}
      <FlagNote name={name} />
    </div>
  )
}
