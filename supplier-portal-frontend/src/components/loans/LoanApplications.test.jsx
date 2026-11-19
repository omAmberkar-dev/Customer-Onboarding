// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { act, cleanup, fireEvent, render, screen, within } from '@testing-library/react'
import * as api from '../../api/vendorApi'
import LoanApplications from './LoanApplications'

/*
 * My loan applications (LoanApplications.jsx) with the backend stubbed at the API module (isolated test data in the shape
 * LAS's contract gives, passed on by loan_applications.py; never presented as live): LAS's status pills, Apply held while
 * one is with LAS, applying, the form's checks, and LAS's own refusals.
 */
vi.mock('../../api/vendorApi', async (importOriginal) => (await import('../../test/vendorApiMock')).mockVendorApi(await importOriginal(), {
  getMyLoanApplications: vi.fn(),
  submitLoanApplication: vi.fn(),
}))

const APP = {
  id: '1000-55', status: '01', statusLabel: 'Pending', statusText: 'Pending', requestedAmount: 2500000, currency: 'INR',
  tenureMonths: 12, startDate: '2026-12-01', endDate: '2027-11-30', purpose: 'Working capital for the season',
  collateral: [{ security_name: 'Reliance Industries', isin: 'INE002A01018', quantity: '1000' }], remarks: '',
  submittedAt: '2026-11-16T05:00:00Z', sanctionNo: '', decisionRemark: '',
}
const APPROVED = { ...APP, id: '1000-54', status: '02', statusLabel: 'Approved', statusText: 'Approved', sanctionNo: 'SN-77' }
const REJECTED = { ...APP, id: '1000-53', status: '03', statusLabel: 'Rejected', statusText: 'Rejected', decisionRemark: 'Not eligible' }
const REVERSED = { ...APP, id: '1000-52', status: '04', statusLabel: 'Reversed', statusText: 'Correction Required' }

async function renderSection() {
  await act(async () => { render(<LoanApplications />) })
  return screen.getByRole('region', { name: /My loan applications/i })
}
// An application is one table row group (a row of facts, and its details once opened).
const card = (id) => document.querySelector(`tbody[data-application="${id}"]`)
const openDetails = async (id) => { await act(async () => { fireEvent.click(within(card(id)).getByRole('button', { name: /Details/ })) }) }
const pill = (id) => card(id).querySelector('[data-status]')
const applyButton = () => screen.getByRole('button', { name: /Apply for a loan/i })
const dialog = () => screen.getByRole('dialog')
const type = (label, value) => fireEvent.change(within(dialog()).getByLabelText(label), { target: { value } })
const fillValidForm = () => {
  type(/Loan amount/, '500000')
  type(/Purpose of the loan/, 'Bridge finance')
  type('Security 1 name', 'Infosys')
  type('Security 1 quantity', '200')
}

beforeEach(() => {
  api.getMyLoanApplications.mockResolvedValue({ applications: [APPROVED], lasUnavailable: false })
})
afterEach(() => { cleanup(); vi.clearAllMocks() })

describe('My loan applications', () => {
  it('shows each application with LAS’s status as a pill, in LAS’s words', async () => {
    api.getMyLoanApplications.mockResolvedValue({ applications: [APP, APPROVED, REJECTED, REVERSED], lasUnavailable: false })
    const section = await renderSection()
    expect([APP, APPROVED, REJECTED, REVERSED].map((a) => [pill(a.id).dataset.status, pill(a.id).textContent])).toEqual([
      ['01', 'Pending'], ['02', 'Approved'], ['03', 'Rejected'], ['04', 'Correction Required'],
    ])
    expect(within(section).getAllByText('₹25,00,000.00').length).toBe(4)
    expect(within(card('1000-55')).getByText('12 months')).toBeTruthy()
    // The securities the customer listed sit under the row's Details.
    await openDetails('1000-55')
    expect(within(card('1000-55')).getByText(/Reliance Industries \(INE002A01018\) × 1000/)).toBeTruthy()
    // Approved: the sanction number.
    expect(within(card('1000-54')).getByText('SN-77')).toBeTruthy()
    // Rejected: LAS's remark, and the customer may apply again.
    expect(within(card('1000-53')).getByText(/Reason: Not eligible/).textContent).toBe('Reason: Not eligible. You can apply again.')
    // Correction Required: LAS's maker is correcting it.
    expect(within(card('1000-52')).getByText(/LAS is correcting this application/)).toBeTruthy()
    // There is no Submitted-to-LAS / Decision stepper any more (removed 2026-11-19): the status pill says where it stands.
    expect(screen.queryByRole('list', { name: /progress/ })).toBeNull()
    expect(screen.queryByText('Submitted to LAS')).toBeNull()
    // The old portal-only workflow is gone.
    expect(screen.queryByRole('button', { name: /Correct & resubmit/ })).toBeNull()
  })

  it('lists the applications as one table, a row each, with clear headings', async () => {
    api.getMyLoanApplications.mockResolvedValue({ applications: [APP, APPROVED], lasUnavailable: false })
    await renderSection()
    const table = screen.getByRole('table', { name: 'My loan applications' })
    expect(within(table).getAllByRole('columnheader').map((h) => h.textContent)).toEqual([
      'Application', 'Loan Type', 'Amount', 'Tenure', 'Start Date', 'End Date', 'Submitted', 'Penal Interest', 'Sanction No.', 'Status', 'Details',
    ])
    expect(within(table).getAllByRole('row').length).toBe(3) // the headings and one row per application
    // The details stay closed until asked for, so the list reads as a table, not a stack of cards.
    expect(within(card('1000-55')).queryByText(/Securities:/)).toBeNull()
  })

  it('keeps Apply on when every application is decided (Approved / Rejected)', async () => {
    api.getMyLoanApplications.mockResolvedValue({ applications: [APPROVED, REJECTED], lasUnavailable: false })
    await renderSection()
    expect(applyButton().disabled).toBe(false)
  })

  it.each([['Pending (01)', APP], ['Correction Required (04)', REVERSED]])('keeps Apply off while one is %s', async (_, open) => {
    api.getMyLoanApplications.mockResolvedValue({ applications: [open, REJECTED], lasUnavailable: false })
    await renderSection()
    expect(applyButton().disabled).toBe(true)
    expect(screen.getByText('You can apply again once LAS has decided your current application.')).toBeTruthy()
  })

  it('says when LAS cannot be read, and when the applications cannot be loaded at all', async () => {
    api.getMyLoanApplications.mockResolvedValue({ applications: [], lasUnavailable: true })
    await renderSection()
    expect(screen.getByText('LAS can’t be reached right now, so your applications can’t be shown. Please try again in a little while.')).toBeTruthy()
    expect(screen.queryByText(/You have no loan applications yet/)).toBeNull()
    expect(applyButton().disabled).toBe(true)
    cleanup()
    api.getMyLoanApplications.mockRejectedValue(new Error('Your loan applications can’t be loaded right now. Please try again in a little while.'))
    await renderSection()
    expect(screen.getByText('Your loan applications can’t be loaded right now. Please try again in a little while.')).toBeTruthy()
    expect(applyButton().disabled).toBe(true) // whether one is open is not known
    expect(screen.queryByText(/₹0/)).toBeNull()
  })

  it('a customer with none yet is invited to apply', async () => {
    api.getMyLoanApplications.mockResolvedValue({ applications: [], lasUnavailable: false })
    await renderSection()
    expect(screen.getByText(/You have no loan applications yet/)).toBeTruthy()
    expect(applyButton().disabled).toBe(false)
  })

  it('checks the form before sending, then sends the application to LAS', async () => {
    api.getMyLoanApplications.mockResolvedValue({ applications: [], lasUnavailable: false })
    api.submitLoanApplication.mockResolvedValue({ application: { ...APP, id: '1000-60' } })
    await renderSection()
    await act(async () => { fireEvent.click(applyButton()) })
    expect(within(dialog()).getByRole('heading', { name: 'Apply for a loan' })).toBeTruthy()
    await act(async () => { fireEvent.click(within(dialog()).getByRole('button', { name: /Submit application/ })) })
    expect(api.submitLoanApplication).not.toHaveBeenCalled()
    expect(within(dialog()).getByRole('alert').textContent).toContain('Enter the loan amount you need.')
    expect(within(dialog()).getByText('Purpose of the loan is required.')).toBeTruthy()
    expect(within(dialog()).getByText('Security 1: name is required.')).toBeTruthy()

    type(/Loan amount/, '500000')
    type(/Purpose of the loan/, 'Bridge finance')
    type('Security 1 name', 'Infosys')
    type('Security 1 ISIN', 'BAD')
    type('Security 1 quantity', '200')
    await act(async () => { fireEvent.click(within(dialog()).getByRole('button', { name: /Submit application/ })) })
    expect(within(dialog()).getAllByText('Security 1: the ISIN must be 12 characters, like INE002A01018.').length).toBeGreaterThan(0)
    expect(within(dialog()).getByLabelText('Security 1 ISIN').getAttribute('aria-invalid')).toBe('true')
    type('Security 1 ISIN', '')
    // A second security can be added and removed again.
    await act(async () => { fireEvent.click(within(dialog()).getByRole('button', { name: /Add a security/ })) })
    expect(within(dialog()).getByLabelText('Security 2 name')).toBeTruthy()
    await act(async () => { fireEvent.click(within(dialog()).getByRole('button', { name: 'Remove security 2' })) })
    expect(within(dialog()).queryByLabelText('Security 2 name')).toBeNull()

    await act(async () => { fireEvent.click(within(dialog()).getByRole('button', { name: /Submit application/ })) })
    expect(api.submitLoanApplication).toHaveBeenCalledWith({
      requested_amount: '500000', tenure_months: null, start_date: null, purpose: 'Bridge finance',
      collateral: [{ security_name: 'Infosys', isin: null, quantity: '200' }], customer_remarks: null,
    })
    expect(screen.queryByRole('dialog')).toBeNull()
    expect(screen.getByText('Sent to LAS. Application 1000-60 is Pending with the LAS maker.')).toBeTruthy()
    expect(api.getMyLoanApplications).toHaveBeenCalledTimes(2)
  })

  it.each([
    [409, 'You already have a loan application pending with LAS (1000-55).', 2],
    [422, 'Your SAP business partner has not been created yet.', 1],
    [503, 'Your application could not be sent to LAS right now. Please try again in a little while.', 1],
  ])('shows LAS’s own refusal as it says (%i)', async (status, said, loads) => {
    api.submitLoanApplication.mockRejectedValue(Object.assign(new Error(said), { status }))
    await renderSection()
    await act(async () => { fireEvent.click(applyButton()) })
    fillValidForm()
    await act(async () => { fireEvent.click(within(dialog()).getByRole('button', { name: /Submit application/ })) })
    expect(within(dialog()).getByRole('alert').textContent).toContain(said)
    expect(api.getMyLoanApplications).toHaveBeenCalledTimes(loads) // a 409 reloads to show the pending one
  })
})

describe('What the LAS maker set', () => {
  const MAKER_LINE = {
    lineNo: 1, security: 'Infosys', securityClass: 'Equity', isin: 'INE009A01021', quantity: 200, unitValue: 1500, value: 300000,
    ltvPct: 50, maxLoanAmount: 150000, currency: 'INR', pledgeStatus: 'Pending', dealNo: '',
  }

  it('shows the loan type, penal interest and the collateral set by LAS', async () => {
    api.getMyLoanApplications.mockResolvedValue({ applications: [
      { ...APP, loanType: { code: 'LAS', label: 'Loan against shares' }, penalInterest: 2, lasCollateral: [MAKER_LINE] },
      { ...APPROVED, loanType: 'Credit Line', lasCollateral: [] },
    ], lasUnavailable: false })
    await renderSection()
    expect(within(card('1000-55')).getByText('Loan against shares')).toBeTruthy()
    expect(within(card('1000-55')).getByText('2% p.a.')).toBeTruthy()
    await openDetails('1000-55')
    const table = within(card('1000-55')).getByRole('table', { name: 'Collateral (Set by LAS)' })
    const [row] = within(table).getAllByRole('row').slice(1)
    expect(within(row).getAllByRole('cell').map((c) => c.textContent)).toEqual(['InfosysINE009A01021', '200', '₹1,500.00', '₹3,00,000.00', '50%', '₹1,50,000.00', 'Pending'])
    expect(within(card('1000-55')).getByText('Set by LAS')).toBeTruthy()
    // Nothing set by the maker yet: no table; the string loan type reads as it is.
    expect(within(card('1000-54')).getByText('Credit Line')).toBeTruthy()
    expect(within(card('1000-54')).queryByRole('table')).toBeNull()
  })

  it('an older LAS without the new keys shows the card as before', async () => {
    api.getMyLoanApplications.mockResolvedValue({ applications: [APP], lasUnavailable: false })
    await renderSection()
    expect(within(card('1000-55')).queryByText('Loan type')).toBeNull()
    expect(within(card('1000-55')).queryByText('Penal interest')).toBeNull()
    expect(within(card('1000-55')).queryByRole('table')).toBeNull()
  })
})
