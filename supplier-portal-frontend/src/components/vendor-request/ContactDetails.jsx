import Input from '../common/Input'
import PhoneInput from '../common/PhoneInput'
import FormSection from './FormSection'
import { VERIFIED_CHIP } from './VerifyControls'

// The contact details given at signup. The email was verified then and is the login name, so it can't be changed
// here; the phone number can. The phone number was verified at signup (a WhatsApp code), so it shows Verified like the
// email while it is still that number: edit it and the chip goes, as the new number has not been verified.
const digitsOf = (value) => String(value ?? '').replace(/\D/g, '')
export default function ContactDetails({ register, errors, watch, setValue, verifiedPhone }) {
  const phone = digitsOf(watch('vendorPhone'))
  const phoneVerified = Boolean(verifiedPhone?.number) && phone === digitsOf(verifiedPhone.number) && watch('vendorPhoneCode') === verifiedPhone.code
  return (
    <FormSection title="Contact Details">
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
          action={phoneVerified ? VERIFIED_CHIP : undefined}
        />
      </div>
    </FormSection>
  )
}
