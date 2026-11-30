// @vitest-environment jsdom
import { afterEach, describe, expect, it } from 'vitest'
import { cleanup, render, screen, within } from '@testing-library/react'
import { CollateralHealth, CollateralTable } from './Collateral'
import { SanctionCard } from './LoanCards'

/*
 * Collateral from LAS (isolated test data in the shape of LAS's journey contract, never presented as live): the compact
 * table under a sanction, its pledge pills, the collateral health strip in each state, and top-up / release requests.
 */
const LINE = {
  lineNo: 1, security: 'Reliance Industries', securityClass: 'Equity', isin: 'INE002A01018', quantity: 1000, unitValue: 2500,
  value: 2500000, ltvPct: 50, maxLoanAmount: 1250000, currency: 'INR', pledgeStatus: 'Pledged', dealNo: 'D-77',
}
const SUMMARY = {
  currency: 'INR', totalValue: 2500000, eligibleLoanAmount: 1250000, sanctionedAmount: 1000000, outstanding: 800000,
  ltvPct: 32, status: 'OK', shortfallAmount: null, asOf: '2026-11-15',
}
const journey = (extra = {}) => ({ collateralAvailable: true, collateralSummary: SUMMARY, collateralRequests: [], ...extra })
// The region is named by its heading, which also carries the info tip's label and text, so match the heading's start.
const strip = () => screen.getByRole('region', { name: /^Collateral Health/ })
const cell = (row, i) => within(row).getAllByRole('cell')[i].textContent

afterEach(cleanup)

describe('Collateral table', () => {
  it('shows each security with ISIN, quantity, unit value, value, LTV, eligible amount and pledge pill', () => {
    render(<CollateralTable items={[LINE, { ...LINE, lineNo: 2, security: 'Infosys', isin: '', quantity: 200, pledgeStatus: 'Pending' }, { ...LINE, lineNo: 3, pledgeStatus: 'Released' }, { ...LINE, lineNo: 4, pledgeStatus: '' }]} />)
    const rows = within(screen.getByRole('table', { name: 'Collateral' })).getAllByRole('row').slice(1)
    expect(rows).toHaveLength(4)
    expect(cell(rows[0], 0)).toBe('Reliance IndustriesINE002A01018')
    expect([1, 2, 3, 4, 5].map((i) => cell(rows[0], i))).toEqual(['1,000', '₹2,500.00', '₹25,00,000.00', '50%', '₹12,50,000.00'])
    expect(cell(rows[1], 0)).toBe('Infosys')
    const pills = screen.getAllByText(/^(Pledged|Pending|Released)$/)
    expect(pills.map((p) => p.textContent)).toEqual(['Pledged', 'Pending', 'Released'])
    expect(pills[0].className).toContain('emerald')
    expect(pills[1].className).toContain('brand')
    expect(pills[2].className).toContain('slate')
    expect(cell(rows[3], 6)).toBe('—')
  })

  it('renders nothing when there are no lines, or LAS sent none at all', () => {
    const { container } = render(<><CollateralTable items={[]} /><CollateralTable /><CollateralTable items="oops" /></>)
    expect(container.innerHTML).toBe('')
  })

  it('sits under a sanction card, and an older LAS without collateral leaves the card as it was', () => {
    const sanction = { id: '1000-11', sanctionNo: '100411', status: 'approved', statusLabel: 'Approved', limit: 5000000, currency: 'INR', hasDocument: false }
    render(<><SanctionCard sanction={{ ...sanction, collateral: [LINE] }} onView={() => {}} /><SanctionCard sanction={{ ...sanction, id: '1000-12', sanctionNo: '100412' }} onView={() => {}} /></>)
    const [withLines, without] = screen.getAllByRole('article')
    expect(within(withLines).getByRole('table', { name: 'Collateral' })).toBeTruthy()
    expect(within(without).queryByRole('table')).toBeNull()
  })
})

describe('Collateral health', () => {
  it('OK: the numbers, a green pill and the as-of date', () => {
    render(<CollateralHealth journey={journey()} />)
    const s = strip()
    for (const text of ['₹25,00,000.00', '₹12,50,000.00', '₹10,00,000.00', '₹8,00,000.00', '32%']) expect(within(s).getByText(text)).toBeTruthy()
    const pill = s.querySelector('[data-health]')
    expect(pill.textContent).toBe('OK')
    expect(pill.className).toContain('emerald')
    expect(within(s).getByText('as of 15 Nov 2026')).toBeTruthy()
  })

  it('nothing pledged yet: no health KPIs at all; they show once a pledge exists', () => {
    const none = { ...SUMMARY, totalValue: 0, eligibleLoanAmount: 0 }
    const { container, rerender } = render(<CollateralHealth journey={journey({ collateralSummary: none })} />)
    expect(container.innerHTML).toBe('')
    rerender(<CollateralHealth journey={journey({ collateralSummary: none, sanctions: [{ collateral: [LINE] }] })} />)
    expect(within(strip()).getByText('Current LTV')).toBeTruthy()
    rerender(<CollateralHealth journey={journey({ collateralSummary: SUMMARY })} />)
    expect(within(strip()).getByText('Current LTV')).toBeTruthy()
  })

  it('Shortfall: an amber pill with the shortfall amount', () => {
    render(<CollateralHealth journey={journey({ collateralSummary: { ...SUMMARY, status: 'Shortfall', shortfallAmount: 12000.5 } })} />)
    const pill = strip().querySelector('[data-health]')
    expect(pill.textContent).toBe('Shortfall · ₹12,000.50')
    expect(pill.className).toContain('amber')
  })

  it('Margin call: a red pill; a null outstanding and LTV read as dashes', () => {
    render(<CollateralHealth journey={journey({ collateralSummary: { ...SUMMARY, status: 'Margin call', outstanding: null, ltvPct: null, asOf: null } })} />)
    const pill = strip().querySelector('[data-health]')
    expect(pill.textContent).toBe('Margin call')
    expect(pill.className).toContain('red')
    expect(within(strip()).getAllByText('—')).toHaveLength(2)
    expect(within(strip()).queryByText(/as of/)).toBeNull()
  })

  it('unavailable and nothing pledged: no card at all, not even the notice', () => {
    render(<CollateralHealth journey={journey({ collateralAvailable: false })} />)
    expect(screen.queryByRole('region', { name: /^Collateral Health/ })).toBeNull()
    expect(screen.queryByText('Collateral details can’t be loaded right now.')).toBeNull()
  })

  it('unavailable but a sanction line is pledged: the strip says so and shows no numbers', () => {
    render(<CollateralHealth journey={journey({ collateralAvailable: false, sanctions: [{ id: 'S1', collateral: [{ pledgeStatus: 'Pledged' }] }] })} />)
    expect(within(strip()).getByText('Collateral details can’t be loaded right now.')).toBeTruthy()
    expect(within(strip()).queryByText(/₹/)).toBeNull()
    expect(strip().querySelector('[data-health]')).toBeNull()
  })

  it('an older LAS without any collateral keys: nothing shown, no crash', () => {
    render(<CollateralHealth journey={{ onboarded: true, sanctions: [] }} />)
    expect(screen.queryByRole('region', { name: /^Collateral Health/ })).toBeNull()
    expect(screen.queryByRole('list', { name: 'Collateral Requests' })).toBeNull()
  })

  it('lists top-up and release requests with status pills; Reversed reads Correction Required', () => {
    render(<CollateralHealth journey={journey({ collateralRequests: [
      { id: 'CR-1', type: 'Top-up', status: 'Pending', createdAt: '2026-11-14T10:00:00Z', lines: [LINE] },
      { id: 'CR-2', type: 'Release', status: 'Reversed', createdAt: '2026-11-13T10:00:00Z', lines: [] },
      { id: 'CR-3', type: 'Release', status: 'Approved', createdAt: '', lines: [LINE, LINE] },
      { id: 'CR-4', type: 'Top-up', status: 'Rejected' },
    ] })} />)
    const items = within(screen.getByRole('list', { name: 'Collateral Requests' })).getAllByRole('listitem')
    expect(items.map((li) => li.querySelector('[data-request-status]').textContent)).toEqual(['Pending', 'Correction Required', 'Approved', 'Rejected'])
    expect(items[1].querySelector('[data-request-status]').className).toContain('orange')
    expect(items[3].querySelector('[data-request-status]').className).toContain('red')
    expect(items[0].textContent).toContain('1 security, ₹25,00,000.00')
    expect(items[2].textContent).toContain('2 securities, ₹50,00,000.00')
  })
})
