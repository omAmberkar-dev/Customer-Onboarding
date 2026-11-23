import { describe, expect, it } from 'vitest'
import { servicesToCheck, verifyMessage } from './profileVerification'

const DRAFT = {
  pan: 'ABCDE1234F', gstin: '27ABCDE1234F1Z5', aadhaar_no: '', msme_status: 'Registered', udyam_number: 'UDYAM-MH-26-0012345',
  bank_account_no: '50200012345678', ifsc_code: 'HDFC0000123', account_holder_name: 'Osprey Ltd',
}
const changed = (...keys) => new Set(keys)

describe('which changed details are verified', () => {
  it('checks nothing when nothing verifiable changed', () => {
    expect(servicesToCheck(DRAFT, changed())).toEqual([])
    expect(servicesToCheck(DRAFT, changed('city', 'bank_name', 'branch_name'))).toEqual([])
  })

  it('checks a changed Aadhaar, PAN, GSTIN, Udyam number or bank account, and only when filled', () => {
    expect(servicesToCheck({ ...DRAFT, aadhaar_no: '2345 6789 0123' }, changed('aadhaar_no'))).toEqual(['AADHAAR'])
    expect(servicesToCheck(DRAFT, changed('pan', 'gstin'))).toEqual(['PAN', 'GSTIN'])
    expect(servicesToCheck(DRAFT, changed('udyam_number'))).toEqual(['UDYAM'])
    expect(servicesToCheck({ ...DRAFT, aadhaar_no: '' }, changed('aadhaar_no'))).toEqual([])
    expect(servicesToCheck({ ...DRAFT, bank_account_no: '' }, changed('bank_account_no'))).toEqual([])
  })

  it('checks the Udyam number again when the status becomes Registered, and never for another status', () => {
    expect(servicesToCheck(DRAFT, changed('msme_status'))).toEqual(['UDYAM'])
    expect(servicesToCheck({ ...DRAFT, msme_status: 'Not registered' }, changed('msme_status', 'udyam_number'))).toEqual([])
  })

  it('checks the bank account again when its IFSC or holder name changes, since it is checked against them', () => {
    expect(servicesToCheck(DRAFT, changed('ifsc_code'))).toEqual(['BANK'])
    expect(servicesToCheck(DRAFT, changed('account_holder_name'))).toEqual(['BANK'])
  })
})

describe('the message', () => {
  it('names what to verify', () => {
    expect(verifyMessage(['PAN'])).toBe('Verify the PAN before sending.')
    expect(verifyMessage(['AADHAAR', 'BANK'])).toBe('Verify the Aadhaar number and bank account number before sending.')
    expect(verifyMessage(['PAN', 'UDYAM', 'BANK'])).toBe('Verify the PAN, Udyam number and bank account number before sending.')
  })
})
