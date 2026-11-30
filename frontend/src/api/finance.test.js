import { describe, expect, it } from 'vitest'
import { withFinanceDefaults } from './finance'

describe('withFinanceDefaults', () => {
  it('fills what the SAP finance answer leaves out, so the Dashboard can render', () => {
    const data = withFinanceDefaults({ onboarded: true, customerName: 'Google', payments: [], schedule: [], transactions: [], stage: 'active' })
    expect(data.summary.monthly).toEqual([])
    expect(data.summary.sanctioned).toBeNull()      // unknown, not a zero
    expect(data.facilities).toEqual([])
    expect(data.drawdowns).toEqual([])
    expect(data.available).toEqual({ flows: true, schedule: true, payments: true, allocations: true })
  })

  it('keeps what the answer does carry', () => {
    const data = withFinanceDefaults({ onboarded: true, summary: { sanctioned: 5, monthly: [{ month: '2026-09' }] }, facilities: [{ id: 1 }], available: { flows: false } })
    expect(data.summary.sanctioned).toBe(5)
    expect(data.summary.monthly).toEqual([{ month: '2026-09' }])
    expect(data.facilities).toEqual([{ id: 1 }])
    expect(data.available.flows).toBe(false)
  })

  it('leaves a customer whose loan account is not set up yet as it is', () => {
    const data = { onboarded: false, stage: 'active' }
    expect(withFinanceDefaults(data)).toBe(data)
  })
})
