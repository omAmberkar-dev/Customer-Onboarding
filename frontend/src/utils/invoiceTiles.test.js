import { describe, expect, it } from 'vitest'
import { invoiceTiles } from './invoiceTiles'

// The Dashboard's invoice tiles: LAS's Invoicing report's three figures, counted from the invoices LAS issued (2026-11-23), and never a 0 for "could not read".
const inv = (...rows) => ({ invoicesAvailable: true, statusAvailable: true, invoices: rows.map(([amount, flows, currency = 'INR']) => ({ amount, flows, currency })) })

describe('invoiceTiles', () => {
  it('counts the invoices, adds their amounts in paise and adds the flows behind them', () => {
    expect(invoiceTiles(inv([1000, 2], [250.5, 1], [0.1, 1], [0.2, 3]))).toEqual({ total: 4, amount: 1250.8, currency: 'INR', flows: 7 })
  })

  it('is a real zero for a customer with no invoice yet', () => {
    expect(invoiceTiles(inv())).toEqual({ total: 0, amount: 0, currency: 'INR', flows: 0 })
  })

  it('is null, never 0, when the list could not be read', () => {
    const none = { total: null, amount: null, currency: 'INR', flows: null }
    expect(invoiceTiles(null)).toEqual(none)
    expect(invoiceTiles(undefined)).toEqual(none)
    expect(invoiceTiles(inv([5, 1]), true)).toEqual(none)
    expect(invoiceTiles({ invoicesAvailable: false, invoices: [] })).toEqual(none)
    expect(invoiceTiles({ invoices: 'x' })).toEqual(none)
  })

  it('has no flow count when an older LAS sends none, but still counts the invoices and their amount', () => {
    expect(invoiceTiles({ invoicesAvailable: true, invoices: [{ amount: 10 }, { amount: 5 }] })).toEqual({ total: 2, amount: 15, currency: 'INR', flows: null })
    expect(invoiceTiles(inv([10, 1], [5, undefined])).flows).toBeNull()
  })

  it('has no single amount for invoices in more than one currency', () => {
    expect(invoiceTiles(inv([10, 1, 'INR'], [5, 1, 'USD']))).toEqual({ total: 2, amount: null, currency: 'INR', flows: 2 })
  })
})
