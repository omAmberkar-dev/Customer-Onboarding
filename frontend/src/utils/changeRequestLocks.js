// The details a customer may NOT ask to change through a change request (decided 2026-12-07; the same list is in LAS Central and in the
// backend, update_requests.CHANGE_REQUEST_LOCKED_FIELDS). They are shown read-only on the change-details form, whether or not a value is on
// record, and the server refuses a request that changes one.
//
// Keys are the backend's column names. This list is for CHANGE REQUESTS ONLY: the onboarding form's own locks (verified or GST-managed
// fields, a returned application's read-only fields) live elsewhere and are not touched by it. To change what a change request may touch,
// edit this one constant (and the backend's list, which is checked as well and also comes with the eligibility answer).
export const CHANGE_REQUEST_LOCKED_FIELDS = Object.freeze([
  'vendor_legal_name',
  'vendor_type',
  'year_established',
  'pan',
  'gstin',
  'msme_status',
  'cin',
  'udyam_number',
  'registration_number',
  'aadhaar_no',
  'street',
  'region',
  'postal_code',
])

// The locked keys as a Set, with any more the server names (the eligibility answer's `locked_fields`).
export const changeRequestLockedSet = (fromServer = []) => new Set([...CHANGE_REQUEST_LOCKED_FIELDS, ...(Array.isArray(fromServer) ? fromServer : [])])
