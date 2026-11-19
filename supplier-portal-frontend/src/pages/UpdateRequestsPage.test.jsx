// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest'
import { act, cleanup, fireEvent, render, screen, within } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import AppRoutes from '../routes/AppRoutes'
import * as api from '../api/vendorApi'

/*
 * Change Requests through the real routes, with the backend stubbed at the API module (isolated test data in the shape
 * GET /vendors/update-requests answers, never presented as live): LAS's maker then checker on the timeline, and a request
 * the maker returned to the customer.
 */
vi.mock('../api/vendorApi', async (importOriginal) => (await import('../test/vendorApiMock')).mockVendorApi(await importOriginal(), {
  getUpdateRequests: vi.fn(),
}))

const request = (overrides) => ({
  request_id: 31, vendor_id: 84, status: 'update requested', changed_fields: ['city'], old_values: { city: 'Pune' }, new_values: { city: 'Mumbai' },
  requested_at: '2026-11-10 05:00:00', maker_actioned_at: null, checker_actioned_at: null, rejection_reason: null, applied_at: null,
  updated_at: '2026-11-10 05:00:00', ...overrides,
})

async function renderRequests(rows) {
  api.getUpdateRequests.mockResolvedValue(rows)
  // The session lives in sessionStorage (context/AuthContext.jsx, 2026-11-16).
  sessionStorage.setItem('vendor-onboarding-auth', JSON.stringify({ email: 'n@x.test', vendor_id: 84, token: 't' }))
  await act(async () => { render(<MemoryRouter initialEntries={['/update-requests']}><AppRoutes /></MemoryRouter>) })
}
const timeline = (container) => within(container).getAllByRole('listitem').filter((li) => li.dataset.state).map((li) => [li.querySelector('p').textContent, li.dataset.state])

afterEach(() => { cleanup(); localStorage.clear(); sessionStorage.clear(); vi.clearAllMocks() })

describe('Change Requests', () => {
  it('shows a pending request with the LAS checker after the LAS maker verified it', async () => {
    await renderRequests([request({ status: 'sent for approval', maker_actioned_at: '2026-11-11 05:00:00' })])
    const current = screen.getByText('Current Request').closest('section')
    expect(timeline(current)).toEqual([
      ['Request Sent', 'done'], ['LAS Maker Review', 'done'], ['LAS Checker Review', 'active'], ['Approved', 'pending'],
    ])
    expect(within(current).getByText('With the LAS Checker')).toBeTruthy()
    expect(within(current).getByText(/Now With the LAS Checker for Approval/)).toBeTruthy()
  })

  it('a returned request: badge, the reviewer’s reason, and that the details are unchanged', async () => {
    await renderRequests([request({ status: 'returned', maker_actioned_at: '2026-11-11 05:00:00', rejection_reason: 'Wrong city spelling' })])
    // No request in review, so no current request; the returned one is called out instead.
    expect(screen.queryByText('Current Request')).toBeNull()
    const banner = screen.getByRole('region', { name: 'Latest Request Returned' })
    expect(within(banner).getByText(/Reviewer’s reason: “Wrong city spelling”/)).toBeTruthy()
    const row = screen.getAllByRole('row')[1]
    expect(within(row).getByText('Returned')).toBeTruthy()
    await act(async () => { fireEvent.click(row) })
    const detail = screen.getByRole('dialog', { name: 'Update Request Details' })
    expect(within(detail).getByText('Returned for Correction — Your Existing Details Are Unchanged. You Can Send a New Request.')).toBeTruthy()
    expect(within(detail).getByRole('alert').textContent).toBe('Reviewer’s reason: Wrong city spelling')
    expect(timeline(detail)).toEqual([
      ['Request Sent', 'done'], ['LAS Maker Review', 'returned'], ['LAS Checker Review', 'pending'], ['Returned', 'pending'],
    ])
  })

  it('filters returned requests, and says how the LAS maker and checker work, before disbursement only', async () => {
    await renderRequests([request({ request_id: 32, status: 'approved' }), request({ status: 'returned', rejection_reason: 'x' })])
    await act(async () => { fireEvent.click(screen.getByRole('tab', { name: 'Returned' })) })
    const rows = screen.getAllByRole('row').slice(1)
    expect(rows.map((r) => within(r).getAllByRole('cell')[0].textContent)).toEqual(['#31'])
    expect(screen.getByText('2. A LAS Maker Verifies It')).toBeTruthy()
    expect(screen.getByText('3. A LAS Checker Approves It')).toBeTruthy()
    expect(screen.getByText(/Details Can Be Changed Only Before Your Loan Is Disbursed/)).toBeTruthy()
  })

  it('a rejection by the LAS checker stops at the checker', async () => {
    await renderRequests([request({ status: 'rejected', maker_actioned_at: '2026-11-11 05:00:00', checker_actioned_at: '2026-11-12 05:00:00', rejection_reason: 'Proof missing' })])
    await act(async () => { fireEvent.click(screen.getAllByRole('row')[1]) })
    const detail = screen.getByRole('dialog', { name: 'Update Request Details' })
    expect(timeline(detail)).toEqual([
      ['Request Sent', 'done'], ['LAS Maker Review', 'done'], ['LAS Checker Review', 'failed'], ['Rejected', 'failed'],
    ])
    expect(within(detail).getByRole('alert').textContent).toBe('Reason: Proof missing')
  })
})
