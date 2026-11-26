import Input from '../common/Input'
import PhoneInput from '../common/PhoneInput'
import FormSection from './FormSection'
import { VERIFIED_CHIP, NOT_VERIFIED_CHIP } from './VerifyControls'

// The contact details given at signup. The email was verified then and is the login name, so it can't be changed
// here. The phone number was verified at signup (a WhatsApp code), so it shows Verified like the email and cannot be edited either
// (2026-11-26); a number the server does not know as verified stays editable, and shows Not verified.
const digitsOf = (value) => String(value ?? '').replace(/\D/g, '')
export default function ContactDetails({ register, errors, watch, setValue, verifiedPhone, serverVerified }) {
  const phone = digitsOf(watch('vendorPhone'))
  // Still the number that was saved, and (when the server reports it) the server's record says that number was verified. A server that
  // does not report it (serverVerified undefined) is read as before: the saved number was verified at signup.
  const sameNumber = Boolean(verifiedPhone?.number) && phone === digitsOf(verifiedPhone.number) && watch('vendorPhoneCode') === verifiedPhone.code
  const phoneVerified = sameNumber && serverVerified !== false
  return (
    <FormSection id="contact-details" title="Contact Details">
      <div className="vr-grid">
        <Input
          className="vr-field"
          label="Email Address"
          name="vendorEmail"
          type="email"
          register={register}
          error={errors.vendorEmail}
          locked
          required
          action={VERIFIED_CHIP}
        />
        <PhoneInput
          className="vr-field"
          label="Phone Number"
          name="vendorPhone"
          codeName="vendorPhoneCode"
          register={register}
          watch={watch}
          setValue={setValue}
          error={errors.vendorPhone}
          required
          locked={phoneVerified}
          action={phoneVerified ? VERIFIED_CHIP : NOT_VERIFIED_CHIP}
        />
      </div>
    </FormSection>
  )
}
