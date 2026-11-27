// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { act, cleanup, fireEvent, render, screen, within } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import AppRoutes from '../routes/AppRoutes'
import * as api from '../api/vendorApi'
import { clearFinanceCache } from '../utils/finance'
import { FINANCE, NOTIFICATIONS } from '../test/financeFixture'

/*
 * Application & Sanction with the loan tracker, through the real routes, on a journey shaped as LAS's customer journey API
 * answers (its customer-journey.mjs), stubbed at the API module as isolated test data.
 */
vi.mock('../api/vendorApi', async (importOriginal) => (await import('../test/vendorApiMock')).mockVendorApi(await importOriginal(), {
  getVendorProfile: vi.fn(async () => ({ vendor_id: 85, name: 'Neekhat A', stage: 'active' })),
  getMyLoans: vi.fn(),
  getMyFinance: vi.fn(),
  getMyNotifications: vi.fn(),
  fetchLoanDocumentUrl: vi.fn(async () => 'blob:loan-document'),
  downloadLoanDocument: vi.fn(async () => {}),
}))

const LAS_JOURNEY = {
  onboarded: true, customerNo: '700000692', customerName: 'SilverOak Engineering Works', invoicesAvailable: true, steps: [],
  sanctions: [
    { id: '1000-12', requestNo: '12', sanctionNo: '', status: 'under_review', statusLabel: 'Under review', product: 'Credit Line · Regular', limit: 2000000, currency: 'INR', appliedOn: '2026-10-20', decidedOn: '', startDate: '2026-11-01', endDate: '2027-10-31', hasDocument: false },
    { id: '1000-11', requestNo: '11', sanctionNo: '100411', status: 'approved', statusLabel: 'Approved', product: 'Credit Line · Regular', limit: 5000000, currency: 'INR', appliedOn: '2026-10-01', decidedOn: '2026-10-05', startDate: '2026-10-06', endDate: '2099-10-05', hasDocument: true },
  ],
  drawdowns: [
    { id: '1000-5', requestNo: '5', drawdownNo: '23000068', sanctionNo: '100411', status: 'disbursed', statusLabel: 'Amount disbursed', amount: 1000000, currency: 'INR', requestedOn: '2026-10-10', startDate: '2026-10-11', endDate: '2099-04-10', rate: 9.5, frequency: 'Quarterly', hasDocument: true },
  ],
  invoices: [],
}

async function renderLoans() {
  // The session lives in this tab's sessionStorage (AuthContext), not localStorage.
  sessionStorage.setItem('vendor-onboarding-auth', JSON.stringify({ email: 'n@x.test', vendor_id: 85, token: 't' }))
  await act(async () => { render(<MemoryRouter initialEntries={['/loans']}><AppRoutes /></MemoryRouter>) })
}
// A phase's heading is its title followed by its info tip, so the title is the heading's first text.
const phase = (title) => screen.getAllByRole('heading', { level: 3 }).find((h) => h.firstChild?.textContent === title).closest('li')

// Braces matter: a function returned from beforeEach is run by Vitest as a cleanup hook.
beforeEach(() => {
  api.getMyLoans.mockResolvedValue(LAS_JOURNEY)
  api.getMyFinance.mockResolvedValue(FINANCE)
  api.getMyNotifications.mockResolvedValue(NOTIFICATIONS)
})
afterEach(() => { cleanup(); sessionStorage.clear(); vi.clearAllMocks(); clearFinanceCache() })

describe('Loan tracker', () => {
  it('draws the application and sanction stages as a track, with each application as a racer', async () => {
    await renderLoans()
    const track = screen.getByRole('region', { name: 'Application to Sanction' })
    expect(within(track).getByText('Credit check')).toBeTruthy()
    expect(within(track).getByText('Facility active')).toBeTruthy()
    expect(within(track).getByText(`${LAS_JOURNEY.sanctions.length} on the track`)).toBeTruthy()
    expect(within(track).getByText('#11')).toBeTruthy()
  })

  it('a customer with no application yet: the track says so, and there is no racer', async () => {
    api.getMyLoans.mockResolvedValue({ ...LAS_JOURNEY, sanctions: [], drawdowns: [] })
    await renderLoans()
    const track = screen.getByRole('region', { name: 'Application to Sanction' })
    expect(within(track).getByText('No application yet.')).toBeTruthy()
  })
})

describe('Your sanctions', () => {
  const sanctions = () => screen.getByRole('table', { name: 'Your sanctions' })

  it('lists each approved sanction with its ID, sanctioned, utilised and outstanding amounts and its drawdowns', async () => {
    await renderLoans()
    const [row] = within(sanctions()).getAllByRole('row').slice(1)
    const cells = within(row).getAllByRole('cell').map((c) => c.textContent)
    expect(cells.slice(0, 5)).toEqual(['100411', '₹50,00,000.00', '₹10,00,000.00', '₹10,00,000.00', '₹10,00,000.00'])
    expect(within(row).getByRole('link', { name: '23000068, Request 502, Request 503' }).getAttribute('href')).toBe('/drawdowns')
  })

  it('says the outstanding can’t be shown when LAS could not work it out, never ₹0', async () => {
    api.getMyFinance.mockResolvedValue({ ...FINANCE, facilities: [{ ...FINANCE.facilities[0], outstandingPrincipal: null }] })
    await renderLoans()
    const [row] = within(sanctions()).getAllByRole('row').slice(1)
    expect(within(row).getByText('Can’t Be Shown')).toBeTruthy()
    expect(within(row).queryByText('₹0.00')).toBeNull()
  })

  it('keeps the Sanction Memo here; the Drawdown Memo is on the drawdown page', async () => {
    await renderLoans()
    expect(screen.getByRole('button', { name: 'Download Sanction Memo' })).toBeTruthy()
    expect(screen.queryByRole('button', { name: 'Download Drawdown Memo' })).toBeNull()
  })

  it('says the sanction figures can’t be shown when the finance cannot be loaded', async () => {
    api.getMyFinance.mockRejectedValue(new Error('down'))
    await renderLoans()
    expect(screen.getByText(/Your facility figures can’t be shown right now/)).toBeTruthy()
  })
})

describe('Collateral on Application & Sanction', () => {
  it('shows the collateral health strip near the top and the collateral under its sanction', async () => {
    const line = { lineNo: 1, security: 'Reliance Industries', isin: 'INE002A01018', quantity: 1000, unitValue: 2500, value: 2500000, ltvPct: 50, maxLoanAmount: 1250000, currency: 'INR', pledgeStatus: 'Pledged', dealNo: '' }
    api.getMyLoans.mockResolvedValue({ ...LAS_JOURNEY, sanctions: [LAS_JOURNEY.sanctions[0], { ...LAS_JOURNEY.sanctions[1], collateral: [line] }],
      collateralAvailable: true, collateralSummary: { currency: 'INR', totalValue: 2500000, eligibleLoanAmount: 1250000, sanctionedAmount: 5000000, outstanding: 1000000, ltvPct: 40, status: 'Margin call', shortfallAmount: 0, asOf: '2026-11-15' },
      collateralRequests: [{ id: 'CR-1', type: 'Top-up', status: 'Pending', createdAt: '2026-11-14T10:00:00Z', lines: [line] }] })
    await renderLoans()
    const strip = screen.getByRole('region', { name: /^Collateral Health/ })
    expect(strip.querySelector('[data-health]').textContent).toBe('Margin call')
    expect(within(strip).getByRole('list', { name: 'Collateral Requests' })).toBeTruthy()
    expect(screen.getAllByRole('table', { name: 'Collateral' })).toHaveLength(1)
    // The Collateral table is wide (a minimum width), so the card that holds it must stay within its own column of the Sanctions / Drawdowns / Invoices
    // row and let the table scroll sideways inside it: a bare grid's automatic column grew to the table and the card ran over the Drawdowns column.
    const column = screen.getByRole('table', { name: 'Collateral' }).closest('section')
    expect(column.className).toMatch(/\bmin-w-0\b/)
    expect(column.querySelector(':scope > div').className).toMatch(/\bgrid-cols-1\b/)
    expect(column.querySelector(':scope > div').className).toMatch(/\bmin-w-0\b/)
    expect(screen.getByRole('table', { name: 'Collateral' }).parentElement.className).toMatch(/\boverflow-x-auto\b/)
  })

  it('an older LAS without collateral keys: the page still renders and says collateral can’t be loaded', async () => {
    await renderLoans()
    expect(within(screen.getByRole('region', { name: /^Collateral Health/ })).getByText('Collateral details can’t be loaded right now.')).toBeTruthy()
    expect(screen.queryByRole('table', { name: 'Collateral' })).toBeNull()
  })
})
