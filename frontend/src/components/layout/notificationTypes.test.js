import { describe, expect, it } from 'vitest'
import { typeKeyOf, typeMeta } from './notificationTypes'

describe('the chip a notification wears', () => {
  it('shows a prepayment as a Drawdown notice in the ordinary transaction colours, not the red Collateral alert', () => {
    const chip = typeMeta(typeKeyOf({ type: 'collateral', category: 'prepayment' }))
    expect(chip.label).toBe('Drawdown')
    expect(chip.tone).not.toMatch(/red/)
  })

  it('leaves every other kind as it was: Collateral stays Collateral, Limit Monitoring keeps its own chip', () => {
    expect(typeMeta(typeKeyOf({ type: 'collateral', category: '' })).label).toBe('Collateral')
    expect(typeMeta(typeKeyOf({ type: 'email', category: 'limit' })).label).toBe('Limit Monitoring')
    expect(typeMeta(typeKeyOf({ type: 'drawdown', category: 'disbursement' })).label).toBe('Drawdown')
    expect(typeMeta(typeKeyOf({ type: 'receipt', category: 'receipt' })).label).toBe('Receipt')
  })
})
