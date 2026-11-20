// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import * as api from '../api/vendorApi'
import RefundsPage from './RefundsPage'

/*
 * The Refunds screen (2026-11-20): the refunds LAS approved for the signed-in customer, each with its Refund Details PDF. A refund
 * notification opens /refunds?refund=<id> on that refund's details; a refund without its PDF is still shown, with a plain note; a
 * failed load says so and offers to retry. The shell is a stand-in; stubbed at the API module: isolated test data, nothing reaches a backend.
 */
vi.mock('../components/layout/AppShell', () => ({ default: ({ children }) => <div>{children}</div> }))
vi.mock('../components/agreement/PdfDocument', () => ({ default: () => null }))
vi.mock('../api/vendorApi', async (importOriginal) => (await import('../test/vendorApiMock')).mockVendorApi(await importOriginal(), {
  getMyRefunds: vi.fn(),
  fetchRefundPdfUrl: vi.fn(async () => 'blob:refund'),
  downloadRefundPdf: vi.fn(async () => {}),
}))

const REFUND = {
  id: 'RF-1A2B3C4D', refundNo: 'RF-1A2B3C4D', amount: 1000, currency: 'INR', refundDate: '2026-11-20', approvedAt: '2026-11-20T09:30:00', status: 'Approved',
  sanctionNos: ['100451'], drawdownNos: ['70000001'], notificationId: 'comm-7',
  receipts: [
    { receiptNo: 'R-901', receiptDate: '2026-11-10', utrNo: 'UTR1', sanctionNo: '100451', disbursementNo: '70000001', receiptAmount: 5000, keptForDues: 4000, refundAmount: 600 },
    { receiptNo: 'R-902', receiptDate: '2026-11-11', utrNo: 'UTR2', sanctionNo: '100451', disbursementNo: '70000001', receiptAmount: 900, keptForDues: 500, refundAmount: 400 },
  ],
  pdf: { fileName: 'Refund_Details_700000121_2026-11-20.pdf', size: 2048 },
}
const NO_PDF = { ...REFUND, id: 'RF-0000AAAA', refundNo: 'RF-0000AAAA', amount: 250, approvedAt: '2026-11-18T09:30:00', receipts: [REFUND.receipts[0]], pdf: null }

const open = (path = '/refunds') => render(<MemoryRouter initialEntries={[path]}><RefundsPage /></MemoryRouter>)

beforeEach(() => vi.clearAllMocks())
afterEach(cleanup)

describe('Refunds screen', () => {
  it('lists the approved refunds with their totals and PDF buttons', async () => {
    api.getMyRefunds.mockResolvedValue({ refunds: [REFUND, NO_PDF], unavailable: false })
    open()
    const table = await screen.findByRole('table', { name: 'Refund history' })
    expect(within(table).getByText('RF-1A2B3C4D')).toBeTruthy()
    expect(within(table).getByText('RF-0000AAAA')).toBeTruthy()
    expect(within(table).getByText('R-901, R-902')).toBeTruthy()
    expect(screen.getByText('₹1,250.00')).toBeTruthy() // Total Refunded: 1000 + 250
    expect(within(table).getAllByRole('button', { name: /^View Refund_Details/ })).toHaveLength(1)
    expect(within(table).getByText('Not available')).toBeTruthy() // the refund without its PDF
    fireEvent.click(within(table).getByRole('button', { name: /^Download Refund_Details/ }))
    await waitFor(() => expect(api.downloadRefundPdf).toHaveBeenCalledWith('RF-1A2B3C4D', 'Refund_Details_700000121_2026-11-20.pdf'))
  })

  it('opens the refund a notification names, with its receipts and PDF', async () => {
    api.getMyRefunds.mockResolvedValue({ refunds: [REFUND, NO_PDF], unavailable: false })
    open('/refunds?refund=RF-1A2B3C4D')
    const dialog = await screen.findByRole('dialog', { name: 'Refund RF-1A2B3C4D' })
    expect(within(dialog).getByText('Receipt R-901')).toBeTruthy()
    expect(within(dialog).getByText('Receipt R-902')).toBeTruthy()
    expect(within(dialog).getByRole('button', { name: /^View Refund_Details/ })).toBeTruthy()
  })

  it('shows a refund without its PDF, with a plain note instead of the buttons', async () => {
    api.getMyRefunds.mockResolvedValue({ refunds: [NO_PDF], unavailable: false })
    open('/refunds?refund=RF-0000AAAA')
    const dialog = await screen.findByRole('dialog', { name: 'Refund RF-0000AAAA' })
    expect(within(dialog).getByText(/Refund Details PDF isn’t available/)).toBeTruthy()
    expect(within(dialog).queryByRole('button', { name: /^View / })).toBeNull()
  })

  it('opens nothing for a refund that is not among the customer’s own, and says so', async () => {
    api.getMyRefunds.mockResolvedValue({ refunds: [REFUND], unavailable: false })
    open('/refunds?refund=RF-NOTMINE')
    expect(await screen.findByText(/couldn’t find refund RF-NOTMINE/)).toBeTruthy()
    expect(screen.queryByRole('dialog')).toBeNull()
  })

  it('says there are no refunds yet', async () => {
    api.getMyRefunds.mockResolvedValue({ refunds: [], unavailable: false })
    open()
    expect(await screen.findByText(/No Refunds Yet/)).toBeTruthy()
  })

  it('says so when the refunds can’t be read, and loads again on Try again', async () => {
    api.getMyRefunds.mockRejectedValueOnce(new Error('Your refunds can’t be loaded right now. Please try again.'))
    open()
    expect((await screen.findByRole('alert')).textContent).toMatch(/can’t be loaded/)
    api.getMyRefunds.mockResolvedValue({ refunds: [REFUND], unavailable: false })
    fireEvent.click(screen.getByRole('button', { name: /Try again/ }))
    expect(await screen.findByRole('table', { name: 'Refund history' })).toBeTruthy()
  })

  it('does not pass an unreadable database off as "no refunds"', async () => {
    api.getMyRefunds.mockResolvedValue({ refunds: [], unavailable: true })
    open()
    expect(await screen.findByText(/Your refunds can’t be shown right now/)).toBeTruthy()
    expect(screen.queryByText(/No Refunds Yet/)).toBeNull()
  })
})
