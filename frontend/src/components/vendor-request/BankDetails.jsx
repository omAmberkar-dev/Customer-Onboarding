import { useState } from "react";
import { Eye, EyeOff } from "lucide-react";
import Input from "../common/Input";
import FormSection from "./FormSection";
import useAutoVerify from "../../hooks/useAutoVerify";

// The bank details are not mandatory when the customer applies (they are asked for again when a drawdown is requested), so nothing here
// is required. An account number that is entered is looked up with FS TPI as soon as it is complete: the account's IFSC, holder name, bank and
// branch are filled in from the bank's record (only when the account is the customer's own). The IFSC and holder name can still be typed and
// are then matched against the record. Once verified, the filled-in fields are locked.
// The form's field names for what the lookup returns (the verification API's names).
const FILL_FIELDS = {
  ifsc_code: "ifsc",
  bank_name: "bankName",
  branch_name: "branchName",
  account_holder_name: "accountHolderName",
};

export default function BankDetails({ register, errors, watch, setValue, identity, lockedFields = [] }) {
  const [showAccountNumber, setShowAccountNumber] = useState(false);
  const verifiable = Boolean(identity?.available?.("BANK"));
  const failure = identity?.failure?.("BANK");
  const verified = Boolean(identity?.isVerified?.("BANK"));
  // A field is locked only while the account it belongs to is verified, so a value the customer can no longer trust can be typed again.
  const locked = (name) => verified && lockedFields.includes(name);

  // Verifies the account and writes what the bank's record gives into the form (a lookup answer carries it in "fill").
  const verifyAccount = async () => {
    const result = await identity.verify("BANK");
    const fill = result?.fill ?? {};
    Object.entries(FILL_FIELDS).forEach(([key, field]) => {
      if (fill[key]) setValue(field, fill[key], { shouldDirty: true, shouldValidate: true });
    });
  };
  // The account is looked up on its own once it is complete (no Verify button). It waits a moment after the last key, as an account number
  // can be 6 to 17 digits, so a number still being typed is not sent.
  useAutoVerify(
    identity?.keyOf?.("BANK"),
    Boolean(verifiable && identity.due("BANK") && !errors.accountNumber),
    verifyAccount,
    1000,
  );

  return (
    <FormSection id="bank-details" title="Bank Details">
      {/* The account number comes first: the IFSC, bank, branch and holder name are filled in from it. */}
      <div className="vr-grid">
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
          locked={locked("bankName")}
          label="Bank Name"
          name="bankName"
          register={register}
          error={errors.bankName}
          autoComplete="off"
        />
        <Input
          className="vr-field"
          locked={locked("branchName")}
          label="Branch Name"
          name="branchName"
          register={register}
          error={errors.branchName}
        />
        <span className="vr-field"></span>
        <Input
          className="vr-field"
          locked={locked("ifsc")}
          label="IFSC Code"
          name="ifsc"
          register={register}
          error={errors.ifsc}
        />
        <Input
          className="vr-field"
          locked={locked("accountHolderName")}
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
