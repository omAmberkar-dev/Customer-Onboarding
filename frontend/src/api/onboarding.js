// Signup and the onboarding form (draft, submit), with the form <-> backend field mapping.
import { joinPhone, splitPhone } from '../data/countryCodes'
import { aadhaarDigits, formatAadhaar } from '../utils/formatters'
import { dematText } from '../utils/demat'
import { customerTypeOf, isIndividual } from '../data/vendorTypes'
import { peopleFromApi, peopleToApi, roleOf } from '../utils/keyIndividuals'
import { API_BASE_URL, agreementError, authFetch, jsonRequest } from './client'

export async function signupVendor({ email, phone, verificationId, phoneVerificationId }) {
  const response = await fetch(`${API_BASE_URL}/vendors/signup`, jsonRequest('POST', {
    email: email.trim().toLowerCase(),
    contact_no: phone,
    verification_id: verificationId,
    phone_verification_id: phoneVerificationId,
  }))
  const body = await response.json().catch(() => null)

  if (!response.ok) {
    const error = new Error(body?.error || 'Unable to create your account. Please try again.')
    error.status = response.status
    error.code = body?.code
    throw error
  }
  return body
}

// Saves the onboarding form as it stands (partial is fine). Resolves to the vendor's refreshed record.
export async function saveOnboardingDraft(formData) {
  const response = await authFetch('/vendors/me/draft', jsonRequest('PUT', toVendorPayload(formData)))
  if (!response.ok) throw await agreementError(response, 'Unable to save your progress.')
  return response.json().catch(() => null)
}

// Submits (or resubmits) the application for review. `confirmedFields` are flagged fields the vendor checked
// and kept as they were.
export async function submitOnboarding(formData, confirmedFields = []) {
  const response = await authFetch('/vendors/me/submit', jsonRequest('POST', {
    details: toVendorPayload(formData),
    confirmed_fields: confirmedFields,
  }))
  // The error carries status and code (409 STALE_VERSION, ROUND_CLOSED, UNANSWERED_ITEMS ...); the screen words it with conflictMessage.
  if (!response.ok) throw await agreementError(response, 'Failed to submit your application. Please try again.')
  return response.json().catch(() => null)
}

// Fired after a request is sent so any open Change Requests screen refreshes immediately.

function toVendorPayload(data) {
  return {
    vendor_legal_name: data.vendorLegalName,
    contact_no: joinPhone(data.vendorPhoneCode, data.vendorPhone),
    vendor_type: data.vendorType,
    // Only an Organization has a legal entity type; an Individual's is cleared.
    legal_entity_type: (!isIndividual(data.vendorType) && data.legalEntityType) || '',
    // The partners, directors, co-parceners or trustees of an Organization whose legal entity type has them (the whole list, every save).
    keyIndividuals: !isIndividual(data.vendorType) && roleOf(data.legalEntityType) ? peopleToApi(data.keyIndividuals) : [],
    // An Individual gives a date of birth, anyone else a year of establishment (LAS's form): only the one that applies is kept.
    date_of_birth: (isIndividual(data.vendorType) && data.dateOfBirth) || null,
    year_established: (!isIndividual(data.vendorType) && data.yearEstablished) || null,
    currency: data.currency,
    registration_number: data.registrationNumber,
    msme_status: data.msmeStatus,
    udyam_number: data.udyamNumber || null,
    assigned_rm: data.assignedRm || null,
    gstin: data.gstin || null,
    pan: data.pan,
    aadhaar_no: aadhaarDigits(data.aadhaar) || null,
    cin: data.cin || null,
    demat_id: dematText(data.dematId) || null,
    dp_id: dematText(data.dpId) || null,
    bo_id: dematText(data.boId) || null,
    depository: data.depository || null,
    street: data.registeredAddress1,
    city: data.registeredCity,
    district: data.registeredDistrict,
    region: data.registeredState,
    postal_code: data.registeredPostalCode,
    account_holder_name: data.accountHolderName,
    bank_name: data.bankName,
    branch_name: data.branchName,
    bank_account_no: data.accountNumber,
    ifsc_code: data.ifsc,
  }
}

// The inverse of toVendorPayload: the vendor's stored record as the form's (camelCase) values.
export function toFormValues(vendor) {
  const { code, number } = splitPhone(vendor.contact_no)
  const text = (value) => (value == null ? '' : String(value))
  return {
    vendorEmail: text(vendor.email),
    vendorPhoneCode: code,
    vendorPhone: number,
    vendorLegalName: text(vendor.vendor_legal_name),
    vendorType: customerTypeOf(vendor.vendor_type),
    legalEntityType: text(vendor.legal_entity_type),
    keyIndividuals: peopleFromApi(vendor.keyIndividuals),
    dateOfBirth: text(vendor.date_of_birth).slice(0, 10),
    // Only a real year comes back into the form (the picker shows nothing else); 0, "0000" or a year from the future is a blank one.
    yearEstablished: /^\d{4}$/.test(text(vendor.year_established)) && +vendor.year_established >= 1800 && +vendor.year_established <= new Date().getFullYear() ? text(vendor.year_established) : '',
    currency: text(vendor.currency) || 'INR',
    registrationNumber: text(vendor.registration_number),
    msmeStatus: text(vendor.msme_status) || 'Not registered',
    udyamNumber: text(vendor.udyam_number),
    assignedRm: text(vendor.assigned_rm),
    gstin: text(vendor.gstin),
    pan: text(vendor.pan),
    aadhaar: formatAadhaar(text(vendor.aadhaar_no)),
    cin: text(vendor.cin),
    dematId: text(vendor.demat_id),
    dpId: text(vendor.dp_id),
    boId: text(vendor.bo_id),
    depository: text(vendor.depository),
    registeredAddress1: text(vendor.street),
    registeredCity: text(vendor.city),
    registeredDistrict: text(vendor.district),
    registeredState: text(vendor.region),
    registeredPostalCode: text(vendor.postal_code),
    accountHolderName: text(vendor.account_holder_name),
    bankName: text(vendor.bank_name),
    branchName: text(vendor.branch_name),
    accountNumber: text(vendor.bank_account_no),
    ifsc: text(vendor.ifsc_code),
  }
}
