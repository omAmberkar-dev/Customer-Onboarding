// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { act, cleanup, fireEvent, render, screen, within } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import LasInvoices from './LasInvoices'
import * as api from '../../api/vendorApi'
import { NOTIFICATION_CENTER_ARRIVED_EVENT } from '../../utils/liveEvents'

/*
 * The invoices LAS's maker and checker issued to the customer, on the Invoice screen (GET /vendors/me/loans/invoices): each with
 * SAP's invoice number, the amount, due date and payment status as LAS words them, its PDF to view or download, and nothing
 * that changes it. A new one shows when the header says something arrived from LAS, without the customer refreshing.
 */
// pdf.js cannot run in jsdom: the PDF viewer's document is a stand-in.
vi.mock('../agreement/PdfDocument', () => ({ default: ({ title }) => <p title={title}>PDF {title}</p> }))
vi.mock('../../api/vendorApi', async (importOriginal) => (await import('../../test/vendorApiMock')).mockVendorApi(await importOriginal(), {
  getMyLasInvoices: vi.fn(),
  downloadLoanDocument: vi.fn(async () => undefined),
  fetchLoanDocumentUrl: vi.fn(async () => 'blob:invoice'),
}))

const INVOICE = {
  id: 'aW52LTEw', invoiceNo: 'FY:26-27/12', invoiceDate: '2026-11-01', kind: 'Dues', title: 'Dues for Oct 2026', month: '2026-10', dueDate: '2026-10-31',
  amount: 7808.22, currency: 'INR', status: 'overdue', sanctionNo: '100411', drawdownNo: '23000068', hasDocument: true,
}
const FEE = { ...INVOICE, id: 'aW52LWZlZQ', invoiceNo: '', kind: 'Charges', title: 'Processing fee', dueDate: '2026-10-11', amount: 5900, status: 'paid' }
const answer = (invoices, extra = {}) => ({ onboarded: true, invoices, invoicesAvailable: true, statusAvailable: true, ...extra })

async function renderPanel(url = '/invoices') {
  await act(async () => { render(<MemoryRouter initialEntries={[url]}><LasInvoices /></MemoryRouter>) })
}

beforeEach(() => {
  api.getMyLasInvoices.mockResolvedValue(answer([INVOICE, FEE]))
  if (!URL.createObjectURL) URL.createObjectURL = () => 'blob:doc'
  if (!URL.revokeObjectURL) URL.revokeObjectURL = () => {}
})
afterEach(() => { cleanup(); vi.clearAllMocks() })

describe('LAS invoices on the Invoice screen', () => {
  it('lists each invoice with its SAP number, amount, due date and status', async () => {
    await renderPanel()
    const table = screen.getByRole('table', { name: 'LAS invoices' })
    const row = within(table).getByText('FY:26-27/12').closest('tr')
    expect(within(row).getByText('Dues for Oct 2026')).toBeTruthy()
    expect(within(row).getByText('₹7,808.22')).toBeTruthy()
    expect(within(row).getByText('Overdue')).toBeTruthy()
    expect(within(row).getByText('31 Oct 2026')).toBeTruthy()
    expect(within(row).getByText('23000068')).toBeTruthy()
    // An invoice SAP has not numbered yet is still listed, with a dash for the number.
    expect(within(within(table).getByText('Processing fee').closest('tr')).getByText('Paid')).toBeTruthy()
  })

  it('opens the PDF and downloads it under the invoice number; nothing changes the invoice', async () => {
    await renderPanel()
    const row = screen.getByText('FY:26-27/12').closest('tr')
    await act(async () => { fireEvent.click(within(row).getByRole('button', { name: /Download invoice FY:26-27\/12/ })) })
    expect(api.downloadLoanDocument).toHaveBeenCalledWith('invoice', 'aW52LTEw', 'Invoice_FY_26-27_12.pdf')
    await act(async () => { fireEvent.click(within(row).getByRole('button', { name: /View/ })) })
    expect(await screen.findByRole('dialog', { name: 'Invoice' })).toBeTruthy()
    expect(screen.queryByRole('button', { name: /Delete|Replace|Edit|Upload/i })).toBeNull()
  })

  it('shows a new invoice by itself when LAS tells the portal something arrived', async () => {
    api.getMyLasInvoices.mockResolvedValueOnce(answer([FEE]))
    await renderPanel()
    expect(screen.queryByText('FY:26-27/12')).toBeNull()
    api.getMyLasInvoices.mockResolvedValue(answer([INVOICE, FEE]))
    await act(async () => { window.dispatchEvent(new Event(NOTIFICATION_CENTER_ARRIVED_EVENT)) })
    expect(screen.getByText('FY:26-27/12')).toBeTruthy()
    expect(api.getMyLasInvoices).toHaveBeenCalledTimes(2)
  })

  it('opens the very invoice a notification names (/invoices?invoice=<id>), and no other', async () => {
    await renderPanel('/invoices?invoice=aW52LWZlZQ')
    expect(await screen.findByRole('dialog', { name: 'Invoice' })).toBeTruthy()
    expect(api.fetchLoanDocumentUrl).toHaveBeenCalledWith('invoice', 'aW52LWZlZQ') // that invoice's own PDF
    cleanup()
    await renderPanel('/invoices?invoice=someone-elses-invoice')
    expect(screen.queryByRole('dialog')).toBeNull() // not this customer's: nothing opens, the list still shows
    expect(screen.getByRole('table', { name: 'LAS invoices' })).toBeTruthy()
  })

  it('keeps what is on screen when a quiet refresh fails', async () => {
    await renderPanel()
    api.getMyLasInvoices.mockRejectedValue(new Error('down'))
    await act(async () => { window.dispatchEvent(new Event(NOTIFICATION_CENTER_ARRIVED_EVENT)) })
    expect(screen.getByText('FY:26-27/12')).toBeTruthy()
    expect(screen.queryByRole('alert')).toBeNull()
  })

  it('says so when the invoices cannot be read, never an empty list as if there were none', async () => {
    api.getMyLasInvoices.mockRejectedValue(new Error('Your LAS invoices can’t be loaded right now. Please try again.'))
    await renderPanel()
    expect(screen.getByRole('alert').textContent).toMatch(/can’t be loaded/)
    expect(screen.queryByRole('table')).toBeNull()
  })

  it('says when LAS could not read the payment status, and when the invoices themselves cannot be shown', async () => {
    api.getMyLasInvoices.mockResolvedValue(answer([INVOICE], { statusAvailable: false }))
    await renderPanel()
    expect(screen.getByText(/Payment status can’t be checked right now/)).toBeTruthy()
    cleanup()
    api.getMyLasInvoices.mockResolvedValue(answer([], { invoicesAvailable: false }))
    await renderPanel()
    expect(screen.getByText(/Your invoices can’t be shown right now/)).toBeTruthy()
    expect(screen.queryByRole('table')).toBeNull()
  })

  it('shows a line when there are none yet, and nothing at all before the customer is set up with LAS', async () => {
    api.getMyLasInvoices.mockResolvedValue(answer([]))
    await renderPanel()
    expect(screen.getByText(/No LAS invoices yet/)).toBeTruthy()
    cleanup()
    api.getMyLasInvoices.mockResolvedValue({ onboarded: false, invoices: [] })
    await renderPanel()
    expect(screen.queryByText('LAS Invoices')).toBeNull()
  })
})
