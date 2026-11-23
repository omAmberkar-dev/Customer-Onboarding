// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import * as api from '../api/vendorApi'
import LoanClosurePage from './LoanClosurePage'

/*
 * The Loan Closure screen (2026-11-23): the customer's active loans, each with LAS's own answer to "can this be closed now?", the Request
 * Loan Closure action, and every request with its status (Pending with Maker / Pending with Checker / Approved / Rejected with the reason)
 * and, once approved and done, the closure documents. A closure notification opens /loan-closure?request=<id>. The shell is a stand-in;
 * stubbed at the API module: isolated test data, nothing reaches a backend.
 */
vi.mock('../components/layout/AppShell', () => ({ default: ({ children }) => <div>{children}</div> }))
vi.mock('../components/agreement/PdfDocument', () => ({ default: () => null }))
vi.mock('../api/vendorApi', async (importOriginal) => (await import('../test/vendorApiMock')).mockVendorApi(await importOriginal(), {
  getClosureOptions: vi.fn(),
  getClosureRequests: vi.fn(),
  submitClosureRequest: vi.fn(),
  fetchNotificationFileUrl: vi.fn(async () => 'blob:doc'),
  downloadNotificationFile: vi.fn(async () => {}),
}))

const CLEAR = { facilityId: '1000-5', sanctionNo: '9', companyCode: '1000', amount: 500000, currency: 'INR', startDate: '2026-01-01', endDate: '2028-01-01', eligible: true, reason: '', openRequestId: '' }
const OWING = { ...CLEAR, facilityId: '1000-6', sanctionNo: '10', eligible: false, reason: 'Dues are still payable on this loan. Please clear them before asking for it to be closed.' }
const REQ = (o) => ({
  id: 'CR-AAAA1111', status: 'Pending with Maker', stage: 'With Your Relationship Manager', source: 'customer', facilityId: '1000-5', sanctionNo: '9',
  amount: 500000, currency: 'INR', requestedAt: '2026-11-23T10:00:00', note: 'please', remark: '', approvedOn: '', closedOn: '', documents: [],
  history: [{ at: '2026-11-23T10:00:00', action: 'Request submitted' }], ...o,
})
const DOCS = [
  { index: 1, fileName: 'Loan_Closure_Letter.pdf', size: 1200, notificationId: 'comm-9' },
  { index: 2, fileName: 'No_Dues_Certificate.pdf', size: 900, notificationId: 'comm-9' },
]

const open = (path = '/loan-closure') => render(<MemoryRouter initialEntries={[path]}><LoanClosurePage /></MemoryRouter>)
const load = (facilities, requests) => {
  api.getClosureOptions.mockResolvedValue({ facilities, unavailable: false })
  api.getClosureRequests.mockResolvedValue({ requests, unavailable: false })
}

beforeEach(() => vi.clearAllMocks())
afterEach(cleanup)

describe('Loan Closure screen', () => {
  it('lists the active loans: the clear one can be requested, the one with dues says why and cannot', async () => {
    load([CLEAR, OWING], [])
    open()
    const loans = await screen.findByRole('table', { name: 'Your active loans' })
    const buttons = within(loans).getAllByRole('button', { name: 'Request Loan Closure' })
    expect(buttons).toHaveLength(2)
    expect(buttons[0].disabled).toBe(false)
    expect(buttons[1].disabled).toBe(true)
    expect(within(loans).getByText(OWING.reason)).toBeTruthy()
    expect(screen.getByText('No Closure Requests Yet. Choose Request Loan Closure on a loan to raise one.')).toBeTruthy()
  })

  it('sends the request for that loan with the customer’s remarks, then says it is with the Relationship Manager', async () => {
    load([CLEAR], [])
    api.submitClosureRequest.mockResolvedValue({ request: REQ() })
    open()
    fireEvent.click(await screen.findByRole('button', { name: 'Request Loan Closure' }))
    const dialog = await screen.findByRole('dialog', { name: 'Request Loan Closure' })
    fireEvent.change(within(dialog).getByRole('textbox'), { target: { value: '  Loan repaid in full  ' } })
    api.getClosureRequests.mockResolvedValue({ requests: [REQ()], unavailable: false })
    fireEvent.click(within(dialog).getByRole('button', { name: 'Request Loan Closure' }))
    await waitFor(() => expect(api.submitClosureRequest).toHaveBeenCalledWith({ facilityId: '1000-5', note: 'Loan repaid in full' }))
    expect(await screen.findByText(/now with your Relationship Manager/)).toBeTruthy()
    expect(await screen.findByText('CR-AAAA1111')).toBeTruthy()
  })

  it('shows LAS’s own refusal words in the dialog and keeps it open', async () => {
    load([CLEAR], [])
    api.submitClosureRequest.mockRejectedValue(new Error('A closure request for this loan is already in progress.'))
    open()
    fireEvent.click(await screen.findByRole('button', { name: 'Request Loan Closure' }))
    const dialog = await screen.findByRole('dialog', { name: 'Request Loan Closure' })
    fireEvent.click(within(dialog).getByRole('button', { name: 'Request Loan Closure' }))
    expect((await within(dialog).findByRole('alert')).textContent).toContain('already in progress')
  })

  it('shows each status, the rejection reason, and the closure documents once approved', async () => {
    load([], [
      REQ({ id: 'CR-APPROVED', status: 'Approved', stage: 'Loan Closed', approvedOn: '2026-11-24', closedOn: '2026-11-26', documents: DOCS }),
      REQ({ id: 'CR-CHECKER0', status: 'Pending with Checker', stage: 'With the Approver', requestedAt: '2026-11-22T10:00:00' }),
      REQ({ id: 'CR-REJECTED', status: 'Rejected', stage: 'Not Approved', remark: 'Collateral is still pledged', requestedAt: '2026-11-21T10:00:00' }),
    ])
    open()
    const table = await screen.findByRole('table', { name: 'Loan closure requests' })
    expect(within(table).getByText('Pending with Checker')).toBeTruthy()
    expect(within(table).getByText('Reason: Collateral is still pledged')).toBeTruthy()
    expect(within(table).getAllByRole('button', { name: /^View (Loan_Closure_Letter|No_Dues_Certificate)/ })).toHaveLength(2)
    fireEvent.click(within(table).getByRole('button', { name: /^Download Loan_Closure_Letter/ }))
    await waitFor(() => expect(api.downloadNotificationFile).toHaveBeenCalledWith('comm-9', 1, 'Loan_Closure_Letter.pdf'))
  })

  it('opens the request a notification names, with its progress and documents', async () => {
    load([], [REQ({ id: 'CR-APPROVED', status: 'Approved', stage: 'Loan Closed', approvedOn: '2026-11-24', documents: DOCS })])
    open('/loan-closure?request=CR-APPROVED')
    const dialog = await screen.findByRole('dialog', { name: 'Closure Request CR-APPROVED' })
    expect(within(dialog).getByText('Request submitted')).toBeTruthy()
    expect(within(dialog).getAllByRole('button', { name: /^View / })).toHaveLength(2)
  })

  it('says so when an approved request has no documents yet, and when a notification names a request that is not theirs', async () => {
    load([], [REQ({ id: 'CR-APPROVED', status: 'Approved', stage: 'Closure In Progress', approvedOn: '2026-11-24' })])
    open('/loan-closure?request=CR-APPROVED')
    const dialog = await screen.findByRole('dialog', { name: 'Closure Request CR-APPROVED' })
    expect(within(dialog).getByText(/will appear here, and in your Notification Center/)).toBeTruthy()
    cleanup()
    load([], [REQ()])
    open('/loan-closure?request=CR-OTHER000')
    expect(await screen.findByText(/couldn.t find closure request CR-OTHER000/)).toBeTruthy()
  })

  it('a failed load says so and offers to retry; LAS being down is said plainly, not shown as no loans', async () => {
    api.getClosureOptions.mockRejectedValue(new Error('Your loans can’t be loaded right now. Please try again.'))
    api.getClosureRequests.mockResolvedValue({ requests: [], unavailable: false })
    open()
    expect((await screen.findByRole('alert')).textContent).toContain('can’t be loaded')
    expect(screen.getByRole('button', { name: /Try again/ })).toBeTruthy()
    cleanup()
    api.getClosureOptions.mockResolvedValue({ facilities: [], unavailable: true })
    api.getClosureRequests.mockResolvedValue({ requests: [], unavailable: true })
    open()
    expect(await screen.findByText(/Your loans can.t be shown right now/)).toBeTruthy()
    expect(screen.getByText(/Your loan closure requests can.t be shown right now/)).toBeTruthy()
  })
})
