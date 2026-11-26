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
  if (udyamApplies(values.msmeStatus)) required.push(['udyamNumber', 'Udyam Registration Number'])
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

// The wording of a section's status chip.
export function statusText(status) {
  if (status.state === 'complete') return 'Complete'
  if (status.state === 'added') return 'Added'
  if (status.state === 'optional') return 'Optional'
  return `${status.missing.length} to fill`
}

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
  return []
}
