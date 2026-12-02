import FieldTip from './FieldTip'
import { DEFAULT_COUNTRY_CODE, phoneRuleFor } from '../../data/countryCodes'
import PhoneField from './PhoneField'
import FlagNote from './FlagNote'
import { VerifyMark } from '../vendor-request/VerifyControls'
import { flagClass, useFlag, useLocked } from '../../context/flags-context'

// react-hook-form wrapper around PhoneField. The country code and the number are two separate form values
// (`codeName` and `name`); join them with joinPhone() when the full number is needed.
// `verify` ('verified' | 'unverified') shows whether the number is the verified one, inside the right edge of the number box.
export default function PhoneInput({ tooltip, label, name, codeName, register, watch, setValue, error, alert, required, action, verify, locked: lockedProp = false, className = '' }) {
  const code = watch(codeName) || DEFAULT_COUNTRY_CODE
  const errorId = error ? `${name}-error` : undefined
  const flag = useFlag(name)
  const locked = useLocked(name, lockedProp)

  const handleCodeChange = (nextCode) => {
    setValue(codeName, nextCode, { shouldDirty: true })
    // Re-check what is already typed against the new country's rules.
    const current = String(watch(name) ?? '')
    if (current) setValue(name, current.slice(0, phoneRuleFor(nextCode).max), { shouldDirty: true, shouldValidate: true })
  }

  return (
    <div className={`relative ${className}`}>
      <label className="mb-1.5 block text-[13px] font-semibold text-navy-900" htmlFor={name}>
        {label}{required && <span className="ml-1 text-red-600" aria-hidden="true">*</span>}
      </label>
      <FieldTip name={name} tooltip={tooltip} />
      <input type="hidden" {...register(codeName)} />
      <div className={action ? 'flex items-center gap-2' : undefined}>
        {/* The mark sits at the right edge of the whole control, which is the number box's right edge (the code picker is on the left). */}
        <div className={`min-w-0 flex-1${verify ? ' has-vmark' : ''}`}>
        <PhoneField
          id={name}
          codeId={codeName}
          code={code}
          onCodeChange={handleCodeChange}
          inputProps={register(name)}
          onNumberReplace={(digits) => setValue(name, digits, { shouldDirty: true, shouldValidate: true })}
          invalid={Boolean(error)}
          required={required}
          describedBy={errorId}
          controlClassName={flagClass(flag)}
          locked={locked}
        />
        <VerifyMark state={verify} />
        </div>
        {action}
      </div>
      {alert && !error && <p className="mt-1 text-[11px] font-medium leading-4 text-amber-700" role="alert">{alert}</p>}
      {error && <p id={errorId} className="mt-1 text-[11px] font-medium text-red-600">{error.message}</p>}
      <FlagNote name={name} />
    </div>
  )
}
