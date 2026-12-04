import { useState } from "react";
import { Eye, EyeOff } from "lucide-react";
import Input from "../common/Input";
import FormSection from "./FormSection";
import useAutoVerify from "../../hooks/useAutoVerify";

// The bank details are not mandatory when the customer applies (they are asked for again when a drawdown is requested), so nothing here
// is required. An account number that is entered is verified with FS TPI, against the holder name, IFSC and PAN entered with it.
export default function BankDetails({ register, errors, watch, identity, lockedFields = [] }) {
  const [showAccountNumber, setShowAccountNumber] = useState(false);
  const accountDigits = String(watch?.("accountNumber") ?? "").replace(
    /\D/g,
    "",
  );
  const verifiable = Boolean(identity?.available?.("BANK"));
  const failure = identity?.failure?.("BANK");
  // The account is checked on its own once it is complete (no Verify button): the holder name and IFSC it is checked against are needed
  // first, and an account number can be 6 to 17 digits, so it waits a moment after the last key before it is sent.
  useAutoVerify(
    identity?.keyOf?.("BANK"),
    Boolean(verifiable && identity.due("BANK") && !errors.accountNumber),
    () => identity.verify("BANK"),
    1000,
  );
  const needsVerify =
    verifiable &&
    accountDigits &&
    identity.pending.includes("BANK") &&
    !identity.isBusy("BANK") &&
    !identity.complete("BANK")
      ? "Enter the Account Holder Name and IFSC Code so the Account Number can be verified."
      : undefined;

  return (
    <FormSection id="bank-details" title="Bank Details">
      {/* LAS's order: holder, bank and IFSC on the first line; the account number, its confirmation and the branch on the next. */}
      <div className="vr-grid">
        <Input
          className="vr-field"
          label="IFSC Code"
          name="ifsc"
          register={register}
          error={errors.ifsc}
        />
        <Input
          className="vr-field"
          locked={lockedFields.includes('bankName')}
          label="Bank Name"
          name="bankName"
          register={register}
          error={errors.bankName}
          autoComplete="off"
        />
        <Input
          className="vr-field"
          locked={lockedFields.includes('branchName')}
          label="Branch Name"
          name="branchName"
          register={register}
          error={errors.branchName}
        />
        <span className="vr-field"></span>
        <Input
          className="vr-field"
          label="Account Number"
          name="accountNumber"
          type={showAccountNumber ? "text" : "password"}
          inputMode="numeric"
          register={register}
          error={
            errors.accountNumber || (failure ? { message: failure } : undefined)
          }
          alert={needsVerify}
          autoComplete="new-password"
          verify={
            verifiable
              ? identity.isVerified("BANK")
                ? "verified"
                : identity.isBusy("BANK")
                  ? "busy"
                  : undefined
              : undefined
          }
          endAdornment={
            <button
              type="button"
              onClick={() => setShowAccountNumber((current) => !current)}
              className="interactive-icon min-h-9 min-w-9"
              aria-label={
                showAccountNumber
                  ? "Hide Account Number"
                  : "Show Account Number"
              }
              title={
                showAccountNumber
                  ? "Hide Account Number"
                  : "Show Account Number"
              }
            >
              {showAccountNumber ? <EyeOff size={17} /> : <Eye size={17} />}
            </button>
          }
        />
        <Input
          className="vr-field"
          locked={lockedFields.includes('accountHolderName')}
          label="Account Holder Name"
          name="accountHolderName"
          register={register}
          error={errors.accountHolderName}
          autoComplete="off"
        />
        {/* Typed again, never pasted, so a slip in either entry shows up. Stays masked while the first one is. */}
        {/* <Input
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
        />*/}
      </div>
    </FormSection>
  );
}
