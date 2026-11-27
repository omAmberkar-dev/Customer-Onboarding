import { describe, expect, it } from 'vitest'
import { withEarlierDrawdowns } from './drawdowns'
import { sanctionDrawdownProduct } from '../las/src/utils/productTypes'

const mine = [
  { id: 'D1', sanctionId: '9990-100151', status: '02', terms: { drawdownProduct: 'CREDIT_LINE_REGULAR' } },
  { id: 'D2', sanctionId: '9990-100200', status: '03', terms: { drawdownProduct: 'TERM_LOAN' } },
  { id: 'D3', sanctionId: '9990-100300', status: '01', terms: {} },
]

describe('the Product Type a sanction’s further drawdowns keep', () => {
  it('is the Product Type of the sanction’s earlier drawdown, in LAS’s own rule, so no other one is offered', () => {
    const data = withEarlierDrawdowns({ requests: [] }, mine)
    expect(sanctionDrawdownProduct(data.requests, '9990/100151')?.key).toBe('CREDIT_LINE_REGULAR')
  })

  it('leaves a sanction with no drawdown, or only a rejected or product-less one, free to choose', () => {
    const data = withEarlierDrawdowns({ requests: [] }, mine)
    expect(sanctionDrawdownProduct(data.requests, '9990/100200')).toBeNull()
    expect(sanctionDrawdownProduct(data.requests, '9990/100300')).toBeNull()
    expect(sanctionDrawdownProduct(data.requests, '9990/100999')).toBeNull()
  })

  it('does not count the drawdown being corrected for itself, nor repeat one LAS already sent', () => {
    expect(sanctionDrawdownProduct(withEarlierDrawdowns({ requests: [] }, mine, 'D1').requests, '9990/100151')).toBeNull()
    const sent = { requests: [{ id: 'D1', type: 'Drawdown', proposalId: '9990/100151', status: 'Approved', terms: { drawdownProduct: 'TERM_LOAN' } }] }
    expect(withEarlierDrawdowns(sent, [mine[0]])).toBe(sent)
  })
})
