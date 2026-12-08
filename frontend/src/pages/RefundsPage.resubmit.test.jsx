// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { act, cleanup, fireEvent, render, screen, within } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import * as api from '../api/vendorApi'
import RefundsPage from './RefundsPage'

/*
 * A refund request LAS returned to the customer (Pushback to Customer, Stage 1): Returned for correction with LAS's remark and who returned it;
 * the receipts, amounts and note are corrected and the same request is sent back (PUT /vendors/me/refund-requests/<id>). Isolated test data.
 */
vi.mock('../components/layout/AppShell', () => ({ default: ({ children }) => <div>{children}</div> }))
vi.mock('../components/agreement/PdfDocument', () => ({ default: () => null }))
vi.mock('../api/vendorApi', async (importOriginal) => (await import('../test/vendorApiMock')).mockVendorApi(await importOriginal(), {
  getMyRefunds: vi.fn(),
  getRefundRequests: vi.fn(),
  getRefundOptions: vi.fn(),
  resubmitRefundRequest: vi.fn(),
}))

const PUSHBACK = { status: 'Returned to Customer', round: 1, entityRound: 1, remarks: 'The amount is more than the excess.', returnedAt: '2026-12-05T10:00:00', returnedBy: 'checker', whole: true, etag: 'e', items: [] }
const REQUEST = {
  id: 'RR-1', status: 'Returned for correction', source: 'customer', amount: 600, currency: 'INR', requestedAt: '2026-12-01T10:00:00', note: 'first try',
  lines: [{ receiptId: '9990-7', srNo: 'R-7', amount: 600 }], remark: PUSHBACK.remarks, history: [], pushback: PUSHBACK,
}
const RECEIPT = { receiptId: '9990-7', srNo: 'R-7', date: '2026-11-10', utrNo: 'U1', sanctionNo: '9', disbursementNo: '1', amount: 5000, dues: 4000, excess: 500, currency: 'INR', open: false }

const open = () => render(<MemoryRouter initialEntries={['/refunds']}><RefundsPage /></MemoryRouter>)

beforeEach(() => {
  vi.clearAllMocks()
  api.getMyRefunds.mockResolvedValue({ refunds: [], unavailable: false })
  api.getRefundRequests.mockResolvedValue({ requests: [REQUEST], unavailable: false })
  api.getRefundOptions.mockResolvedValue({ receipts: [RECEIPT], unavailable: false })
})
afterEach(cleanup)

describe('a returned refund request', () => {
  it('shows who returned it and LAS’s remark, with its own receipt and amount ready to correct', async () => {
    open()
    const list = await screen.findByRole('list', { name: 'Refund requests' })
    const notice = within(list).getByRole('region', { name: 'Returned for correction' })
    expect(within(notice).getByText(/Returned by the LAS Checker/)).toBeTruthy()
    expect(within(notice).getByText('The amount is more than the excess.')).toBeTruthy()
    fireEvent.click(within(notice).getByRole('button', { name: 'Correct and Resubmit' }))
    const dialog = await screen.findByRole('dialog', { name: /Correct Refund Request RR-1/ })
    const receipts = await within(dialog).findByRole('list', { name: 'Your receipts' })
    expect(within(receipts).getByRole('checkbox').checked).toBe(true)
    expect(within(dialog).getByLabelText(/^Note/).value).toBe('first try')
  })

  it('sends the corrected amount and note back as the same request', async () => {
    api.resubmitRefundRequest.mockResolvedValue({ request: { ...REQUEST, status: 'Requested', pushback: null } })
    open()
    const list = await screen.findByRole('list', { name: 'Refund requests' })
    fireEvent.click(within(list).getByRole('button', { name: 'Correct and Resubmit' }))
    const dialog = await screen.findByRole('dialog', { name: /Correct Refund Request RR-1/ })
    const receipts = await within(dialog).findByRole('list', { name: 'Your receipts' })
    const amount = within(receipts).getByRole('textbox')
    fireEvent.change(amount, { target: { value: '450' } })
    fireEvent.change(within(dialog).getByLabelText(/^Note/), { target: { value: 'lower amount' } })
    await act(async () => { fireEvent.click(within(dialog).getByRole('button', { name: 'Resubmit to LAS' })) })
    expect(api.resubmitRefundRequest).toHaveBeenCalledWith('RR-1', { lines: [{ receiptId: '9990-7', amount: 450 }], note: 'lower amount' })
    expect(api.getRefundRequests).toHaveBeenCalledTimes(2) // reloaded
    expect(await screen.findByText(/Resubmitted\. Your refund request is back with your Relationship Manager/)).toBeTruthy()
  })

  it('holds the same checks as a new request: more than the excess is refused before anything is sent', async () => {
    open()
    const list = await screen.findByRole('list', { name: 'Refund requests' })
    fireEvent.click(within(list).getByRole('button', { name: 'Correct and Resubmit' }))
    const dialog = await screen.findByRole('dialog', { name: /Correct Refund Request RR-1/ })
    const receipts = await within(dialog).findByRole('list', { name: 'Your receipts' })
    fireEvent.change(within(receipts).getByRole('textbox'), { target: { value: '900' } })
    await act(async () => { fireEvent.click(within(dialog).getByRole('button', { name: 'Resubmit to LAS' })) })
    expect(api.resubmitRefundRequest).not.toHaveBeenCalled()
    expect(within(dialog).getByText(/The most you can refund here is/)).toBeTruthy()
  })

  it('shows the backend’s refusal and keeps the dialog open', async () => {
    api.resubmitRefundRequest.mockRejectedValue(Object.assign(new Error('This request is no longer returned.'), { status: 409 }))
    open()
    const list = await screen.findByRole('list', { name: 'Refund requests' })
    fireEvent.click(within(list).getByRole('button', { name: 'Correct and Resubmit' }))
    const dialog = await screen.findByRole('dialog', { name: /Correct Refund Request RR-1/ })
    const receipts = await within(dialog).findByRole('list', { name: 'Your receipts' })
    fireEvent.change(within(receipts).getByRole('textbox'), { target: { value: '400' } }) // the returned 600 is over the 500 excess
    await act(async () => { fireEvent.click(within(dialog).getByRole('button', { name: 'Resubmit to LAS' })) })
    expect(within(dialog).getByRole('alert').textContent).toContain('This request is no longer returned.')
  })
})
