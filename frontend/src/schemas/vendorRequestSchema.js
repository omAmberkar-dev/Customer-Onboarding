import { z } from 'zod'
import { phoneRuleFor } from '../data/countryCodes'
import { DEMAT_RULES, dematText } from '../utils/demat'
import { CIN_PATTERN, cinApplies, dateOfBirthProblem, isIndividual, isOrganization, panOptional, udyamApplies } from '../data/vendorTypes'

// The form fields that are always required, recorded as the schema below is built, so the change-request form (Edit Details) takes its
// required flags from here and cannot drift from the onboarding form (the type-dependent ones stay in superRefine).
export const REQUIRED_FORM_FIELDS = []
const required = (label, name) => {
  if (name) REQUIRED_FORM_FIELDS.push(name)
  return z.string().trim().min(1, `${label} is required`)
}
export const vendorRequestSchema = z.object({
  vendorLegalName: required('Customer legal name', 'vendorLegalName'), vendorPhoneCode: required('Country code'), vendorPhone: required('Phone number', 'vendorPhone'),vendorEmail: required('Email address', 'vendorEmail').email('Enter a valid email address'), vendorType: required('Customer type', 'vendorType'), legalEntityType: z.string().optional(), keyIndividuals: z.array(z.any()).optional(), dateOfBirth: z.string().optional(), yearEstablished: z.string().optional(), currency: required('Currency', 'currency'), msmeStatus: required('MSME status', 'msmeStatus'), assignedRm: z.string().optional(), udyamNumber: z.string().optional(),
  registeredAddress1: required('Address', 'registeredAddress1'), registeredDistrict: required('District', 'registeredDistrict'), registeredCity: required('City', 'registeredCity'), registeredState: required('State', 'registeredState'), registeredPostalCode: required('Postal code', 'registeredPostalCode'),
  pan: z.string().trim(), gstin: z.string().optional(), aadhaar: z.string().optional(), cin: z.string().optional(),
  dematId: z.string().optional(), dpId: z.string().optional(), boId: z.string().optional(), depository: z.string().optional(),
  // Bank details are optional (2026-11-17); each one filled in is still checked below.
  accountHolderName: z.string().optional(), bankName: z.string().optional(), branchName: z.string().optional(), accountNumber: z.string().optional(), confirmAccountNumber: z.string().optional(), ifsc: z.string().optional(),
  accurateDeclaration: z.boolean(), termsDeclaration: z.boolean(),
}).superRefine((data, ctx) => {
  const add = (path, message) => ctx.addIssue({ code: 'custom', path: [path], message })
  if (udyamApplies(data.msmeStatus) && !data.udyamNumber?.trim()) add('udyamNumber', 'Udyam registration number is required')
  // The PAN is required, except of an Organization whose legal entity type is Other; one given is always checked.
  if (!data.pan && !panOptional(data.vendorType, data.legalEntityType)) add('pan', 'PAN is required')
  else if (data.pan && !/^[A-Z]{5}[0-9]{4}[A-Z]$/.test(data.pan)) add('pan', 'Enter a valid PAN, e.g. ABCDE1234F')
  if (!/^\d{6}$/.test(data.registeredPostalCode)) add('registeredPostalCode', 'Enter a valid 6-digit PIN code')
  if (data.gstin?.trim() && !/^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z]$/.test(data.gstin)) add('gstin', 'Enter a valid 15-character GSTIN')
  // What the customer type asks for, as LAS's form (vendor-request-rules.mjs): an Organization its GSTIN and year of
  // establishment (2026-11-15); an Individual its Aadhaar number, and a date of birth (optional since 2026-11-17) at least 21 years ago.
  if (isOrganization(data.vendorType)) {
    if (!data.gstin?.trim()) add('gstin', 'GSTIN is required')
    if (!data.yearEstablished?.trim()) add('yearEstablished', 'Year of establishment is required')
    if (!data.legalEntityType?.trim()) add('legalEntityType', 'Legal entity type is required')
  }
  const year = data.yearEstablished?.trim()
  if (!isIndividual(data.vendorType) && year && !(/^\d{4}$/.test(year) && +year >= 1800 && +year <= new Date().getFullYear())) add('yearEstablished', 'Enter a valid year')
  if (isIndividual(data.vendorType)) {
    if (!data.aadhaar?.replace(/\s/g, '')) add('aadhaar', 'Aadhaar number is required')
    // The date of birth is optional (2026-11-17, as LAS); given, it must be a real date at least 21 years ago.
    const birthProblem = data.dateOfBirth?.trim() ? dateOfBirthProblem(data.dateOfBirth) : ''
    if (birthProblem) add('dateOfBirth', birthProblem)
  }
  // The MSME status decides which one is asked for, for every customer type (2026-11-16): Registered the Udyam number (above),
  // any other status the CIN. The one not asked for is not validated (a value left from an earlier choice is dropped on submit).
  if (cinApplies(data.msmeStatus)) {
    if (!data.cin?.trim()) add('cin', 'CIN is required')
    else if (!CIN_PATTERN.test(data.cin.trim())) add('cin', 'Enter a valid 21-character CIN')
  }
  if (data.aadhaar?.trim() && !/^[2-9]\d{11}$/.test(data.aadhaar.replace(/\s/g, ''))) add('aadhaar', 'Enter a valid 12-digit Aadhaar number')
  const phoneRule = phoneRuleFor(data.vendorPhoneCode)
  if (data.vendorPhone?.trim() && !phoneRule.pattern.test(data.vendorPhone.replace(/\s/g, ''))) add('vendorPhone', phoneRule.message)
  if (data.ifsc?.trim() && !/^[A-Z]{4}0[A-Z0-9]{6}$/.test(data.ifsc.trim())) add('ifsc', 'Enter a valid IFSC, e.g. HDFC0001234')
  const account = data.accountNumber?.trim()
  if (account && !/^\d{6,17}$/.test(account)) add('accountNumber', 'Enter a valid 6–17 digit account number (digits only)')
  // An account number given must be typed twice and match; none given, nothing to confirm (a stray confirmation is ignored).
  if (account && !data.confirmAccountNumber?.trim()) add('confirmAccountNumber', 'Confirm the account number')
  else if (account && data.confirmAccountNumber.trim() !== account) add('confirmAccountNumber', 'The account numbers do not match')
  Object.entries(DEMAT_RULES).forEach(([name, [pattern, message]]) => { if (dematText(data[name]) && !pattern.test(dematText(data[name]))) add(name, message) })
  // Every demat field is optional (2026-11-17, as LAS): no depository is required beside an ID.
})
