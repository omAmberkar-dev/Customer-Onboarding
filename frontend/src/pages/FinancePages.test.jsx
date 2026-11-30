// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { act, cleanup, fireEvent, render, screen, within } from '@testing-library/react'
import { MemoryRouter, useLocation } from 'react-router-dom'
import AppRoutes from '../routes/AppRoutes'
import * as api from '../api/vendorApi'
import { clearFinanceCache } from '../utils/finance'
import { FINANCE, NOTIFICATIONS } from '../test/financeFixture'

/*
 * The LAS modules (Transactions, Cashflows, Receipts) and the header bell, through the real routes, on
 * finance shaped as LAS's customer finance API answers. vendorApi is fully mocked (test/vendorApiMock.js): isolated test
 * data, nothing reaches a backend. Each module: loading, its figures as LAS sent them, empty, unavailable, and its details.
 */
vi.mock('../api/vendorApi', async (importOriginal) => (await import('../test/vendorApiMock')).mockVendorApi(await importOriginal(), {
  getMyFinance: vi.fn(),
  getMyNotifications: vi.fn(),
  markNotificationsRead: vi.fn(async () => ({ marked: 1 })),
  downloadStatement: vi.fn(async () => {}),
  downloadLoanDocument: vi.fn(async () => {}),
  fetchLoanDocumentUrl: vi.fn(async () => 'blob:loan-document'),
}))

function Where() {
  return <p data-testid="where">{useLocation().pathname}</p>
}
async function renderAt(path) {
  // The session lives in sessionStorage (context/AuthContext.jsx, 2026-11-16).
  sessionStorage.setItem('vendor-onboarding-auth', JSON.stringify({ email: 'n@x.test', vendor_id: 84, token: 't' }))
  await act(async () => { render(<MemoryRouter initialEntries={[path]}><AppRoutes /><Where /></MemoryRouter>) })
}
const kpi = (name) => screen.getByRole('heading', { name }).closest('article')
const table = (name) => screen.getByRole('table', { name })
const bodyRows = (name) => within(table(name)).getAllByRole('row').slice(1)
const pick = async (labelText, value) => { await act(async () => { fireEvent.change(screen.getByLabelText(labelText), { target: { value } }) }) }
const click = async (el) => { await act(async () => { fireEvent.click(el) }) }

beforeEach(() => {
  api.getMyFinance.mockResolvedValue(FINANCE)
  api.getMyNotifications.mockResolvedValue(NOTIFICATIONS)
  if (!URL.revokeObjectURL) URL.revokeObjectURL = () => {}
})
afterEach(() => { cleanup(); localStorage.clear(); sessionStorage.clear(); vi.clearAllMocks(); clearFinanceCache() })

describe('every module', () => {
  // /drawdowns is Loans & Drawdown now, read from LAS's drawdown API (LoansDrawdownPage.test.jsx).
  it.each(['/cashflow', '/repayments', '/payments'])('%s shows loading until LAS answers', async (path) => {
    api.getMyFinance.mockReturnValue(new Promise(() => {}))
    await renderAt(path)
    const loading = screen.getByText(/Loading Your Loan Figures/)
    expect(loading.closest('[role="status"]')).toBeTruthy()
    expect(screen.queryByRole('table')).toBeNull()
  })

  // Transactions (/cashflow) is hidden for now (2026-11-16): the page still opens, with no sidebar entry. Cashflows (/repayments) is back in it (2026-11-25).
  it.each([['/cashflow', 'Transactions']])('%s is still titled %s but is out of the sidebar', async (path, title) => {
    await renderAt(path)
    expect(screen.getByRole('heading', { level: 1, name: title })).toBeTruthy()
    const sidebar = screen.getByRole('complementary', { name: 'Sections' })
    expect(within(sidebar).queryByRole('link', { name: title })).toBeNull()
  })

  it.each([['/drawdowns', 'Loans & Drawdown'], ['/repayments', 'Cashflows'], ['/payments', 'Receipts']])('%s is titled %s, with its breadcrumb and sidebar entry', async (path, title) => {
    await renderAt(path)
    expect(screen.getByRole('heading', { level: 1, name: title })).toBeTruthy()
    expect(within(screen.getByRole('navigation', { name: 'Breadcrumb' })).getByText(title).getAttribute('aria-current')).toBe('page')
    const sidebar = screen.getByRole('complementary', { name: 'Sections' })
    expect(within(sidebar).getByRole('link', { name: title }).getAttribute('aria-current')).toBe('page')
  })

  it.each(['/cashflow', '/repayments', '/payments'])('%s says when the figures cannot be loaded, and offers to try again', async (path) => {
    api.getMyFinance.mockRejectedValueOnce(new Error('Your loan details can’t be loaded right now.'))
    await renderAt(path)
    expect(screen.getByRole('alert').textContent).toMatch(/can’t be loaded/)
    await click(screen.getByRole('button', { name: /Try again/ }))
    expect(screen.queryByRole('alert')).toBeNull()
  })

  it.each(['/cashflow', '/repayments', '/payments'])('%s has nothing to show before the loan account exists', async (path) => {
    api.getMyFinance.mockResolvedValue({ onboarded: false })
    await renderAt(path)
    expect(screen.getByText(/Your Loan Account Is Being Set Up/)).toBeTruthy()
  })
})

describe('Transactions (/cashflow)', () => {
  it('shows LAS’s totals, and only posted rows in the actual view', async () => {
    await renderAt('/cashflow')
    expect(within(kpi('Total Inflows')).getByText('₹10,00,000.00')).toBeTruthy()
    expect(within(kpi('Total Outflows')).getByText('₹12,000.00')).toBeTruthy()
    expect(within(kpi('Total Outflows')).getByText('₹5,000.00 more being verified')).toBeTruthy()
    expect(within(kpi('Net Cashflow')).getByText('₹9,88,000.00')).toBeTruthy()
    expect(within(kpi('Current Outstanding')).getByText('₹10,04,857.53')).toBeTruthy()
    expect(bodyRows('Transaction history')).toHaveLength(5) // 5 posted: payout, a charge, 2 interest payments, unapplied
    expect(within(table('Transaction history')).queryByText('UTR7002')).toBeNull()
    await click(screen.getByRole('tab', { name: 'Pending & Scheduled' }))
    expect(within(table('Transaction history')).getByText('UTR7002')).toBeTruthy()
    expect(within(table('Transaction history')).getByText('Pending Verification')).toBeTruthy()
  })

  it('lists charges billed apart from money moved, with their sanction and drawdown', async () => {
    await renderAt('/cashflow')
    await pick('Type', 'interest_charge')
    const [row] = bodyRows('Transaction history')
    expect(bodyRows('Transaction history')).toHaveLength(1)
    expect(within(row).getByText('₹7,602.74')).toBeTruthy()
    expect(within(row).getByText('100411')).toBeTruthy()
    expect(within(row).getByText('Interest Charged')).toBeTruthy()
  })

  it('opens a transaction with its drawdown’s history, and asks for a statement with the screen’s filters', async () => {
    await renderAt('/cashflow')
    await pick('Type', 'disbursement')
    await click(bodyRows('Transaction history')[0])
    const dialog = screen.getByRole('dialog', { name: 'Transaction Details' })
    expect(within(dialog).getByText('Loan amount paid out to you')).toBeTruthy()
    const history = within(dialog).getByRole('list', { name: 'Related Transactions' })
    expect(within(history).getByText('Interest Charged')).toBeTruthy()
    expect(within(history).getAllByText('Interest Payment')).toHaveLength(2)
    await click(within(dialog).getByRole('button', { name: 'Close' }))
    expect(screen.queryByRole('dialog')).toBeNull()
    await click(screen.getByRole('button', { name: /Excel/ }))
    expect(api.downloadStatement).toHaveBeenCalledWith('transactions', 'xlsx', { from: '', to: '', type: 'disbursement', disbursement: '', status: 'posted' })
  })

  it('a customer with no transactions sees an empty state, not zeros invented', async () => {
    api.getMyFinance.mockResolvedValue({ ...FINANCE, transactions: [], summary: { ...FINANCE.summary, inflows: 0, outflows: 0, net: 0, monthly: [] } })
    await renderAt('/cashflow')
    expect(screen.getByText(/No Transactions Yet/)).toBeTruthy()
    expect(screen.queryByRole('table', { name: 'Transaction history' })).toBeNull()
  })

  it('says which figures LAS could not read', async () => {
    api.getMyFinance.mockResolvedValue({ ...FINANCE, available: { ...FINANCE.available, flows: false } })
    await renderAt('/cashflow')
    expect(within(kpi('Total Inflows')).getByText('Unavailable')).toBeTruthy()
    expect(screen.getByText(/Some of your money movements can’t be shown/)).toBeTruthy()
  })
})

describe('Cashflows (/repayments)', () => {
  it('groups the schedule by sanction and drawdown, with due, paid and remaining', async () => {
    await renderAt('/repayments')
    expect(within(kpi('Outstanding Principal')).getByText('₹10,00,000.00')).toBeTruthy()
    expect(within(kpi('Next Payment')).getByText('₹8,300.00')).toBeTruthy()
    const loan = screen.getByRole('region', { name: 'Sanction 100411' })
    const t = within(loan).getByRole('table', { name: 'Instalments of drawdown 23000068' })
    expect(within(t).getAllByRole('row')).toHaveLength(5) // header + 4 instalments
    expect(within(t).getByText('Overdue')).toBeTruthy()
    expect(within(t).getAllByText('₹8,300.00')).toHaveLength(2) // due and remaining: interest 7,800 + fee 500
    expect(within(loan).getAllByText('₹10,13,157.53').length).toBeGreaterThan(0) // remaining on the sanction and the drawdown
    expect(screen.getByRole('region', { name: 'Upcoming Payment' }).textContent).toMatch(/Other Charges₹500\.00/)
  })

  it('filters the instalments by status', async () => {
    await renderAt('/repayments')
    await pick('Status', 'overdue')
    expect(within(screen.getByRole('table', { name: 'Instalments of drawdown 23000068' })).getAllByRole('row')).toHaveLength(2)
    await pick('Status', 'due')
    expect(screen.getByText('No Instalments Match These Filters.')).toBeTruthy()
  })

  it('says the schedule cannot be shown when LAS could not read it', async () => {
    api.getMyFinance.mockResolvedValue({ ...FINANCE, schedule: null, available: { ...FINANCE.available, schedule: false } })
    await renderAt('/repayments')
    expect(screen.getByText(/Your repayment schedule can’t be shown right now/)).toBeTruthy()
    expect(screen.queryByRole('table')).toBeNull()
  })

  it('has an empty state before any drawdown is disbursed', async () => {
    api.getMyFinance.mockResolvedValue({ ...FINANCE, schedule: [], summary: { ...FINANCE.summary, nextDue: '' } })
    await renderAt('/repayments')
    expect(screen.getByText(/No Repayment Schedule Yet/)).toBeTruthy()
  })
})

describe('Receipts (/payments)', () => {
  it('counts a receipt as received only once approved, and shows each one’s allocation status', async () => {
    await renderAt('/payments')
    expect(within(kpi('Received')).getByText('₹12,000.00')).toBeTruthy()
    expect(within(kpi('Pending Approval')).getByText('₹5,000.00')).toBeTruthy()
    expect(within(kpi('Allocated to Dues')).getByText('₹10,602.74')).toBeTruthy()
    expect(within(kpi('Unallocated')).getByText('₹1,397.26')).toBeTruthy()
    const t = table('Payment history')
    expect(within(t).getByText('Partially Allocated')).toBeTruthy()
    expect(within(t).getByText('Pending Approval')).toBeTruthy()
    await pick('Allocation', 'pending_approval')
    expect(bodyRows('Payment history')).toHaveLength(1)
  })

  it('opens a receipt with its details and which sanction, drawdown and due each part paid', async () => {
    await renderAt('/payments')
    await click(within(table('Payment history')).getByText('7001'))
    const dialog = screen.getByRole('dialog', { name: 'Receipt 7001' })
    expect(within(dialog).getByText('Overdue')).toBeTruthy() // purpose
    expect(within(dialog).getByText('Partially Allocated')).toBeTruthy()
    const lines = within(dialog).getByRole('list', { name: 'Allocation History' })
    expect(within(lines).getAllByRole('listitem')).toHaveLength(2)
    expect(within(lines).getAllByText(/Sanction 100411 · Drawdown 23000068/)).toHaveLength(2)
    expect(within(lines).getByText('₹7,602.74')).toBeTruthy()
  })

  it('asks for the receipts statement with the allocation filter', async () => {
    await renderAt('/payments')
    await pick('Allocation', 'partially_allocated')
    await click(screen.getByRole('button', { name: /PDF statement/ }))
    expect(api.downloadStatement).toHaveBeenCalledWith('payments', 'pdf', { from: '', to: '', disbursement: '', type: 'partially_allocated' })
  })

  it('says when there are no receipts, and when LAS could not read them', async () => {
    api.getMyFinance.mockResolvedValue({ ...FINANCE, payments: [] })
    await renderAt('/payments')
    expect(screen.getByText('No Payments Received Yet.')).toBeTruthy()
    cleanup()
    clearFinanceCache()
    api.getMyFinance.mockResolvedValue({ ...FINANCE, payments: null, available: { ...FINANCE.available, payments: false } })
    await renderAt('/payments')
    expect(screen.getByText(/Your receipts can’t be shown right now/)).toBeTruthy()
  })
})

describe('Notification bell', () => {
  it('counts unread items, opens one at its record and marks it read', async () => {
    await renderAt('/cashflow')
    const bell = screen.getByRole('button', { name: 'Notifications: 1 unread' })
    await click(bell)
    const panel = screen.getByRole('dialog', { name: 'Notifications' })
    // The one list of the ten newest (no separate "needs attention" section any more): the overdue item is in it.
    expect(within(within(panel).getByRole('list', { name: 'Latest notifications' })).getByText('₹4,857.53 is overdue')).toBeTruthy()
    await click(within(panel).getByText('₹4,857.53 is overdue'))
    expect(screen.getByTestId('where').textContent).toBe('/repayments')
    expect(api.markNotificationsRead).toHaveBeenCalledWith(['overdue-2026-10-31'])
  })

  it('marks everything read at once', async () => {
    await renderAt('/drawdowns')
    await click(screen.getByRole('button', { name: /^Notifications/ }))
    await click(screen.getByRole('button', { name: 'Mark All Read' }))
    expect(api.markNotificationsRead).toHaveBeenCalledWith('all')
  })
})
