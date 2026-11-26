import { describe, expect, it } from 'vitest'
import { drawdownProductLabel, productLabelOf, sanctionProductLabel } from './productType'
import { loanTypeText } from './collateral'

describe('a sanction’s Product Type', () => {
  it('is LAS by default: none sent, the bare code, or the Term Loan LAS maps it to; another product keeps its name', () => {
    for (const v of [undefined, '', 'LAS', { code: 'LAS', label: 'LAS' }, '20C', 'Term Loan']) expect(sanctionProductLabel(v)).toBe('LAS')
    expect(sanctionProductLabel('20A')).toBe('Credit Line – Regular')
  })
})

describe('the loan product as the customer reads it', () => {
  it('keeps the sanction’s Product Type as LAS, in every form LAS sends it', () => {
    expect(productLabelOf('LAS')).toBe('LAS')
    expect(productLabelOf('las ')).toBe('LAS')
    expect(productLabelOf({ code: 'LAS', label: 'LAS' })).toBe('LAS')
    expect(loanTypeText({ code: 'LAS', label: 'LAS' })).toBe('LAS')
    expect(loanTypeText('LAS')).toBe('LAS')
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
