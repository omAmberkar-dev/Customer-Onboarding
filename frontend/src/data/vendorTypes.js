// Customer types (2026-10-28). A customer onboarded earlier may still hold an older type ("Private limited company");
// customerTypeOf maps it onto these two the way LAS does when it creates the SAP customer: only a proprietor is a person.
export const VENDOR_TYPES = ['Individual', 'Organization']
// What kind of Organization it is (as LAS's form); it decides the key individuals and the documents asked for.
export const LEGAL_ENTITY_TYPES = ['Sole proprietorship', 'Partnership', 'LLP', 'Private limited company', 'Public limited company', 'HUF', 'Trust', 'Other']

export const customerTypeOf = (vendorType) => {
  const type = String(vendorType ?? '').trim()
  if (!type || VENDOR_TYPES.includes(type)) return type
  return /individual|proprietor/i.test(type) ? 'Individual' : 'Organization'
}

export const isOrganization = (vendorType) => String(vendorType ?? '').trim() === 'Organization'
export const isIndividual = (vendorType) => String(vendorType ?? '').trim() === 'Individual'

// The MSME status decides which one field is asked for, and required, for every customer type (2026-11-16, replacing the
// 2026-11-15 rule that an Organization always gives its CIN): a registered MSME gives its Udyam number, any other status
// ("Not registered", "Not applicable") its CIN; before a status is chosen, neither. Callers may still pass the customer type as
// a second argument; it is ignored (as cin_applies in app.py, where the MSME status itself is required).
export const cinApplies = (msmeStatus) => String(msmeStatus ?? '').trim() !== '' && msmeStatus !== 'Registered'
export const udyamApplies = (msmeStatus) => msmeStatus === 'Registered'
export const CIN_PATTERN = /^[A-Za-z0-9]{21}$/

// An Individual gives a date of birth at least MIN_AGE years ago that matches the Aadhaar record; an Organization its year of
// establishment (LAS vendor-request-rules.mjs, 2026-11-02).
export const MIN_AGE = 21
const pad = (n) => String(n).padStart(2, '0')
const isoOf = (d) => `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`

// A date as "YYYY-MM-DD", from that form or DD-MM-YYYY / DD/MM/YYYY; '' for anything else or a day that does not exist.
export function isoDate(value) {
  const v = String(value ?? '').trim()
  const m = v.match(/^(\d{4})-(\d{2})-(\d{2})/) || v.match(/^(\d{2})[-/](\d{2})[-/](\d{4})$/)
  if (!m) return ''
  const [y, mo, d] = m[1].length === 4 ? [m[1], m[2], m[3]] : [m[3], m[2], m[1]]
  const iso = `${y}-${mo}-${d}`
  const t = new Date(`${iso}T00:00:00Z`)
  return !Number.isNaN(t.getTime()) && t.toISOString().slice(0, 10) === iso ? iso : ''
}

// Whole years from a "YYYY-MM-DD" birth date to `on` (also "YYYY-MM-DD").
export function ageOn(birth, on) {
  const [by, bm, bd] = birth.split('-').map(Number)
  const [y, m, d] = on.split('-').map(Number)
  return y - by - (m < bm || (m === bm && d < bd) ? 1 : 0)
}

// An Individual's date of birth: the problem with it, or ''.
export function dateOfBirthProblem(value, today = isoOf(new Date())) {
  const birth = isoDate(value)
  if (!birth) return 'Enter a valid date of birth'
  if (birth > today) return 'The date of birth cannot be in the future'
  if (ageOn(birth, today) < MIN_AGE) return `The customer must be at least ${MIN_AGE} years old`
  return ''
}

// The latest date of birth an Individual can have (MIN_AGE years ago today): the date picker's max.
export function latestBirthDate(now = new Date()) {
  const d = new Date(now)
  d.setFullYear(d.getFullYear() - MIN_AGE)
  return isoOf(d)
}

export const BIRTH_MISMATCH_MESSAGE = 'The date of birth does not match the Aadhaar record'

// The supporting document an application cannot be submitted without (2026-11-17, as LAS): an Individual's Aadhaar card,
// an Organization's PAN card and GST certificate (2026-11-25); the rest are optional. No customer type chosen yet: none. Keys as in data/documentTypes.js;
// the backend checks the same (mandatory_document_types in portal/services/vendors.py).
// An Organization whose legal entity type is Other need not give a PAN (human, 2026-11-25): no PAN requirement, no mandatory PAN card.
export const panOptional = (vendorType, legalEntityType) => isOrganization(vendorType) && String(legalEntityType || '').trim().toLowerCase() === 'other'
export const mandatoryDocumentKeys = (vendorType, legalEntityType) => (isIndividual(vendorType) ? ['aadhaar'] : isOrganization(vendorType) ? (panOptional(vendorType, legalEntityType) ? ['gstin'] : ['pan', 'gstin']) : [])

// "Attach the PAN card and the Aadhaar card to continue: they are mandatory."
export function mandatoryDocumentsMessage(labels) {
  const names = labels.map((label) => `the ${label}`)
  const list = names.length > 1 ? `${names.slice(0, -1).join(', ')} and ${names.at(-1)}` : names[0]
  return `Attach ${list} to continue: ${names.length > 1 ? 'they are' : 'it is'} mandatory.`
}
