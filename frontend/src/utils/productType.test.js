import { describe, expect, it } from 'vitest'
import { drawdownProductLabel, productLabelOf } from './productType'
import { loanTypeText } from './collateral'

describe('the loan product as the customer reads it', () => {
  it('reads the legacy code LAS as Term Loan, in every form LAS sends it', () => {
    expect(productLabelOf('LAS')).toBe('Term Loan')
    expect(productLabelOf('las ')).toBe('Term Loan')
    expect(productLabelOf({ code: 'LAS', label: 'LAS' })).toBe('Term Loan')
    expect(loanTypeText({ code: 'LAS', label: 'LAS' })).toBe('Term Loan')
    expect(loanTypeText('LAS')).toBe('Term Loan')
  })

  it('reads a product code, key or label as the product’s label, and keeps a description LAS gave', () => {
    expect(productLabelOf('20C')).toBe('Term Loan')
    expect(productLabelOf('20A')).toBe('Credit Line – Regular')
    expect(productLabelOf('CREDIT_LINE_TRANCHE')).toBe('Credit Line – Tranche Based')
    expect(productLabelOf({ code: 'LAS', label: 'Loan against shares' })).toBe('Loan against shares')
    expect(productLabelOf('Something else')).toBe('Something else')
    expect(productLabelOf(null)).toBe('')
  })

  it('shows the Product Type a drawdown was requested with, as chosen', () => {
    expect(drawdownProductLabel({ terms: { drawdownProduct: 'CREDIT_LINE_REGULAR' } })).toBe('Credit Line – Regular')
    expect(drawdownProductLabel({ terms: { drawdownProduct: 'TERM_LOAN' } })).toBe('Term Loan')
    expect(drawdownProductLabel({ terms: {} })).toBe('')
    expect(drawdownProductLabel({})).toBe('')
  })
})
