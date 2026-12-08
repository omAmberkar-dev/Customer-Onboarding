import { STEP_FIELDS } from './constants'

// The maker/checker flags fields by the backend's column names (pan, ifsc_code, ...) and supporting documents as
// doc_<type>. The form uses its own camelCase names, so this maps one to the other.
export const FORM_FIELD_BY_KEY = {
  vendor_legal_name: 'vendorLegalName',
  contact_no: 'vendorPhone',
  vendor_type: 'vendorType',
  date_of_birth: 'dateOfBirth',
  year_established: 'yearEstablished',
  currency: 'currency',
  registration_number: 'registrationNumber',
  msme_status: 'msmeStatus',
  udyam_number: 'udyamNumber',
  assigned_rm: 'assignedRm',
  gstin: 'gstin',
  pan: 'pan',
  aadhaar_no: 'aadhaar',
  cin: 'cin',
  demat_id: 'dematId',
  dp_id: 'dpId',
  bo_id: 'boId',
  depository: 'depository',
  street: 'registeredAddress1',
  city: 'registeredCity',
  district: 'registeredDistrict',
  region: 'registeredState',
  postal_code: 'registeredPostalCode',
  account_holder_name: 'accountHolderName',
  bank_name: 'bankName',
  branch_name: 'branchName',
  bank_account_no: 'accountNumber',
  ifsc_code: 'ifsc',
}

// What the customer may edit, from the server's field rules (GET /vendors/me/field-rules, from the T040 catalogue): a flat array of
// { field_key, label, group, locked_for_customer, editable_by_customer }. `rules` is null until the route answers (or when it is
// not there), and then every mapped field counts as editable, as before. A key the rules do not list is editable too.
export function isEditableKey(key, rules) {
  if (!Array.isArray(rules)) return true
  const rule = rules.find((entry) => entry.field_key === key)
  return !rule || (Boolean(rule.editable_by_customer) && !rule.locked_for_customer)
}

export const DOCUMENT_STEP = 3
export const isDocumentKey = (key) => typeof key === 'string' && key.startsWith('doc_')
export const documentTypeOf = (key) => key.slice(4)

// Which form step a flagged form field (or document) sits on.
export function stepOfFlag(name, isDocument) {
  if (isDocument) return DOCUMENT_STEP
  const index = STEP_FIELDS.findIndex((fields) => fields.includes(name))
  return index === -1 ? 1 : index + 1
}

// A return that names no item sends the WHOLE application back (2026-12-07): the customer may edit every field LAS lists as customer-editable
// (`rejection.editable_fields`, T040) and every document, not just flagged ones. The server says so with `whole_application`; an older
// answer without it is read from the items.
export const isWholeReturn = (rejection) => Boolean(rejection) && (rejection.whole_application ?? !(rejection.items || []).length)

// What a whole-application return also lets the customer touch besides those fields: the legal entity type and the key individuals.
const WHOLE_RETURN_EXTRA_NAMES = ['legalEntityType', 'keyIndividuals']

// The form field names a whole-application return lets the customer edit (null for any other return).
export function editableNamesOf(rejection) {
  if (!isWholeReturn(rejection)) return null
  const names = new Set(WHOLE_RETURN_EXTRA_NAMES)
  for (const field of rejection.editable_fields || []) {
    const name = FORM_FIELD_BY_KEY[field.field_key]
    if (name) names.add(name)
  }
  if (names.has('vendorPhone')) names.add('vendorPhoneCode')
  if (names.has('accountNumber')) names.add('confirmAccountNumber')
  return names
}

// Turns the open return into what the form needs: { fields, documents }, each { [formFieldName | documentType]: flag }
// where a flag is { label, remarks: [string], fixed }. A return item is { field_key, field_label, remark, value_shown, fixed,
// confirmed_unchanged }: the reviewer's reason is the free-text remark (there is no reason code or label). Several items on one
// field merge into one flag.
export function buildFlags(rejection, rules = null) {
  const fields = {}
  const documents = {}
  for (const item of rejection?.items || []) {
    const document = isDocumentKey(item.field_key)
    const key = document ? documentTypeOf(item.field_key) : FORM_FIELD_BY_KEY[item.field_key]
    if (!key || (!document && !isEditableKey(item.field_key, rules))) continue // a general remark, or a field the customer cannot edit, has nothing to highlight
    const target = document ? documents : fields
    // `fixed` is the server's record that the vendor already dealt with every item on this field: changed it, or confirmed it
    // is correct as entered (saved earlier).
    const entry = (target[key] ||= { label: item.field_label, remarks: [], fixed: true })
    entry.fixed = entry.fixed && Boolean(item.fixed || item.confirmed_unchanged)
    if (item.remark) entry.remarks.push(item.remark)
  }
  return { fields, documents }
}

// The backend key to tell the server about when the vendor confirms a flagged form field is right as entered.
export const KEY_BY_FORM_FIELD = Object.fromEntries(Object.entries(FORM_FIELD_BY_KEY).map(([key, name]) => [name, key]))
