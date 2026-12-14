import { describe, expect, it } from 'vitest'
import { facilityStatus, filterFacilities, tenorBucket, totals } from './facilities'

// LAS's Drawdown Workbench rules (its pages/loans/loanRules.js), as the portal reads them.
describe('facilities (Drawdown Workbench)', () => {
  const dates = (startDate, endDate) => ({ startDate, endDate })

  it('buckets a facility by its tenor, in LAS’s bands', () => {
    expect(tenorBucket(dates('2026-01-01', '2026-03-01'))).toBe('01-03 MO')
    expect(tenorBucket(dates('2026-01-01', '2026-06-01'))).toBe('03-06 MO')
    expect(tenorBucket(dates('2026-01-01', '2026-12-01'))).toBe('06-12 MO')
    expect(tenorBucket(dates('2026-12-10', '2029-12-09'))).toBe('1-3 YR')
    expect(tenorBucket(dates('2026-12-10', '2031-12-09'))).toBe('3-5 YR')
    expect(tenorBucket(dates('2026-12-10', '2999-12-31'))).toBe('5+ YR')
    expect(tenorBucket(dates('', ''))).toBe('')
  })

  it('reads the status from the end date: expiring within 90 days, expired after it', () => {
    const today = '2026-12-14'
    expect(facilityStatus({ endDate: '2029-12-09' }, today)).toBe('active')
    expect(facilityStatus({ endDate: '2027-03-14' }, today)).toBe('expiring') // 90 days left
    expect(facilityStatus({ endDate: '2027-03-15' }, today)).toBe('active') // 91 days left
    expect(facilityStatus({ endDate: '2026-12-14' }, today)).toBe('expiring') // ends today: still usable
    expect(facilityStatus({ endDate: '2026-12-13' }, today)).toBe('expired')
    expect(facilityStatus({ endDate: '' }, today)).toBe('active')
  })

  it('adds up INR facilities only, but counts every facility', () => {
    const list = [
      { sanctionedAmount: 100, drawnAmount: 40, availableAmount: 60, currency: 'INR' },
      { sanctionedAmount: 50, drawnAmount: 0, availableAmount: 50 },
      { sanctionedAmount: 999, drawnAmount: 999, availableAmount: 0, currency: 'USD' },
    ]
    expect(totals(list)).toEqual({ facilities: 3, limit: 150, utilised: 40, available: 110, utilisationPct: (40 / 150) * 100 })
    expect(totals([])).toMatchObject({ facilities: 0, limit: 0, utilisationPct: 0 })
  })

  it('filters by search text, facility no, company code, status and bucket', () => {
    const list = [
      { id: 'PRP-A', sanctionNo: '100411', companyCode: '9990', productType: { label: 'Term Loan' }, startDate: '2026-12-10', endDate: '2029-12-09' },
      { id: 'PRP-B', sanctionNo: '100422', companyCode: '1000', productType: { label: 'Credit Line' }, startDate: '2026-12-10', endDate: '2031-12-09' },
    ]
    expect(filterFacilities(list, { facilityNo: '1004' })).toHaveLength(2)
    expect(filterFacilities(list, { facilityNo: '100422' }).map((s) => s.id)).toEqual(['PRP-B'])
    expect(filterFacilities(list, { query: 'term' }).map((s) => s.id)).toEqual(['PRP-A'])
    expect(filterFacilities(list, { query: 'prp-b' }).map((s) => s.id)).toEqual(['PRP-B'])
    expect(filterFacilities(list, { company: '9990' }).map((s) => s.id)).toEqual(['PRP-A'])
    expect(filterFacilities(list, { bucket: '3-5 YR' }).map((s) => s.id)).toEqual(['PRP-B'])
    expect(filterFacilities(list, { status: 'expired' })).toHaveLength(0)
  })
})
