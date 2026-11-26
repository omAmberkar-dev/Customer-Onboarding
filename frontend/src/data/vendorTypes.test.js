import { describe, expect, it } from 'vitest'
import { ageOn, cinApplies, dateOfBirthProblem, isoDate, latestBirthDate, mandatoryDocumentKeys, mandatoryDocumentsMessage, udyamApplies } from './vendorTypes'
import { vendorRequestSchema } from '../schemas/vendorRequestSchema'

// The customer-type rules of LAS's Customer Creation Request (vendor-request-rules.mjs, 2026-11-02 to 2026-11-15) as the portal's
// onboarding form applies them.
const ORGANIZATION = {
  vendorLegalName: 'Osprey Security Solutions Private Limited', vendorPhoneCode: '+91', vendorPhone: '9876543210', vendorEmail: 'a@b.test',
  vendorType: 'Organization', legalEntityType: 'Private limited company', dateOfBirth: '', yearEstablished: '2014', currency: 'INR', registrationNumber: 'R-1', msmeStatus: 'Not registered',
  assignedRm: '', udyamNumber: '', registeredAddress1: '12 Marine Drive', registeredDistrict: 'Mumbai', registeredCity: 'Mumbai',
  registeredState: 'Maharashtra', registeredPostalCode: '400020', pan: 'AABCO1234F', gstin: '27AABCO1234F1Z5', aadhaar: '',
  cin: 'U74999MH2014PTC123456', dematId: '', dpId: '', boId: '', depository: '', accountHolderName: 'Osprey', bankName: 'HDFC Bank',
  branchName: 'Fort', accountNumber: '123456789012', confirmAccountNumber: '123456789012', ifsc: 'HDFC0001234',
  accurateDeclaration: true, termsDeclaration: true,
}
const INDIVIDUAL = { ...ORGANIZATION, vendorType: 'Individual', yearEstablished: '', gstin: '', aadhaar: '2345 6789 0123', dateOfBirth: '1990-04-12' }
const errorsOf = (values) => Object.fromEntries((vendorRequestSchema.safeParse(values).error?.issues || []).map((issue) => [issue.path[0], issue.message]))

describe('customer type rules', () => {
  it('lets the MSME status alone choose between the Udyam number and the CIN, for every customer type (2026-11-16)', () => {
    for (const type of ['Organization', 'Individual', '']) {
      expect(cinApplies('Registered', type)).toBe(false)
      expect(udyamApplies('Registered')).toBe(true)
      expect(cinApplies('Not registered', type)).toBe(true)
      expect(cinApplies('Not applicable', type)).toBe(true)
    }
    expect(udyamApplies('Not registered')).toBe(false)
    expect(udyamApplies('Not applicable')).toBe(false)
    // Before a status is chosen, neither is asked for.
    expect(cinApplies('')).toBe(false)
    expect(udyamApplies('')).toBe(false)
  })

  it('reads dates and ages as LAS does, an Individual being at least 21', () => {
    expect(isoDate('12-04-1990')).toBe('1990-04-12')
    expect(isoDate('12/04/1990')).toBe('1990-04-12')
    expect(isoDate('1990-02-30')).toBe('')
    expect(ageOn('2005-11-17', '2026-11-16')).toBe(20)
    expect(dateOfBirthProblem('2005-11-16', '2026-11-16')).toBe('')
    expect(dateOfBirthProblem('2005-11-17', '2026-11-16')).toBe('The customer must be at least 21 years old')
    expect(dateOfBirthProblem('2030-01-01', '2026-11-16')).toBe('The date of birth cannot be in the future')
    expect(dateOfBirthProblem('soon', '2026-11-16')).toBe('Enter a valid date of birth')
    expect(latestBirthDate(new Date(2026, 10, 16))).toBe('2005-11-16')
  })

  it('makes the PAN card mandatory for an Organization and the Aadhaar card for an Individual, neither before a type is chosen (2026-11-17)', () => {
    expect(mandatoryDocumentKeys('Organization')).toEqual(['pan', 'gstin'])
    // An Organization of legal entity type Other is not asked for a PAN card.
    expect(mandatoryDocumentKeys('Organization', 'Other')).toEqual(['gstin'])
    expect(mandatoryDocumentKeys('Organization', 'LLP')).toEqual(['pan', 'gstin'])
    expect(mandatoryDocumentKeys('Individual')).toEqual(['aadhaar'])
    expect(mandatoryDocumentKeys('')).toEqual([])
    expect(mandatoryDocumentsMessage(['PAN card'])).toBe('Attach the PAN card to continue: it is mandatory.')
    expect(mandatoryDocumentsMessage(['PAN card', 'Aadhaar card'])).toBe('Attach the PAN card and the Aadhaar card to continue: they are mandatory.')
  })
})

describe('the onboarding form schema', () => {
  it('accepts a complete Organization and a complete Individual', () => {
    expect(errorsOf(ORGANIZATION)).toEqual({})
    expect(errorsOf(INDIVIDUAL)).toEqual({})
  })

  it('needs a PAN, except of an Organization whose legal entity type is Other; a PAN given is still checked', () => {
    expect(errorsOf({ ...ORGANIZATION, pan: '' }).pan).toBe('PAN is required')
    expect(errorsOf({ ...INDIVIDUAL, pan: '' }).pan).toBe('PAN is required')
    expect(errorsOf({ ...ORGANIZATION, legalEntityType: 'Other', pan: '' }).pan).toBeUndefined()
    expect(errorsOf({ ...ORGANIZATION, legalEntityType: 'Other', pan: 'bad' }).pan).toBe('Enter a valid PAN, e.g. ABCDE1234F')
  })

  it('needs an Organization’s GSTIN and year of establishment, but no Aadhaar', () => {
    expect(errorsOf({ ...ORGANIZATION, gstin: '' })).toEqual({ gstin: 'GSTIN is required' })
    expect(errorsOf({ ...ORGANIZATION, yearEstablished: '' })).toEqual({ yearEstablished: 'Year of establishment is required' })
    expect(errorsOf({ ...ORGANIZATION, yearEstablished: '1700' })).toEqual({ yearEstablished: 'Enter a valid year' })
  })

  it('needs only the Udyam number of a registered MSME, Organization or Individual, and ignores a CIN left behind', () => {
    for (const base of [ORGANIZATION, INDIVIDUAL]) {
      expect(errorsOf({ ...base, msmeStatus: 'Registered', udyamNumber: 'UDYAM-MH-12-1234567', cin: '' })).toEqual({})
      expect(errorsOf({ ...base, msmeStatus: 'Registered', udyamNumber: 'UDYAM-MH-12-1234567', cin: 'STALE' })).toEqual({})
      expect(errorsOf({ ...base, msmeStatus: 'Registered', udyamNumber: '' })).toEqual({ udyamNumber: 'Udyam registration number is required' })
    }
  })

  it('needs only the CIN when not registered or not applicable, whatever the type, and ignores a Udyam number left behind', () => {
    for (const base of [ORGANIZATION, INDIVIDUAL]) {
      for (const msmeStatus of ['Not registered', 'Not applicable']) {
        expect(errorsOf({ ...base, msmeStatus, cin: '' })).toEqual({ cin: 'CIN is required' })
        expect(errorsOf({ ...base, msmeStatus, cin: 'U123' })).toEqual({ cin: 'Enter a valid 21-character CIN' })
        expect(errorsOf({ ...base, msmeStatus, udyamNumber: 'UDYAM-MH-12-1234567' })).toEqual({})
      }
    }
  })

  it('needs an Individual’s Aadhaar number, but no GSTIN or year; the date of birth is optional, and checked for age only when given (2026-11-17)', () => {
    expect(errorsOf({ ...INDIVIDUAL, aadhaar: '' })).toEqual({ aadhaar: 'Aadhaar number is required' })
    expect(errorsOf({ ...INDIVIDUAL, dateOfBirth: '' })).toEqual({})
    const young = `${new Date().getFullYear() - 20}-01-01`
    expect(errorsOf({ ...INDIVIDUAL, dateOfBirth: young })).toEqual({ dateOfBirth: 'The customer must be at least 21 years old' })
  })

  // The Demat and Bank details are optional (2026-11-20): LAS asks for them before a sanction and before a drawdown.
  const NO_DEMAT_OR_BANK = {
    dematId: '', dpId: '', boId: '', depository: '',
    accountHolderName: '', bankName: '', branchName: '', accountNumber: '', confirmAccountNumber: '', ifsc: '',
  }

  it('does not need any Demat or Bank detail', () => {
    expect(errorsOf({ ...ORGANIZATION, ...NO_DEMAT_OR_BANK })).toEqual({})
    expect(errorsOf({ ...INDIVIDUAL, ...NO_DEMAT_OR_BANK })).toEqual({})
    const missing = { ...ORGANIZATION }
    for (const key of Object.keys(NO_DEMAT_OR_BANK)) delete missing[key]
    expect(errorsOf(missing)).toEqual({})
  })

  it('still checks a Demat or Bank value that is filled in', () => {
    const base = { ...ORGANIZATION, ...NO_DEMAT_OR_BANK }
    expect(errorsOf({ ...base, ifsc: '123' })).toEqual({ ifsc: 'Enter a valid IFSC, e.g. HDFC0001234' })
    expect(errorsOf({ ...base, dematId: '1234567' })).toHaveProperty('dematId')
    expect(errorsOf({ ...base, dpId: 'ABC' })).toHaveProperty('dpId')
    expect(errorsOf({ ...base, boId: '123' })).toHaveProperty('boId')
    expect(errorsOf({ ...base, dematId: '12345678', dpId: 'IN300214', boId: '1208160012345678', depository: 'NSDL' })).toEqual({})
  })

  it('takes an account number of 6 to 17 digits, confirmed only when one is entered', () => {
    const base = { ...ORGANIZATION, ...NO_DEMAT_OR_BANK }
    const pair = (number, confirm = number) => ({ ...base, accountNumber: number, confirmAccountNumber: confirm })
    expect(errorsOf(pair('123456'))).toEqual({})
    expect(errorsOf(pair('1'.repeat(17)))).toEqual({})
    expect(errorsOf(pair('12345'))).toHaveProperty('accountNumber')
    expect(errorsOf(pair('1'.repeat(18)))).toHaveProperty('accountNumber')
    expect(errorsOf(pair('1234567', ''))).toEqual({ confirmAccountNumber: 'Confirm the account number' })
    expect(errorsOf(pair('1234567', '7654321'))).toEqual({ confirmAccountNumber: 'The account numbers do not match' })
    // No account number: nothing to confirm, so a stray confirmation is ignored.
    expect(errorsOf(pair('', '1234567'))).toEqual({})
  })
})

describe('legal entity type', () => {
  it('is required of an Organization only', () => {
    expect(errorsOf({ ...ORGANIZATION, legalEntityType: '' }).legalEntityType).toBe('Legal entity type is required')
    expect(errorsOf(ORGANIZATION).legalEntityType).toBeUndefined()
    expect(errorsOf({ ...INDIVIDUAL, legalEntityType: '' }).legalEntityType).toBeUndefined()
  })
})
