import FormSection from './FormSection'
import AddressFields from './AddressFields'

export default function AddressDetails({ register, errors, watch, setValue, lockedFields = [] }) {
  return (
    <FormSection id="registered-address" title="Registered Address">
      <AddressFields prefix="registered" register={register} errors={errors} watch={watch} setValue={setValue} lockedFields={lockedFields} />
    </FormSection>
  )
}
