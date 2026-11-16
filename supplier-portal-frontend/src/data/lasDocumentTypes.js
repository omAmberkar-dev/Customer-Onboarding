import { documentTypes } from './documentTypes'

// LAS keeps a customer's documents in SAP DMS under category C67 "Customer Documents" (Loans-Against-Securities
// docs/SAP-INTEGRATION.md, "Customer documents"). Each SAP type is the same document as one of the portal's upload types
// (documentTypes.js), and takes the same number of files (D06 up to 3, every other type 1).
export const LAS_DOCUMENT_CATEGORY = 'C67'
export const LAS_TO_PORTAL_TYPE = { D01: 'pan', D02: 'aadhaar', D03: 'gstin', D04: 'bank', D05: 'cin', D06: 'other' }
export const PORTAL_TO_LAS_TYPE = Object.fromEntries(Object.entries(LAS_TO_PORTAL_TYPE).map(([code, key]) => [key, code]))

// The portal's own name for a SAP type, so both lists read alike; a code the portal does not know keeps SAP's name.
export function lasTypeLabel(code, sapLabel) {
  const key = LAS_TO_PORTAL_TYPE[code]
  return documentTypes.find((type) => type.key === key)?.label || sapLabel || code || 'Document'
}

// Types a browser shows without running anything; any other file is offered as a download only.
export const PREVIEWABLE_TYPES = ['application/pdf', 'image/png', 'image/jpeg']
