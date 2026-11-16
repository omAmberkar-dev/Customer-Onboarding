import { describe, expect, it } from 'vitest'
import { applicationSteps, blocksNewApplication, emptyApplication, statusOf, validateApplication } from './loanApplications'

// Test data in the shape of LAS's application (passed on by GET /vendors/me/loan-applications), never presented as live.
const base = {
  id: '1000-55', status: '01', statusLabel: 'Pending', statusText: 'Pending', requestedAmount: 2500000, currency: 'INR', tenureMonths: 12,
  startDate: null, endDate: null, purpose: 'Working capital for the season', remarks: '', submittedAt: '2026-11-16T05:00:00Z',
  collateral: [{ security_name: 'Reliance Industries', isin: 'INE002A01018', quantity: '1000' }], sanctionNo: '', decisionRemark: '',
}
const states = (app) => applicationSteps(app).map((s) => s.state)

describe('LAS statuses', () => {
  it('labels each LAS status in the customer’s words', () => {
    expect(['01', '02', '03', '04'].map((status) => statusOf({ status }).text)).toEqual(['Pending', 'Approved', 'Rejected', 'Correction Required'])
    expect(statusOf({ status: '04', statusLabel: 'Reversed' }).text).toBe('Correction Required')
    expect(statusOf({ status: '09', statusText: 'Something new' }).text).toBe('Something new')
  })

  it('holds a new application while one is Pending or Correction Required', () => {
    expect(['01', '02', '03', '04'].map((status) => blocksNewApplication({ status }))).toEqual([true, false, false, true])
  })

  it('tracks Submitted to LAS -> Decision', () => {
    expect(applicationSteps(base).map((s) => s.label)).toEqual(['Submitted to LAS', 'Decision'])
    expect(applicationSteps(base)[0].at).toBe('2026-11-16T05:00:00Z')
    expect(states(base)).toEqual(['done', 'current'])
    expect(states({ ...base, status: '02', sanctionNo: 'SN-77' })).toEqual(['done', 'done'])
    expect(states({ ...base, status: '03' })).toEqual(['done', 'stopped'])
    const reversed = applicationSteps({ ...base, status: '04' })
    expect(reversed.map((s) => s.state)).toEqual(['done', 'current'])
    expect(reversed[1].note).toBe('LAS is correcting it')
  })
})

describe('the application form', () => {
  const valid = { ...emptyApplication(), requested_amount: '25,00,000', purpose: '  Working   capital ', collateral: [{ security_name: 'Reliance Industries', isin: 'ine002a01018', quantity: '1,000' }] }

  it('builds the payload the backend takes', () => {
    const { errors, payload } = validateApplication(valid, '2026-11-16')
    expect(errors).toEqual({})
    expect(payload).toEqual({
      requested_amount: '2500000', tenure_months: null, start_date: null, purpose: 'Working capital',
      collateral: [{ security_name: 'Reliance Industries', isin: 'INE002A01018', quantity: '1000' }], customer_remarks: null,
    })
  })

  it.each([
    [{ requested_amount: '' }, 'requested_amount', 'Enter the loan amount you need.'],
    [{ requested_amount: '0' }, 'requested_amount', 'The loan amount must be more than 0.'],
    [{ requested_amount: '10.555' }, 'requested_amount', 'The loan amount can have at most 2 decimal places.'],
    [{ tenure_months: '0' }, 'tenure_months', 'The tenure must be between 1 and 360 months.'],
    [{ tenure_months: '1.5' }, 'tenure_months', 'The tenure is a whole number of months.'],
    [{ start_date: '2026-11-15' }, 'start_date', 'The start date cannot be in the past.'],
    [{ purpose: '' }, 'purpose', 'Purpose of the loan is required.'],
    [{ purpose: 'ab' }, 'purpose', 'Purpose of the loan must be between 3 and 500 characters.'],
    [{ collateral: [] }, 'collateral', 'Add at least one security you will pledge.'],
    [{ collateral: [{ security_name: 'X Ltd', isin: 'BAD', quantity: '1' }] }, 'collateral.0.isin', 'Security 1: the ISIN must be 12 characters, like INE002A01018.'],
    [{ collateral: [{ security_name: 'X Ltd', isin: '', quantity: '-1' }] }, 'collateral.0.quantity', 'Security 1: the quantity must be more than 0.'],
    [{ collateral: [{ security_name: '', isin: '', quantity: '5' }] }, 'collateral.0.security_name', 'Security 1: name is required.'],
  ])('refuses %o', (change, field, message) => {
    const { errors, payload } = validateApplication({ ...valid, ...change }, '2026-11-16')
    expect(payload).toBeNull()
    expect(errors[field]).toBe(message)
  })

  it('accepts today as the start date', () => {
    expect(validateApplication({ ...valid, start_date: '2026-11-16', tenure_months: '12' }, '2026-11-16').payload).toMatchObject({ start_date: '2026-11-16', tenure_months: 12 })
  })
})
