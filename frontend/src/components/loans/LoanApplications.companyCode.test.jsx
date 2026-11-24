// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest'
import { act, cleanup, fireEvent, render, screen, within } from '@testing-library/react'
import * as api from '../../api/vendorApi'
import LoanApplications from './LoanApplications'

/*
 * The company code of "New loan application" is the one LAS lends in (9990), picked from SAP's whole list by its code. A list without
 * it does not open the form, and no other record (the first, 0001, above all) stands in. This is a file of its own because the form
 * keeps a pick list it has read for a while (las/src/api/endpoints.js), so a list must not be shared with other tests.
 */
vi.mock('../../api/vendorApi', async (importOriginal) => (await import('../../test/vendorApiMock')).mockVendorApi(await importOriginal(), {
  getMyLoanApplications: vi.fn(),
  submitLasSanction: vi.fn(),
  getLasLookup: vi.fn(async (path) => LOOKUPS[path] || { records: [] }),
}))

const LOOKUPS = {
  'sap/business-partners': { records: [{ partner: '1000123', name: 'Neekhat A', customerType: 'Organization' }] },
  // SAP's list as LAS gives it: 0001 first, and no 9990.
  'sap/company-codes': { records: [{ code: '0001', name: 'SAP SE' }, { code: '0003', name: 'Other' }, { code: '1000', name: 'Template' }] },
}

afterEach(() => { cleanup(); vi.clearAllMocks() })

describe('The company code of a new loan application', () => {
  it('does not open the form when the lending company code is not in SAP’s list, and never takes another one', async () => {
    api.getMyLoanApplications.mockResolvedValue({ applications: [], lasUnavailable: false })
    api.getReadiness.mockResolvedValue({ demat: { ready: true, missing: [], request: null }, bank: { ready: true, missing: [], request: null }, unavailable: false })
    await act(async () => { render(<LoanApplications />) })
    await act(async () => { fireEvent.click(screen.getByRole('button', { name: /Apply for a loan/i })) })
    const dialog = screen.getByRole('dialog')
    expect(within(dialog).getByRole('alert').textContent).toBe('Your company code is not set up yet. Please try again shortly or contact your relationship manager.')
    expect(within(dialog).queryByLabelText(/Purpose of loan/)).toBeNull()
    expect(within(dialog).queryByLabelText(/Company code/)).toBeNull()
    expect(api.submitLasSanction).not.toHaveBeenCalled()
  })
})
