// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest'
import { act, cleanup, fireEvent, render, screen, within } from '@testing-library/react'
import * as api from '../../api/vendorApi'
import SanctionDetailsDialog from './SanctionDetailsDialog'

vi.mock('../../api/vendorApi', async (importOriginal) => (await import('../../test/vendorApiMock')).mockVendorApi(await importOriginal(), {
  getMyLoanApplications: vi.fn(),
  getMyLoans: vi.fn(),
  resubmitLoanApplication: vi.fn(),
}))
vi.mock('../../utils/finance', async (importOriginal) => ({
  ...(await importOriginal()),
  useFinance: () => ({ data: { facilities: [{ id: 'f', sanctionNo: '100146', currency: 'INR', sanctionedAmount: 190220, utilised: 50000, available: 140220, outstandingPrincipal: 50000 }] }, error: '', loading: false }),
}))

const PUSHBACK = { status: 'Returned to Customer', round: 1, returnedAt: '2026-11-25T05:00:00Z', remarks: 'Please correct the amount.',
  items: [{ field_key: 'requestedAmount', label: 'Loan amount', remark: 'Does not match the securities' }] }
const APPROVED = { id: '9990-1', status: '02', statusText: 'Approved', sanctionNo: '100146', requestedAmount: 200000, currency: 'INR', loanType: { code: 'LAS', label: 'LAS' }, penalInterest: 18,
  startDate: '2026-11-24', endDate: '2029-11-30', purpose: 'Working capital', lasCollateral: [], collateral: [] }
const RETURNED = { id: '9990-2', status: '01', statusText: 'Returned to Customer', sanctionNo: '', requestedAmount: 500000, currency: 'INR', tenureMonths: 12, startDate: '2027-01-10',
  purpose: 'Bridge', remarks: '', collateral: [], pushback: PUSHBACK }
const SANCTIONS = [
  { id: '9990-1', sanctionNo: '100146', status: 'approved', statusLabel: 'Approved', limit: 190220, currency: 'INR', startDate: '2026-11-24', endDate: '2029-11-30',
    fees: [{ id: 'f1', description: 'Loan: Processing Fees', amount: 500, currency: 'INR', tax: { total: 90 }, total: 590, date: '2026-11-24' }], collateral: [] },
]

afterEach(() => { cleanup(); vi.clearAllMocks() })
const open = async (props) => { await act(async () => { render(<SanctionDetailsDialog onClose={() => {}} {...props} />) }) }

describe('Sanction details pop-up', () => {
  it('opens from an Application Number with that sanction’s details: the amount LAS processed, the product as LAS, the facility and the fees', async () => {
    api.getMyLoanApplications.mockResolvedValue({ applications: [APPROVED, RETURNED] })
    api.getMyLoans.mockResolvedValue({ sanctions: SANCTIONS })
    await open({ applicationId: '9990-1' })
    const dialog = screen.getByRole('dialog')
    expect(within(dialog).getByRole('heading', { name: 'Sanction 100146' })).toBeTruthy()
    // LAS's summary strip leads with the sanction's limit (what LAS processed), not the amount applied for; the Sanction section keeps the limit too.
    expect(dialog.querySelector('.detail-strip')).not.toBeNull()
    expect(dialog.querySelector('.detail-strip .lead')?.textContent).toContain('1,90,220')
    expect(within(dialog).getByText('Limit').closest('div').textContent).toContain('₹1,90,220.00')
    // The sanction's Product Type is LAS.
    expect(within(dialog).getAllByText('LAS').length).toBeGreaterThan(0)
    expect(within(dialog).queryByText('Term Loan')).toBeNull()
    expect(within(dialog).getByText('Facility')).toBeTruthy()
    expect(within(dialog).getByText('Loan: Processing Fees')).toBeTruthy()
    // Read-only: nothing to fill in on an approved sanction.
    expect(within(dialog).queryByRole('textbox')).toBeNull()
  })

  it('opens from a Facility Number, finding the application by its sanction number', async () => {
    api.getMyLoanApplications.mockResolvedValue({ applications: [APPROVED, RETURNED] })
    api.getMyLoans.mockResolvedValue({ sanctions: SANCTIONS })
    await open({ sanctionNo: '100146' })
    const dialog = screen.getByRole('dialog')
    expect(within(dialog).getByText('9990-1', { selector: 'dd' })).toBeTruthy()
    expect(within(dialog).getByText('Working capital')).toBeTruthy()
  })

  it('a returned application shows LAS’s remarks, highlights only the requested field, and resubmits only that correction', async () => {
    const onResubmitted = vi.fn()
    const onClose = vi.fn()
    api.getMyLoanApplications.mockResolvedValue({ applications: [APPROVED, RETURNED] })
    api.getMyLoans.mockResolvedValue({ sanctions: SANCTIONS })
    api.resubmitLoanApplication.mockResolvedValue({ application: {} })
    await open({ applicationId: '9990-2', onResubmitted, onClose })
    const dialog = screen.getByRole('dialog')
    expect(within(dialog).getByText(/Please correct the amount\./)).toBeTruthy()
    await act(async () => { fireEvent.click(within(dialog).getAllByRole('button', { name: 'Correct and Resubmit' })[0]) })
    const amount = within(dialog).getByLabelText(/^Loan amount/)
    expect(amount.readOnly).toBe(false)
    expect(amount.className).toContain('app-field--flagged')
    expect(within(dialog).getByLabelText(/^Purpose/).readOnly).toBe(true)
    await act(async () => { fireEvent.change(amount, { target: { value: '600000' } }) })
    await act(async () => { fireEvent.click(within(dialog).getByRole('button', { name: /Resubmit to LAS/ })) })
    expect(api.resubmitLoanApplication).toHaveBeenCalledWith('9990-2', { changes: { requestedAmount: 600000 }, confirmed: [] })
    expect(onResubmitted).toHaveBeenCalled()
    expect(onClose).toHaveBeenCalled()
  })

  it('says so when the number matches nothing LAS holds for the customer', async () => {
    api.getMyLoanApplications.mockResolvedValue({ applications: [] })
    api.getMyLoans.mockResolvedValue({ sanctions: [] })
    await open({ sanctionNo: '999' })
    expect(screen.getByRole('status').textContent).toContain('couldn’t find the details of sanction 999')
  })
})
