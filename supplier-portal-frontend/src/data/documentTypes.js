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
