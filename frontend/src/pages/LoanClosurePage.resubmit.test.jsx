// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { act, cleanup, fireEvent, render, screen, within } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import * as api from '../api/vendorApi'
import LoanClosurePage from './LoanClosurePage'

/*
 * A loan closure request LAS returned to the customer (Pushback to Customer, Stage 1): it shows as Returned for correction with LAS's remark and who
 * returned it, and the note can be corrected and the same request sent back (PUT /vendors/me/loan-closure/requests/<id>). Isolated test data.
 */
vi.mock('../components/layout/AppShell', () => ({ default: ({ children }) => <div>{children}</div> }))
vi.mock('../components/agreement/PdfDocument', () => ({ default: () => null }))
vi.mock('../api/vendorApi', async (importOriginal) => (await import('../test/vendorApiMock')).mockVendorApi(await importOriginal(), {
  getClosureOptions: vi.fn(),
  getClosureRequests: vi.fn(),
  resubmitClosureRequest: vi.fn(),
}))

const PUSHBACK = { status: 'Returned to Customer', round: 1, entityRound: 1, remarks: 'Please explain why you want this loan closed.', returnedAt: '2026-12-05T10:00:00', returnedBy: 'maker', whole: true, etag: 'e', items: [] }
const RETURNED = {
  id: 'CR-AAAA1111', status: 'Returned for correction', stage: 'Returned', source: 'customer', facilityId: '1000-5', sanctionNo: '9', amount: 500000, currency: 'INR',
  requestedAt: '2026-11-23T10:00:00', note: 'please', remark: PUSHBACK.remarks, approvedOn: '', closedOn: '', documents: [], history: [], pushback: PUSHBACK,
}

const open = () => render(<MemoryRouter initialEntries={['/loan-closure?request=CR-AAAA1111']}><LoanClosurePage /></MemoryRouter>)

beforeEach(() => {
  vi.clearAllMocks()
  api.getClosureOptions.mockResolvedValue({ facilities: [], unavailable: false })
  api.getClosureRequests.mockResolvedValue({ requests: [RETURNED], unavailable: false })
})
afterEach(cleanup)

describe('a returned loan closure request', () => {
  it('shows who returned it, LAS’s remark, and sends the corrected note back as the same request', async () => {
    api.resubmitClosureRequest.mockResolvedValue({ request: { ...RETURNED, status: 'Pending with Maker', pushback: null } })
    open()
    const drawer = await screen.findByRole('dialog')
    const notice = within(drawer).getByRole('region', { name: 'Returned for correction' })
    expect(within(notice).getByText(/Returned by the LAS Maker/)).toBeTruthy()
    expect(within(notice).getByText('Please explain why you want this loan closed.')).toBeTruthy()
    fireEvent.click(within(drawer).getByRole('button', { name: 'Correct and Resubmit' }))
    const form = within(drawer).getByRole('form', { name: /Correct closure request CR-AAAA1111/ })
    const note = within(form).getByLabelText(/Remarks/)
    expect(note.value).toBe('please')
    fireEvent.change(note, { target: { value: 'The loan is fully repaid.' } })
    await act(async () => { fireEvent.click(within(form).getByRole('button', { name: 'Resubmit to LAS' })) })
    expect(api.resubmitClosureRequest).toHaveBeenCalledWith('CR-AAAA1111', { note: 'The loan is fully repaid.' })
    expect(await screen.findByText(/Resubmitted\. Your loan closure request is back with your Relationship Manager/)).toBeTruthy()
    expect(api.getClosureRequests).toHaveBeenCalledTimes(2) // reloaded
  })

  it('shows the backend’s refusal and keeps the form open', async () => {
    api.resubmitClosureRequest.mockRejectedValue(Object.assign(new Error('This request is no longer returned.'), { status: 409 }))
    open()
    const drawer = await screen.findByRole('dialog')
    fireEvent.click(within(drawer).getByRole('button', { name: 'Correct and Resubmit' }))
    await act(async () => { fireEvent.click(within(drawer).getByRole('button', { name: 'Resubmit to LAS' })) })
    expect(within(drawer).getByRole('alert').textContent).toContain('This request is no longer returned.')
    expect(within(drawer).getByRole('button', { name: 'Resubmit to LAS' }).disabled).toBe(false)
  })

  it('offers no correction on a request that is not returned', async () => {
    api.getClosureRequests.mockResolvedValue({ requests: [{ ...RETURNED, status: 'Pending with Maker', pushback: null, remark: '' }], unavailable: false })
    open()
    await screen.findByRole('dialog')
    expect(screen.queryByRole('button', { name: 'Correct and Resubmit' })).toBeNull()
  })
})
