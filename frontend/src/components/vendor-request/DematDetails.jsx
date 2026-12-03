import Input from '../common/Input'
import SelectMenu from '../common/SelectMenu'
import FormSection from './FormSection'
import useAutoVerify from '../../hooks/useAutoVerify'
import { DEMAT_RULES, DEPOSITORIES, dematText } from '../../utils/demat'

// The vendor's demat account, if they have one: every field optional (2026-11-17), the depository too. Verifying the Demat ID fills in
// the DP ID, BO ID and depository (useDematVerification, kept by the page). Locked, like the vendor information, until the
// contact details are done.
export default function DematDetails({ register, errors, watch, setValue, demat, disabled = false }) {
  // The Demat ID is looked up on its own once it passes the form's check (no Verify button; it can be 8 to 16 characters, so it waits a moment
  // after the last key); one the lookup refused is not sent again until it is edited.
  const dematId = dematText(watch('dematId'))
  useAutoVerify(dematId, !disabled && DEMAT_RULES.dematId[0].test(dematId) && !demat.verified && !demat.loading && !demat.failed, demat.verify, 1000)

  return (
    <FormSection id="demat-details" title="Demat Account Details">
      <fieldset disabled={disabled} className={`vr-grid vr-fieldset ${disabled ? 'vr-dim' : ''}`}>
        <Input
          className="vr-field"
          label="Demat ID"
          name="dematId"
          register={register}
          error={errors.dematId || (demat.failed ? { message: demat.message } : undefined)}
          maxLength={20}
          autoComplete="off"
          verify={demat.verified ? 'verified' : demat.loading ? 'busy' : undefined}
        />
        <Input
          className="vr-field"
          label="Depository Participant ID (DP ID)"
          name="dpId"
          register={register}
          error={errors.dpId}
          maxLength={10}
          autoComplete="off"
        />
        <Input
          className="vr-field"
          label="Beneficial Owner ID (BO ID)"
          name="boId"
          register={register}
          error={errors.boId}
          maxLength={20}
          autoComplete="off"
        />
        <SelectMenu
          className="vr-field"
          label="Depository"
          name="depository"
          register={register}
          watch={watch}
          setValue={setValue}
          error={errors.depository}
          options={DEPOSITORIES}
          placeholder="Select Depository"
        />
      </fieldset>
    </FormSection>
  )
}
