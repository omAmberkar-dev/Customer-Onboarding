// The sections of the customer request, the step each is filled on, and whether it is complete. The required rules are the
// schema's (schemas/vendorRequestSchema.js), so a section shows Complete exactly when Continue would let it through.
import { cinApplies, isIndividual, isOrganization, panOptional, udyamApplies } from '../data/vendorTypes'
import { missingForPeople, roleOf } from './keyIndividuals'

const filled = (value) => String(value ?? '').trim() !== ''

// The required fields of the customer details, as the customer type and the MSME status ask for them.
function customerRequired(values) {
  const required = [
    ['vendorType', 'Customer Type'],
    ['vendorLegalName', 'Customer Legal Name'],
    ['msmeStatus', 'MSME Status'],
  ]
  // No PAN is asked of an Organization of legal entity type Other; the Transaction Currency is hidden (it keeps its INR default).
  if (!panOptional(values.vendorType, values.legalEntityType)) required.push(['pan', 'PAN'])
  if (isOrganization(values.vendorType)) {
    required.push(['gstin', 'GSTIN'], ['yearEstablished', 'Year of Establishment'], ['legalEntityType', 'Legal Entity Type'])
  }
  if (isIndividual(values.vendorType)) required.push(['aadhaar', 'Aadhaar Number'])
  if (udyamApplies(values.msmeStatus)) required.push(['udyamNumber', 'Udyam Number'])
  if (cinApplies(values.msmeStatus)) required.push(['cin', 'CIN'])
  return required
}

const ADDRESS_REQUIRED = [
  ['registeredAddress1', 'Address'],
  ['registeredDistrict', 'District'],
  ['registeredCity', 'City'],
  ['registeredState', 'State'],
  ['registeredPostalCode', 'Postal Code'],
]

const CONTACT_REQUIRED = [
  ['vendorEmail', 'Email Address'],
  ['vendorPhone', 'Phone Number'],
]

const OPTIONAL = { state: 'optional', missing: [] }

// The bank and demat fields the progress panel tracks (they are not required to send the request, but they fill their share of the bar).
const BANK_FIELDS = [
  ['accountHolderName', 'Account Holder Name'],
  ['bankName', 'Bank Name'],
  ['ifsc', 'IFSC Code'],
  ['accountNumber', 'Account Number'],
  ['branchName', 'Branch Name'],
]
const DEMAT_FIELDS = [
  ['dematId', 'Demat ID'],
  ['dpId', 'DP ID'],
  ['boId', 'BO ID'],
  ['depository', 'Depository'],
]

// How much of the Application Progress bar each step is worth (percent); inside a step, every mandatory field counts the same.
export const STEP_WEIGHTS = { 1: 45, 2: 10, 3: 40, 4: 5 }

// The share (0 to 1) of a step that is filled. The documents step counts the documents already in (`documentsDone`) beside those still missing;
// the review step has no fields: it counts once it is open (`reviewOpen`).
export function stepFraction(step, values, { documentsMissing = [], documentsDone = 0, reviewOpen = false } = {}) {
  if (step === 4) return reviewOpen ? 1 : 0
  const fields = stepSections(step, values).flatMap((section) => sectionFields(section.key, values, { documentsMissing }))
  if (step === 3) {
    const total = documentsMissing.length + documentsDone
    return total === 0 ? 1 : documentsDone / total
  }
  return fields.length ? fields.filter((field) => field.done).length / fields.length : 0
}

// The status of one section: { state: 'complete' | 'incomplete' | 'optional', missing: [what is still to fill] }.
// `documentsMissing` is the mandatory documents still to attach (the documents step); `people` is the key individuals.
export function sectionStatus(key, values, { documentsMissing = [] } = {}) {
  const missingOf = (list) => list.filter(([name]) => !filled(values[name])).map(([, label]) => label)
  if (key === 'contact') return withState(missingOf(CONTACT_REQUIRED))
  if (key === 'customer') return withState(missingOf(customerRequired(values)))
  if (key === 'address') return withState(missingOf(ADDRESS_REQUIRED))
  if (key === 'people') {
    if (!isOrganization(values.vendorType) || !roleOf(values.legalEntityType)) return { state: 'complete', missing: [] }
    const missing = missingForPeople(values.legalEntityType, values.keyIndividuals || [])
    return { state: missing.length ? 'incomplete' : 'complete', missing }
  }
  if (key === 'documents') return { state: documentsMissing.length ? 'incomplete' : 'complete', missing: documentsMissing }
  // The bank and demat details are optional: "Optional" until something is filled in, then "Added".
  if (key === 'bank') return anyFilled(values, ['accountHolderName', 'bankName', 'branchName', 'accountNumber', 'ifsc'])
  if (key === 'demat') return anyFilled(values, ['dematId', 'dpId', 'boId', 'depository'])
  return OPTIONAL
}

function withState(missing) {
  return { state: missing.length ? 'incomplete' : 'complete', missing }
}

function anyFilled(values, names) {
  return names.some((name) => filled(values[name])) ? { state: 'added', missing: [] } : OPTIONAL
}

// The mandatory fields of a section, each with whether it is filled: [{ label, done }]. The progress bar counts these. The key individuals and
// the documents are listed as what is still to add; with none left they count as one done item.
export function sectionFields(key, values, { documentsMissing = [] } = {}) {
  const listed = (list) => list.map(([name, label]) => ({ label, done: filled(values[name]) }))
  if (key === 'contact') return listed(CONTACT_REQUIRED)
  if (key === 'customer') return listed(customerRequired(values))
  if (key === 'address') return listed(ADDRESS_REQUIRED)
  if (key === 'bank') return listed(BANK_FIELDS)
  if (key === 'demat') return listed(DEMAT_FIELDS)
  if (key === 'people' || key === 'documents') {
    const status = sectionStatus(key, values, { documentsMissing })
    if (status.missing.length) return status.missing.map((label) => ({ label, done: false }))
    return key === 'documents' || status.state === 'complete' ? [{ label: key === 'documents' ? 'Documents' : 'Key Individuals', done: true }] : []
  }
  return []
}

// The wording of a section's status chip.
export function statusText(status) {
  if (status.state === 'complete') return 'Complete'
  if (status.state === 'added') return 'Added'
  if (status.state === 'optional') return 'Optional'
  return `${status.missing.length} to fill`
}

// A section counts as done when its status is complete, added or optional.
export const sectionDone = (status) => ['complete', 'added', 'optional'].includes(status.state)

// The sections of a step, in the order they are on the page: { key, id (the section's element id), title }. They are listed under their step in
// the Application Progress panel beside the form (components/vendor-request/StepAside.jsx).
export function stepSections(step, values) {
  if (step === 1) {
    const list = [
      { key: 'contact', id: 'contact-details', title: 'Contact Details' },
      { key: 'customer', id: 'customer-information', title: 'Customer Information' },
      { key: 'address', id: 'registered-address', title: 'Registered Address' },
    ]
    const role = isOrganization(values.vendorType) ? roleOf(values.legalEntityType) : null
    if (role) list.push({ key: 'people', id: 'key-individuals', title: role.plural })
    return list
  }
  if (step === 2) {
    return [
      { key: 'bank', id: 'bank-details', title: 'Bank Details' },
      { key: 'demat', id: 'demat-details', title: 'Demat Account Details' },
    ]
  }
  if (step === 3) return [{ key: 'documents', id: 'supporting-documents', title: 'Supporting Documents' }]
  return []
}
