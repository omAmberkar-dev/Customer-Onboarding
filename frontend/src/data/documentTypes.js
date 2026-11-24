// Supporting documents a vendor can attach to an onboarding request. `key` is what the backend expects
// (DOCUMENT_TYPES in app.py); `max` is how many files the slot takes. Every document is optional.
export const documentTypes = [
  { key: 'pan', label: 'PAN Card', max: 1 },
  { key: 'aadhaar', label: 'Aadhaar Card', max: 1 },
  { key: 'gstin', label: 'GST Registration Certificate', max: 1 },
  { key: 'bank', label: 'Bank Account Proof', hint: 'Cancelled Cheque or Bank Statement', max: 1 },
  { key: 'cin', label: 'CIN / Certificate of Incorporation', max: 1 },
  { key: 'other', label: 'Other Supporting Documents', hint: 'Up to 3 Files', max: 3 },
]

// Labels of every document type id shared with LAS (generated from backend/portal/services/document_requirements.json, "types").
export const TYPE_LABELS = {
  pan: "PAN card",
  aadhaar: "Aadhaar card",
  passport: "Passport",
  driving_licence: "Driving licence",
  voter_id: "Voter ID",
  signature_verification: "Banker signature verification",
  udyam_certificate: "Udyam MSME certificate",
  gstin: "GST registration certificate",
  shop_establishment_licence: "Shop and establishment licence",
  partnership_deed: "Partnership deed",
  registration_certificate: "Registration certificate",
  authority_letter: "Authority letter from partners",
  llp_resolution: "LLP resolution",
  memorandum_articles: "Memorandum and Articles of Association",
  cin: "CIN / certificate of incorporation",
  board_resolution: "Board resolution",
  huf_declaration: "HUF letter signed by all co-parceners",
  huf_ca_letter: "CA-certified letter confirming all co-parceners",
  huf_authorisation_letter: "HUF authorisation letter signed by all co-parceners",
  huf_bank_statement: "Bank statement of the HUF (address proof)",
  trust_deed: "Trust deed",
  trust_resolution: "Trust resolution",
  bank: "Bank account proof",
  field_investigation_report: "Field investigation report",
  other: "Other supporting document",
}

// One type's label and file limit; a type that is not one of the six form slots takes one file.
export const typeMeta = (type) => documentTypes.find((item) => item.key === type) || { key: type, label: TYPE_LABELS[type] || type, max: 1 }

// A document slot is a type plus who it is about (the holder: "" the customer itself, "signatory", or "ki:<PAN>"). Its key is the bare type
// for the customer's own slot, so everything keyed by type keeps working, and "<type>@<holder>" for the others.
export const slotKey = (type, holder = '') => (holder ? `${type}@${holder}` : type)
export const splitSlot = (key) => {
  const at = String(key).indexOf('@')
  return at < 0 ? { type: key, holder: '' } : { type: key.slice(0, at), holder: key.slice(at + 1) }
}

export const DOCUMENT_ACCEPT = '.pdf,.jpg,.jpeg,.png'
export const DOCUMENT_MAX_BYTES = 5 * 1024 * 1024
export const DOCUMENT_EXTENSIONS = ['.pdf', '.jpg', '.jpeg', '.png']

// Returns a message when the file cannot be attached, otherwise ''.
export function documentProblem(file) {
  const name = file.name.toLowerCase()
  if (!DOCUMENT_EXTENSIONS.some((extension) => name.endsWith(extension))) return `${file.name}: Only PDF, JPG or PNG Files Are Accepted.`
  if (file.size > DOCUMENT_MAX_BYTES) return `${file.name}: Each File Must Be 5 MB or Smaller.`
  if (file.size === 0) return `${file.name}: The File Is Empty.`
  return ''
}
