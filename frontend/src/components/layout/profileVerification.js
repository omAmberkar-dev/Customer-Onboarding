import { udyamApplies } from '../../data/vendorTypes'

// Which details of a change request are checked with FS TPI, and when. Only what the customer changed is checked (the same rule as the
// backend, verification.services_changed), so an older record is never held up by a value it already had; a blank is never checked.

// The field that carries the Verify button for each service.
export const FIELD_SERVICE = { pan: 'PAN', gstin: 'GSTIN', aadhaar_no: 'AADHAAR', udyam_number: 'UDYAM', bank_account_no: 'BANK' }

const NAME = { PAN: 'PAN', GSTIN: 'GSTIN', AADHAAR: 'Aadhaar number', UDYAM: 'Udyam number', BANK: 'bank account number' }
// A bank account is verified together with its IFSC and holder name, so changing any of the three asks for a fresh check.
const BANK_FIELDS = ['bank_account_no', 'ifsc_code', 'account_holder_name']
const filled = (draft, key) => String(draft?.[key] ?? '').trim() !== ''

// The services whose value in the draft has to be verified before the request is sent.
export function servicesToCheck(draft, changedKeys) {
  const services = []
  if (changedKeys.has('pan') && filled(draft, 'pan')) services.push('PAN')
  if (changedKeys.has('gstin') && filled(draft, 'gstin')) services.push('GSTIN')
  if (changedKeys.has('aadhaar_no') && filled(draft, 'aadhaar_no')) services.push('AADHAAR')
  if (udyamApplies(draft?.msme_status) && (changedKeys.has('udyam_number') || changedKeys.has('msme_status')) && filled(draft, 'udyam_number')) services.push('UDYAM')
  if (filled(draft, 'bank_account_no') && BANK_FIELDS.some((key) => changedKeys.has(key))) services.push('BANK')
  return services
}

// The draft as the verification hook reads a form.
export const verificationValues = (draft) => ({
  pan: draft.pan, gstin: draft.gstin, aadhaar: draft.aadhaar_no, msmeStatus: draft.msme_status, udyamNumber: draft.udyam_number,
  dateOfBirth: '', accountNumber: draft.bank_account_no, ifsc: draft.ifsc_code, accountHolderName: draft.account_holder_name,
})

// "Verify the PAN and Aadhaar number before sending."
export function verifyMessage(services) {
  const names = services.map((service) => NAME[service])
  const listed = names.length > 1 ? `${names.slice(0, -1).join(', ')} and ${names[names.length - 1]}` : names[0]
  return `Verify the ${listed} before sending.`
}
