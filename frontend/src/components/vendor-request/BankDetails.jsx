import { useState } from 'react'
import { Eye, EyeOff } from 'lucide-react'
import Input from '../common/Input'
import FormSection from './FormSection'
import { VERIFIED_CHIP, VerifyButton } from './VerifyControls'

// The bank details are not mandatory when the customer applies (they are asked for again when a drawdown is requested), so nothing here
// is required. An account number that is entered is verified with FS TPI, against the holder name, IFSC and PAN entered with it.
export default function BankDetails({ register, errors, watch, identity }) {
  const [showAccountNumber, setShowAccountNumber] = useState(false)
  const accountDigits = String(watch?.('accountNumber') ?? '').replace(/\D/g, '')
  const verifiable = Boolean(identity?.available?.('BANK'))
  const failure = identity?.failure?.('BANK')
  const needsVerify = verifiable && accountDigits && identity.pending.includes('BANK') ? 'Verify the Bank Account Number to continue.' : undefined

  return (
    <FormSection id="bank-details" title="Bank Details">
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
        />
        <Input
          className="vr-field"
          label="Account Number"
          name="accountNumber"
          type={showAccountNumber ? 'text' : 'password'}
          inputMode="numeric"
          register={register}
          error={errors.accountNumber || (failure ? { message: failure } : undefined)}
          alert={needsVerify}
          autoComplete="new-password"
          action={verifiable ? (identity.isVerified('BANK') ? VERIFIED_CHIP : (
            <VerifyButton onClick={() => identity.verify('BANK')} busy={identity.isBusy('BANK')} disabled={!/^\d{6,17}$/.test(accountDigits)} label="Verify Bank Account Number" />
          )) : undefined}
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
