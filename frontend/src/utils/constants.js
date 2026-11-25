// Shown when the PAN (which comes from the GSTIN, so it is read-only) already belongs to another vendor.
export const PAN_TAKEN_MESSAGE = 'A Customer With This PAN Is Already Registered. The PAN Comes From Your GSTIN, So Please Check the GSTIN You Entered.'

export const FORM_STEPS = [
  { id: 1, title: 'Customer', longTitle: 'Customer Details' },
  { id: 2, title: 'Bank', longTitle: 'Bank and Demat Details' },
  { id: 3, title: 'Documents', longTitle: 'Supporting Documents' },
  { id: 4, title: 'Review', longTitle: 'Review and Submit' },
]

// The fields each step checks before Continue (and the flags of a returned application land on): the customer's details, address and
// people on step 1; the bank and demat details on step 2; the documents on step 3 (DOCUMENT_STEP) and nothing else.
export const STEP_FIELDS = [
  ['vendorEmail', 'vendorPhone', 'gstin', 'pan', 'aadhaar', 'vendorLegalName', 'vendorType', 'legalEntityType', 'dateOfBirth', 'yearEstablished', 'currency', 'msmeStatus', 'cin', 'assignedRm', 'udyamNumber', 'registeredAddress1', 'registeredDistrict', 'registeredCity', 'registeredState', 'registeredPostalCode'],
  ['accountHolderName', 'bankName', 'branchName', 'accountNumber', 'confirmAccountNumber', 'ifsc', 'dematId', 'dpId', 'boId', 'depository'],
  [],
]
