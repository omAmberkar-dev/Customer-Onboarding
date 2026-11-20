// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import * as api from '../api/vendorApi'
import RefundsPage from './RefundsPage'

/*
 * Refund requests on the Refunds screen (2026-11-20): "Request a Refund" opens a dialog of the customer's receipts with their excess;
 * receipts already in flight are disabled, amounts default to the full excess and are checked (0 < amount <= excess), a running total is
 * shown, LAS's refusal is shown inline, and a sent request closes the dialog and reloads "My Refund Requests". Each request shows its
 * status in plain words. Stubbed at the API module: isolated test data, nothing reaches a backend.
 */
vi.mock('../components/layout/AppShell', () => ({ default: ({ children }) => <div>{children}</div> }))
vi.mock('../components/agreement/PdfDocument', () => ({ default: () => null }))
vi.mock('../api/vendorApi', async (importOriginal) => (await import('../test/vendorApiMock')).mockVendorApi(await importOriginal(), {
  getMyRefunds: vi.fn(),
  getRefundOptions: vi.fn(),
  getRefundRequests: vi.fn(),
  submitRefundRequest: vi.fn(),
}))

const RECEIPTS = [
  { receiptId: 'r1', srNo: 'R-901', date: '2026-11-10', utrNo: 'UTR1', sanctionNo: '100451', disbursementNo: '700001', amount: 5000, dues: 4000, excess: 1000, currency: 'INR', open: false },
  { receiptId: 'r2', srNo: 'R-902', date: '2026-11-11', utrNo: 'UTR2', sanctionNo: '100451', disbursementNo: '700001', amount: 900, dues: 500, excess: 400, currency: 'INR', open: false },
  { receiptId: 'r3', srNo: 'R-903', date: '2026-11-12', utrNo: 'UTR3', sanctionNo: '100451', disbursementNo: '700001', amount: 700, dues: 500, excess: 200, currency: 'INR', open: true },
]
const req = (id, status, extra = {}) => ({ id, status, source: 'customer', amount: 600, currency: 'INR', requestedAt: '2026-11-19T09:00:00', lines: [{ receiptId: 'r1', srNo: 'R-901', amount: 600 }], remark: '', history: [], ...extra })
const REFUND = { id: 'RF-1', refundNo: 'RF-1', amount: 600, currency: 'INR', approvedAt: '2026-11-20T09:30:00', refundDate: '2026-11-20', status: 'Approved', sanctionNos: [], drawdownNos: [], notificationId: 'comm-1', pdf: null, receipts: [{ receiptNo: 'R-901', refundAmount: 600 }] }

const open = () => render(<MemoryRouter initialEntries={['/refunds']}><RefundsPage /></MemoryRouter>)
const openDialog = async () => {
  open()
  fireEvent.click(await screen.findByRole('button', { name: /Request a Refund/ }))
  return screen.findByRole('dialog', { name: 'Request a Refund' })
}

beforeEach(() => {
  vi.clearAllMocks()
  api.getMyRefunds.mockResolvedValue({ refunds: [], unavailable: false })
  api.getRefundRequests.mockResolvedValue({ requests: [], unavailable: false })
  api.getRefundOptions.mockResolvedValue({ receipts: RECEIPTS, asOf: '2026-11-20T10:00:00', unavailable: false })
})
afterEach(cleanup)

describe('My Refund Requests', () => {
  it('shows each request in plain words', async () => {
    api.getMyRefunds.mockResolvedValue({ refunds: [REFUND], unavailable: false })
    api.getRefundRequests.mockResolvedValue({ requests: [
      req('A1', 'Requested'), req('A2', 'Pending'), req('A3', 'Approving'), req('A4', 'Approved', { id: 'RF-1' }),
      req('A5', 'Rejected'), req('A6', 'Declined', { remark: 'Dues are still open' }),
    ], unavailable: false })
    open()
    const list = await screen.findByRole('list', { name: 'Refund requests' })
    expect(within(list).getByText('With Your Relationship Manager')).toBeTruthy()
    expect(within(list).getAllByText('With the Checker')).toHaveLength(2)
    expect(within(list).getByText('Refunded')).toBeTruthy()
    expect(within(list).getByText('Not Approved')).toBeTruthy()
    expect(within(list).getByText(/Reason: Dues are still open/)).toBeTruthy()
    expect(within(list).getAllByText(/R-901 \(₹600\.00\)/).length).toBeGreaterThan(0)
    // The approved one links to its refund entry.
    fireEvent.click(within(list).getByRole('button', { name: 'View Refund RF-1' }))
    expect(await screen.findByRole('dialog', { name: 'Refund RF-1' })).toBeTruthy()
  })

  it('says there are none yet, and when LAS cannot be reached', async () => {
    open()
    expect(await screen.findByText(/No Refund Requests Yet/)).toBeTruthy()
    cleanup()
    api.getRefundRequests.mockResolvedValue({ requests: [], unavailable: true })
    open()
    expect(await screen.findByText(/Your refund requests can’t be shown right now/)).toBeTruthy()
    expect(screen.queryByText(/No Refund Requests Yet/)).toBeNull()
  })

  it('refreshes quietly every 30 seconds while the tab is visible', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true })
    try {
      open()
      await screen.findByText(/No Refund Requests Yet/)
      api.getRefundRequests.mockResolvedValue({ requests: [req('B1', 'Pending')], unavailable: false })
      await vi.advanceTimersByTimeAsync(30500)
      expect(await screen.findByText('With the Checker')).toBeTruthy()
    } finally { vi.useRealTimers() }
  })
})

describe('Request a Refund dialog', () => {
  it('lists receipts with their excess, and disables a receipt whose request is in progress', async () => {
    const dialog = await openDialog()
    expect(await within(dialog).findByText('Receipt R-901')).toBeTruthy()
    expect(within(dialog).getByText('Request In Progress')).toBeTruthy()
    expect(within(dialog).getByRole('checkbox', { name: 'Select receipt R-903' }).disabled).toBe(true)
    expect(within(dialog).getByRole('checkbox', { name: 'Select receipt R-901' }).disabled).toBe(false)
  })

  it('defaults to the full excess, keeps a running total, and sends the chosen lines with the note', async () => {
    api.submitRefundRequest.mockResolvedValue({ request: req('N1', 'Requested') })
    const dialog = await openDialog()
    fireEvent.click(await within(dialog).findByRole('checkbox', { name: 'Select receipt R-901' }))
    fireEvent.click(within(dialog).getByRole('checkbox', { name: 'Select receipt R-902' }))
    expect(within(dialog).getByRole('textbox', { name: 'Refund amount for receipt R-901' }).value).toBe('1000.00')
    expect(within(dialog).getByText(/Total Refund Requested/).textContent).toContain('₹1,400.00')
    fireEvent.change(within(dialog).getByRole('textbox', { name: 'Refund amount for receipt R-901' }), { target: { value: '600' } })
    expect(within(dialog).getByText(/Total Refund Requested/).textContent).toContain('₹1,000.00')
    fireEvent.change(within(dialog).getByRole('textbox', { name: /Note/ }), { target: { value: 'Please refund' } })
    api.getRefundRequests.mockResolvedValue({ requests: [req('N1', 'Requested')], unavailable: false })
    fireEvent.click(within(dialog).getByRole('button', { name: 'Submit Request' }))
    await waitFor(() => expect(api.submitRefundRequest).toHaveBeenCalledWith({
      lines: [{ receiptId: 'r1', amount: 600 }, { receiptId: 'r2', amount: 400 }], note: 'Please refund',
    }))
    await waitFor(() => expect(screen.queryByRole('dialog', { name: 'Request a Refund' })).toBeNull())
    expect(await screen.findByText('With Your Relationship Manager')).toBeTruthy()
    expect(screen.getByText(/Your refund request is now with your Relationship Manager/)).toBeTruthy()
  })

  it('refuses an amount above the excess, or zero, without calling LAS', async () => {
    const dialog = await openDialog()
    fireEvent.click(await within(dialog).findByRole('checkbox', { name: 'Select receipt R-901' }))
    const amount = within(dialog).getByRole('textbox', { name: 'Refund amount for receipt R-901' })
    fireEvent.change(amount, { target: { value: '1000.01' } })
    fireEvent.click(within(dialog).getByRole('button', { name: 'Submit Request' }))
    expect(await within(dialog).findByText(/The most you can refund here is ₹1,000\.00/)).toBeTruthy()
    fireEvent.change(amount, { target: { value: '0' } })
    expect(await within(dialog).findByText('The amount must be more than 0.')).toBeTruthy()
    fireEvent.change(amount, { target: { value: '10.123' } })
    expect(await within(dialog).findByText('Use at most 2 decimals.')).toBeTruthy()
    expect(api.submitRefundRequest).not.toHaveBeenCalled()
  })

  it('shows LAS’s refusal inline and keeps the dialog open', async () => {
    api.submitRefundRequest.mockRejectedValue(new Error('A request for receipt R-901 is already in progress.'))
    const dialog = await openDialog()
    fireEvent.click(await within(dialog).findByRole('checkbox', { name: 'Select receipt R-901' }))
    fireEvent.click(within(dialog).getByRole('button', { name: 'Submit Request' }))
    expect(await within(dialog).findByText('A request for receipt R-901 is already in progress.')).toBeTruthy()
    expect(screen.getByRole('dialog', { name: 'Request a Refund' })).toBeTruthy()
    expect(within(dialog).getByRole('button', { name: 'Submit Request' }).disabled).toBe(false)
  })

  it('says plainly when LAS cannot be reached for the receipts', async () => {
    api.getRefundOptions.mockResolvedValue({ receipts: [], asOf: null, unavailable: true })
    const dialog = await openDialog()
    expect(await within(dialog).findByText(/We can’t reach LAS right now/)).toBeTruthy()
    expect(within(dialog).queryByText(/No Receipts/)).toBeNull()
  })
})
