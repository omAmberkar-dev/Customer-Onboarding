import { useState } from 'react'
import { Eye, EyeOff } from 'lucide-react'
import Input from '../common/Input'
import FormSection from './FormSection'

export default function BankDetails({ register, errors }) {
  const [showAccountNumber, setShowAccountNumber] = useState(false)

  return (
    <FormSection title="Bank Details">
      {/* LAS's order: holder, bank and IFSC on the first line; the account number, its confirmation and the branch on the next. */}
      <div className="vr-grid">
        <Input
          className="vr-field"
          label="Account Holder Name"
          name="accountHolderName"
          register={register}
          error={errors.accountHolderName}
          autoComplete="off"
        />
        <Input
          className="vr-field"
          label="Bank Name"
          name="bankName"
          register={register}
          error={errors.bankName}
          autoComplete="off"
        />
        <Input
          className="vr-field"
          label="IFSC Code"
          name="ifsc"
          register={register}
          error={errors.ifsc}
          hint="11 characters"
        />
        <Input
          className="vr-field"
          label="Account Number"
          name="accountNumber"
          type={showAccountNumber ? 'text' : 'password'}
          inputMode="numeric"
          register={register}
          error={errors.accountNumber}
          autoComplete="new-password"
          endAdornment={(
            <button
              type="button"
              onClick={() => setShowAccountNumber((current) => !current)}
              className="interactive-icon min-h-9 min-w-9"
              aria-label={showAccountNumber ? 'Hide Account Number' : 'Show Account Number'}
              title={showAccountNumber ? 'Hide Account Number' : 'Show Account Number'}
            >
              {showAccountNumber ? <EyeOff size={17} /> : <Eye size={17} />}
            </button>
          )}
        />
        {/* Typed again, never pasted, so a slip in either entry shows up. Stays masked while the first one is. */}
        <Input
          className="vr-field"
          label="Confirm Account Number"
          name="confirmAccountNumber"
          type={showAccountNumber ? 'text' : 'password'}
          inputMode="numeric"
          register={register}
          error={errors.confirmAccountNumber}
          autoComplete="new-password"
          onPaste={(event) => event.preventDefault()}
          onDrop={(event) => event.preventDefault()}
        />
        <Input className="vr-field" label="Branch Name" name="branchName" register={register} error={errors.branchName} />
      </div>
    </FormSection>
  )
}
