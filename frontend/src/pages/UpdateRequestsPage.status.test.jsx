// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest'
import { act, cleanup, render, screen, within } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import AppRoutes from '../routes/AppRoutes'
import * as api from '../api/vendorApi'

/*
 * Change Requests: each request's status as the customer sees it (requested, forwarded with the checker, approved, returned, rejected),
 * the reason of a returned or rejected one, and that a new request can follow. Backend stubbed at the API module (isolated test data).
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
  sessionStorage.setItem('vendor-onboarding-auth', JSON.stringify({ email: 'n@x.test', vendor_id: 84, token: 't' }))
  await act(async () => { render(<MemoryRouter initialEntries={['/update-requests']}><AppRoutes /></MemoryRouter>) })
}

afterEach(() => { cleanup(); localStorage.clear(); sessionStorage.clear(); vi.clearAllMocks() })

describe('Change Requests: status, checker and reasons', () => {
  it('names each status as the request stands: requested, forwarded, approved, returned, rejected', async () => {
    await renderRequests([
      request({ request_id: 35, status: 'rejected', rejection_reason: 'Proof missing' }),
      request({ request_id: 34, status: 'returned', rejection_reason: 'Wrong city' }),
      request({ request_id: 33, status: 'approved' }),
      request({ request_id: 32, status: 'sent for approval', checker_actor: 'R. Iyer' }),
      request({ request_id: 31, status: 'update requested' }),
    ])
    const rowOf = (id) => screen.getAllByRole('row').find((row) => within(row).queryByText(`#${id}`))
    const badge = (id) => within(rowOf(id)).getAllByRole('cell')[3].textContent
    // The status cell holds the badge, then the reason when there is one.
    expect([31, 32, 33].map(badge)).toEqual(['Requested', 'Forwarded', 'Approved'])
    expect(badge(34)).toMatch(/^Returned/)
    expect(badge(35)).toMatch(/^Rejected/)
  })

  it('says which checker a forwarded request is with', async () => {
    await renderRequests([request({ status: 'sent for approval', maker_actioned_at: '2026-11-11 05:00:00', checker_actor: 'R. Iyer' })])
    const current = screen.getByText('Current Request').closest('section')
    expect(within(current).getByText('With the LAS Checker (R. Iyer)')).toBeTruthy()
    expect(within(current).getByText(/Now With the LAS Checker \(R\. Iyer\) for Approval/)).toBeTruthy()
  })

  it('shows the reason of a returned and of a rejected request in the list, and invites a new request after either', async () => {
    await renderRequests([
      request({ request_id: 32, status: 'rejected', rejection_reason: 'Proof missing' }),
      request({ request_id: 31, status: 'returned', rejection_reason: 'Wrong city' }),
    ])
    const rows = screen.getAllByRole('row').slice(1)
    expect(within(rows[0]).getByText('Reason: Proof missing')).toBeTruthy()
    expect(within(rows[1]).getByText('Reason: Wrong city')).toBeTruthy()
    // The newest request was rejected: called out, with its reason, and a new one can be sent from the profile.
    const banner = screen.getByRole('region', { name: 'Latest Request Rejected' })
    expect(within(banner).getByText(/Reason: “Proof missing”/)).toBeTruthy()
    expect(within(banner).getByText(/You can send a new request from your profile/)).toBeTruthy()
  })
})
