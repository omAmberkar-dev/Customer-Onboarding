// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { act, cleanup, fireEvent, render, screen, within } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import * as api from '../api/vendorApi'
import PaymentsPage from './PaymentsPage'
import LoansDrawdownPage from './LoansDrawdownPage'
import MyLoansPage from './MyLoansPage'
import { clearFinanceCache } from '../utils/finance'
import { FINANCE } from '../test/financeFixture'

/*
 * A notification opens the transaction it is about, not just the page (2026-11-19): /payments?receipt=<no> opens that receipt's details,
 * /drawdowns?request=<id> and /loans?sanction=<id> | ?focus=collateral scroll to and ring that record. A record that is not this
 * customer's (not in what LAS answered for them) opens nothing, and the page loads as usual. The shell is a stand-in: only the
 * screens' own behaviour is under test. Stubbed at the API module: isolated test data, nothing reaches a backend.
 */
vi.mock('../components/layout/AppShell', () => ({ default: ({ children }) => <div>{children}</div> }))
vi.mock('../components/agreement/PdfDocument', () => ({ default: () => null }))
vi.mock('../hooks/useAuth', () => ({ default: () => ({ stage: 'active', user: { email: 'n@x.test', vendor_id: 84, token: 't' } }) }))
vi.mock('../las/LasForms', () => ({ LasForm: () => null }))
vi.mock('../api/vendorApi', async (importOriginal) => (await import('../test/vendorApiMock')).mockVendorApi(await importOriginal(), {
  getMyFinance: vi.fn(),
  getMyLoans: vi.fn(),
  getDrawdownOptions: vi.fn(),
  getMyDrawdowns: vi.fn(),
  downloadLoanDocument: vi.fn(async () => {}),
  fetchLoanDocumentUrl: vi.fn(async () => 'blob:memo'),
  getMyLoanApplications: vi.fn(async () => ({ applications: [{ id: '9990-10000249', sanctionNo: '100132', requestedAmount: 624575, currency: 'INR', status: '02', submittedAt: '2026-11-18' }], lasUnavailable: false })),
}))

const JOURNEY = {
  onboarded: true, customerNo: '700000784', customerName: 'Wipro Limited', invoicesAvailable: true, steps: [], invoices: [], drawdowns: [],
  sanctions: [
    { id: '9990-10000249', requestNo: '10000249', sanctionNo: '100132', status: 'approved', statusLabel: 'Approved', product: 'Credit Line · Regular', limit: 624575, currency: 'INR', appliedOn: '2026-11-18', decidedOn: '2026-11-18', startDate: '2026-11-18', endDate: '2029-11-30', hasDocument: true },
  ],
  collateralSummary: { currency: 'INR', totalValue: 1249150, eligibleLoanAmount: 624575, sanctionedAmount: 624575, outstanding: 600000, ltvPct: null, status: 'OK', shortfallAmount: 0, asOf: '2026-11-18' },
  collateralAvailable: true, collateralRequests: [],
}
const DRAWDOWNS = [
  { id: '9990-10000257', sanctionNo: '100132', sanctionId: '9990-10000249', amount: 20000, status: '02', statusText: 'Approved', stage: 'approved', transactionNo: '80000017', source: 'las', submittedAt: '2026-11-19T05:00:00Z', startDate: '2026-11-19', endDate: '2029-11-30' },
  { id: '9990-10000252', sanctionNo: '100132', sanctionId: '9990-10000249', amount: 600000, status: '02', statusText: 'Approved', stage: 'approved', transactionNo: '80000012', source: 'las', submittedAt: '2026-11-18T05:00:00Z', startDate: '2026-11-18', endDate: '2028-10-26' },
]

beforeEach(() => {
  clearFinanceCache()
  Element.prototype.scrollIntoView = vi.fn()
  URL.revokeObjectURL = vi.fn() // jsdom has no object URLs; the viewer revokes the one it showed
  window.HTMLElement.prototype.scrollIntoView = Element.prototype.scrollIntoView
  api.getMyFinance.mockResolvedValue(FINANCE)
  api.getMyLoans.mockResolvedValue(JOURNEY)
  api.getDrawdownOptions.mockResolvedValue({ sanctions: [], choices: {}, defaults: {}, fields: [], lasUnavailable: false })
  api.getMyDrawdowns.mockResolvedValue({ drawdowns: DRAWDOWNS, lasUnavailable: false })
})
afterEach(() => { cleanup(); vi.clearAllMocks() })

const at = async (url, page) => { await act(async () => { render(<MemoryRouter initialEntries={[url]}>{page}</MemoryRouter>) }) }

describe('Receipts', () => {
  it('opens the receipt the notification names, with its details', async () => {
    await at('/payments?receipt=7001', <PaymentsPage />)
    const drawer = await screen.findByText('Receipt 7001')
    expect(drawer).toBeTruthy()
    expect(screen.getAllByText('UTR7001').length).toBeGreaterThan(1) // in the table and in the opened details
    expect(screen.queryByText('Receipt 7002')).toBeNull() // only that one
  })

  it('opens nothing for a receipt that is not in what LAS answered for this customer, and the page still loads', async () => {
    await at('/payments?receipt=9999999', <PaymentsPage />)
    expect(await screen.findByRole('table', { name: 'Payment history' })).toBeTruthy()
    expect(screen.queryByText(/^Receipt 9999999/)).toBeNull()
  })

  it('opens none when no receipt is named', async () => {
    await at('/payments', <PaymentsPage />)
    expect(await screen.findByRole('table', { name: 'Payment history' })).toBeTruthy()
    expect(screen.queryByText('Receipt 7001')).toBeNull()
  })
})

describe('Drawdowns', () => {
  it('scrolls to and rings the drawdown the notification names, once', async () => {
    await at('/drawdowns?request=9990-10000257', <LoansDrawdownPage />)
    const row = document.getElementById('dd-row-9990-10000257')
    expect(row).toBeTruthy()
    expect(row.className).toContain('outline-brand-600')
    expect(document.getElementById('dd-row-9990-10000252').className).not.toContain('outline-brand-600')
    expect(Element.prototype.scrollIntoView).toHaveBeenCalledTimes(1)
  })

  it('views or downloads an approved drawdown’s memo from its own row; a drawdown not yet approved has none', async () => {
    api.getMyDrawdowns.mockResolvedValue({ drawdowns: [...DRAWDOWNS, { ...DRAWDOWNS[0], id: '9990-10000300', status: '01', statusText: 'Pending' }], lasUnavailable: false })
    await at('/drawdowns', <LoansDrawdownPage />)
    const row = document.getElementById('dd-row-9990-10000257')
    await act(async () => { fireEvent.click(within(row).getByRole('button', { name: 'Download Drawdown Memo' })) })
    expect(api.downloadLoanDocument).toHaveBeenCalledWith('drawdown', '9990-10000257', 'Drawdown_Memo_80000017.pdf')
    await act(async () => { fireEvent.click(within(row).getByRole('button', { name: 'View Drawdown Memo' })) })
    expect(await screen.findByRole('dialog', { name: 'Drawdown Memo' })).toBeTruthy()
    expect(api.fetchLoanDocumentUrl).toHaveBeenCalledWith('drawdown', '9990-10000257')
    expect(within(document.getElementById('dd-row-9990-10000300')).queryByRole('button', { name: /Drawdown Memo/ })).toBeNull()
  })

  it('does nothing for a drawdown that is not this customer’s', async () => {
    await at('/drawdowns?request=9990-99999999', <LoansDrawdownPage />)
    expect(document.getElementById('dd-row-9990-10000257')).toBeTruthy()
    expect(document.querySelectorAll('[class*="outline-brand-600"]')).toHaveLength(0)
    expect(Element.prototype.scrollIntoView).not.toHaveBeenCalled()
  })

  it('ignores a request value that is not an id', async () => {
    await at('/drawdowns?request=%3Cscript%3E', <LoansDrawdownPage />)
    expect(document.querySelectorAll('[class*="outline-brand-600"]')).toHaveLength(0)
  })
})

describe('Application & Sanction', () => {
  it('rings the sanction a notification names', async () => {
    await at('/loans?sanction=9990-10000249', <MyLoansPage />)
    const card = document.getElementById('loans-sanction-9990-10000249')
    expect(card).toBeTruthy()
    expect(card.className).toContain('outline-brand-600')
  })

  it('takes a collateral notification to the collateral health, not to a sanction', async () => {
    await at('/loans?focus=collateral&sanction_no=100132', <MyLoansPage />)
    const strip = document.getElementById('loans-collateral')
    expect(strip).toBeTruthy()
    expect(strip.className).toContain('outline-brand-600')
    expect(document.getElementById('loans-sanction-9990-10000249').className).not.toContain('outline-brand-600')
  })

  it('does nothing for a sanction that is not this customer’s', async () => {
    await at('/loans?sanction=9990-99999999', <MyLoansPage />)
    expect(document.getElementById('loans-sanction-9990-10000249')).toBeTruthy()
    expect(document.querySelectorAll('[class*="outline-brand-600"]')).toHaveLength(0)
  })
})
