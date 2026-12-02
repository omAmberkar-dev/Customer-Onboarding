import { useState } from 'react'
import { ArrowLeft, Edit3, Eye, FileText, Send } from 'lucide-react'
import Button from '../common/Button'
import Checkbox from '../common/Checkbox'
import Loader from '../common/Loader'
import { joinPhone } from '../../data/countryCodes'
import { documentTypes, splitSlot, typeMeta } from '../../data/documentTypes'
import { isVerified, roleOf } from '../../utils/keyIndividuals'
import { sectionStatus } from '../../utils/formSections'
import { newDocumentId, uploadedDocumentId } from '../../utils/documentPreview'
import { displayValue, maskAadhaar, maskAccountNumber } from '../../utils/formatters'
import TermsPolicyModal from './TermsPolicyModal'
import FormSection from './FormSection'
import { useFlags } from '../../context/flags-context'
import { cinApplies, isIndividual, isOrganization, udyamApplies } from '../../data/vendorTypes'

// Udyam applies to a registered MSME and CIN to every other status, whatever the customer type (2026-11-16: only the one the
// status calls for is submitted); the date of birth to an Individual and the year of establishment to an Organization (LAS's
// review): no empty rows for the rest.
const appliesToVendor = (key, values) =>
  (key !== 'udyamNumber' || udyamApplies(values.msmeStatus)) &&
  (key !== 'cin' || cinApplies(values.msmeStatus)) &&
  (key !== 'dateOfBirth' || isIndividual(values.vendorType)) &&
  (key !== 'yearEstablished' || isOrganization(values.vendorType)) &&
  (key !== 'legalEntityType' || isOrganization(values.vendorType))
const shownDate = (iso) => (iso ? new Date(`${iso}T00:00:00`).toLocaleDateString('en-IN', { day: 'numeric', month: 'short', year: 'numeric' }) : iso)

// The review's cards, in the order the form is filled: each is one section of the form, with its own Edit that goes to its step.
// `groups` are sub-headings inside the card (the customer details: contact, customer information, address).
const CUSTOMER_GROUPS = [
  {
    title: 'Contact',
    fields: [['Email Address', 'vendorEmail'], ['Phone Number', 'vendorPhone']],
  },
  {
    title: 'Customer Information',
    fields: [
      ['GSTIN', 'gstin'], ['Legal Name', 'vendorLegalName'], ['PAN / Tax ID', 'pan'], ['Aadhaar Number', 'aadhaar', 'aadhaar'],
      ['Phone Number', 'vendorPhone'], ['Email Address', 'vendorEmail'], ['Customer Type', 'vendorType'], ['Legal Entity Type', 'legalEntityType'],
      ['Date of Birth', 'dateOfBirth'], ['Year of Establishment', 'yearEstablished'],
      ['MSME Status', 'msmeStatus'], ['CIN', 'cin'], ['Relationship Manager', 'assignedRm'], ['Udyam No.', 'udyamNumber'],
    ],
  },
  {
    title: 'Address',
    fields: [
      ['Address', 'registeredAddress1'], ['District', 'registeredDistrict'], ['City', 'registeredCity'],
      ['State', 'registeredState'], ['Postal Code', 'registeredPostalCode'],
    ],
  },
]
const BANK_FIELDS = [
  ['Account Holder', 'accountHolderName'], ['Bank', 'bankName'], ['Branch', 'branchName'],
  ['Account Number', 'accountNumber', true], ['IFSC', 'ifsc'],
]
const DEMAT_FIELDS = [['Demat ID', 'dematId'], ['DP ID', 'dpId'], ['BO ID', 'boId'], ['Depository', 'depository']]

// Two statuses as one: incomplete when either is.
const combine = (...statuses) => {
  const missing = statuses.flatMap((status) => status.missing)
  return { state: missing.length ? 'incomplete' : statuses.every((status) => status.state === 'optional') ? 'optional' : 'complete', missing }
}

// existingDocuments is what is already uploaded ({ [typeKey]: [{ original_name }] }); `documents` are new files picked in this
// session, which replace it. unresolvedCount is how many flagged items of a returned application are still open.
// Laid out section by section, each card collapsible with its status, its Edit going to the step that fills it; then the
// declarations with Back and the submit button.
export default function ReviewRequest({ values, documents = {}, existingDocuments = {}, onPreview, register, setValue, errors, onEdit, onBack, submitting, declarationsComplete, readyToSubmit = true, isResubmission = false, unresolvedCount = 0, requiredDocuments = [] }) {
  const [termsOpen, setTermsOpen] = useState(false)
  const role = roleOf(values.legalEntityType)
  const people = values.keyIndividuals || []
  // Files held for someone, or of a type outside the six slots: "<type>@<holder>" keys.
  const baseKeys = documentTypes.map((item) => item.key)
  const heldSlots = [...new Set([...Object.keys(existingDocuments), ...Object.keys(documents)])].filter((key) => !baseKeys.includes(key) && (existingDocuments[key]?.length || documents[key]?.length))
  // A value sent back for correction and still not dealt with is marked here too.
  const { flags } = useFlags()

  // The mandatory documents not attached yet, by their names: the documents' status.
  const documentsMissing = requiredDocuments
    .filter((key) => !(documents[key]?.length || existingDocuments[key]?.length))
    .map((key) => documentTypes.find((item) => item.key === key)?.label || key)

  const handleTermsClick = (event) => {
    if (values.termsDeclaration) return
    event.preventDefault()
    setTermsOpen(true)
  }

  const acceptTerms = () => {
    setValue('termsDeclaration', true, { shouldDirty: true, shouldTouch: true, shouldValidate: true })
    setTermsOpen(false)
  }

  const edit = (step, title) => (
    <button type="button" onClick={() => onEdit(step)} className="vr-edit" aria-label={`Edit ${title.toLowerCase()}`}>
      <Edit3 size={13} aria-hidden="true" /> Edit
    </button>
  )

  const fieldRows = (fields) => (
    <dl className="vr-review">
      {fields.filter(([, key]) => appliesToVendor(key, values)).map(([label, key, masked]) => (
        <div key={key} className={`${key === 'registeredAddress1' ? 'wide' : ''} ${flags[key]?.status === 'open' ? 'flagged' : ''}`}>
          <dt>{label}{flags[key]?.status === 'open' && <span className="sr-only"> (to correct)</span>}</dt>
          <dd>
            {masked ? (masked === 'aadhaar' ? maskAadhaar(values[key]) : maskAccountNumber(values[key])) : displayValue(key === 'vendorPhone' ? joinPhone(values.vendorPhoneCode, values.vendorPhone) : key === 'dateOfBirth' ? shownDate(values[key]) : values[key])}
          </dd>
        </div>
      ))}
    </dl>
  )

  const customerStatus = combine(sectionStatus('contact', values), sectionStatus('customer', values), sectionStatus('address', values))
  const peopleStatus = sectionStatus('people', values)
  const bankStatus = sectionStatus('bank', values)
  const dematStatus = sectionStatus('demat', values)
  const documentsStatus = { state: documentsMissing.length ? 'incomplete' : 'complete', missing: documentsMissing }

  return (
    <div className="flex flex-col gap-2">
      <FormSection id="review-customer" title="Customer Details" status={customerStatus} collapsible action={edit(1, 'Customer Details')}>
        {CUSTOMER_GROUPS.map((group) => (
          <div key={group.title} className="vr-review-group">
            <h3 className="vr-review-group-title">{group.title}</h3>
            {fieldRows(group.fields)}
          </div>
        ))}
      </FormSection>

      {role && isOrganization(values.vendorType) && (
        <FormSection id="review-people" title={role.plural} status={peopleStatus} collapsible action={edit(1, role.plural)}>
          {people.length === 0 ? <p className="text-xs text-red-600">No {role.singular.toLowerCase()} added.</p> : (
            <ul className="flex flex-col gap-2">
              {people.map((person, index) => (
                <li key={index} className="rounded-lg border border-slate-200 bg-slate-50 px-3 py-2 text-xs">
                  <p className="font-bold text-navy-900">{role.singular} {index + 1}: {displayValue(person.name)}</p>
                  <p className="text-slate-600">
                    PAN {displayValue(person.pan)} {isVerified(person) ? '(verified)' : '(not verified)'} · Mobile {person.mobile ? `+91 ${person.mobile}` : '—'}
                    {person.aadhaar ? ` · Aadhaar ${maskAadhaar(person.aadhaar)}` : ''}
                  </p>
                  <p className="text-slate-600">{[person.address.addressLine1, person.address.addressLine2, person.address.addressLine3, person.address.district, person.address.city, person.address.state, person.address.pinCode].filter(Boolean).join(', ') || '—'}</p>
                </li>
              ))}
            </ul>
          )}
        </FormSection>
      )}

      <FormSection id="review-bank" title="Bank Details" status={combine(bankStatus)} collapsible action={edit(2, 'Bank Details')}>
        {fieldRows(BANK_FIELDS)}
      </FormSection>

      <FormSection id="review-demat" title="Demat Account Details" status={dematStatus} collapsible action={edit(2, 'Demat Account Details')}>
        {fieldRows(DEMAT_FIELDS)}
      </FormSection>

      <FormSection id="review-documents" title="Supporting Documents" status={documentsStatus} collapsible action={edit(3, 'Supporting Documents')}>
        <dl className="vr-review-docs">
          {documentTypes.map(({ key, label, max }) => (
            <div key={key} className="min-w-0">
              <dt className="mb-0.5 text-[11px] text-slate-500">{label}{requiredDocuments.includes(key) && <span className="ml-1 text-red-600" aria-label="Mandatory">*</span>}</dt>
              <dd className="m-0 min-w-0 text-xs font-semibold text-slate-800">
                {documents[key]?.length || existingDocuments[key]?.length ? (
                  <ul className="flex flex-col gap-1">
                    {[
                      // A one-file type shows its not-yet-uploaded file instead of the uploaded one (it replaces it); several-file types show both.
                      ...(max > 1 || !documents[key]?.length ? (existingDocuments[key] || []).map((file) => ({ id: uploadedDocumentId(file), name: file.original_name, uploaded: true, canOpen: Boolean(file.blob_name) })) : []),
                      ...(documents[key] || []).map((file, index) => ({ id: newDocumentId(key, index), name: file.name, uploaded: false })),
                    ].map((entry) => (
                      <li key={entry.id} className="flex min-w-0 items-center gap-2 rounded-md bg-slate-50 px-2 py-1">
                        <FileText size={14} className="shrink-0 text-slate-400" aria-hidden="true" />
                        <span className="min-w-0 flex-1 basis-0 truncate" title={entry.name}>{entry.name}</span>
                        <span className={`shrink-0 rounded-full px-1.5 py-0.5 text-[10px] font-bold ${entry.uploaded ? 'bg-emerald-50 text-emerald-700' : 'bg-amber-50 text-amber-700'}`}>{entry.uploaded ? 'Uploaded' : 'Not Uploaded'}</span>
                        {onPreview && (entry.uploaded ? entry.canOpen : true) && (
                          <button type="button" onClick={() => onPreview(entry.id)} aria-label={`Preview ${entry.name}`} title="Preview" className="grid size-6 shrink-0 place-items-center rounded-md text-slate-500 transition hover:bg-[#e8f1fc] hover:text-brand-700">
                            <Eye size={14} />
                          </button>
                        )}
                      </li>
                    ))}
                  </ul>
                ) : requiredDocuments.includes(key) ? <span className="text-red-600">Mandatory: Not Uploaded</span> : '—'}
              </dd>
            </div>
          ))}
        </dl>
        {heldSlots.length > 0 && (
          <ul className="mt-2 flex flex-col gap-1">
            {heldSlots.map((key) => [...(existingDocuments[key] || []).map((file) => file.original_name), ...(documents[key] || []).map((file) => file.name)].map((name) => (
              <li key={`${key}:${name}`} className="flex min-w-0 items-center gap-2 rounded-md bg-slate-50 px-2 py-1 text-xs">
                <FileText size={14} className="shrink-0 text-slate-400" aria-hidden="true" />
                <span className="shrink-0 font-semibold text-slate-700">{slotLabel(key, people)}:</span>
                <span className="min-w-0 flex-1 basis-0 truncate" title={name}>{name}</span>
              </li>
            )))}
          </ul>
        )}
      </FormSection>

      <FormSection title="Confirm Declarations">
        <div className="vr-declare">
          <div className="vr-declare-checks">
            <Checkbox label="The Provided Information Is Accurate." name="accurateDeclaration" register={register} error={errors.accurateDeclaration} />
            <Checkbox
              label="I Agree to the Customer Onboarding Terms and Policies."
              description="Open and Read the Policy to Accept."
              name="termsDeclaration"
              register={register}
              error={errors.termsDeclaration}
              onClick={handleTermsClick}
            />
          </div>
          <div className="vr-actions">
            <Button type="button" variant="secondary" className="vr-btn" onClick={onBack}><ArrowLeft size={16} /> Back</Button>
            <Button type="submit" className="vr-btn" disabled={!declarationsComplete || !readyToSubmit || submitting || unresolvedCount > 0}>
              {submitting ? <><Loader /> Sending…</> : <><Send size={16} /> {isResubmission ? 'Resubmit to LAS' : 'Send Request'}</>}
            </Button>
          </div>
        </div>
        {unresolvedCount > 0 && (
          <p role="status" className="vr-alert mt-2.5">
            {unresolvedCount} {unresolvedCount === 1 ? 'item' : 'items'} sent back by our team {unresolvedCount === 1 ? 'is' : 'are'} still waiting for your update or confirmation. Go back and fix {unresolvedCount === 1 ? 'it' : 'them'} to resubmit.
          </p>
        )}
      </FormSection>
      <TermsPolicyModal open={termsOpen} onClose={() => setTermsOpen(false)} onAccept={acceptTerms} />
    </div>
  )
}

// "Passport (Partner 2)" / "Partnership deed" / "PAN card (Authorised signatory)" for a held slot.
function slotLabel(key, people) {
  const { type, holder } = splitSlot(key)
  const label = typeMeta(type).label
  if (holder === 'signatory') return `${label} (Authorised signatory)`
  if (holder.startsWith('ki:')) {
    const index = people.findIndex((person) => String(person.pan).toUpperCase() === holder.slice(3))
    return index >= 0 ? `${label} (${people[index].name || `Person ${index + 1}`})` : label
  }
  return label
}
