// @vitest-environment jsdom
import ToastRegion from '../common/Toast'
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
  submitLasSanction: vi.fn(),
  getLasLookup: vi.fn(async (path) => LOOKUPS[path] || { records: [] }),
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
const field = (label) => within(dialog()).getByLabelText(label)
const type = (label, value) => fireEvent.change(field(label), { target: { value } })
// LAS's pick lists are Combo buttons: open the one named, then pick the option.
const pick = async (name, option) => {
  await act(async () => { fireEvent.click(within(dialog()).getByRole('combobox', { name })) })
  await act(async () => { fireEvent.click(screen.getByRole('option', { name: option })) })
}
const submitButton = () => within(dialog()).getByRole('button', { name: 'Submit application' })
// LAS asks before sending: its confirm sits in a dialog of its own, after the form's, with the same button name.
const confirmButton = () => { const all = screen.getAllByRole('button', { name: 'Submit application' }); return all[all.length - 1] }
// Everything LAS's form asks for except the purpose (unless `purpose` is given): one Equity security (23C) from the
// collateral master, priced by FSDB, so LAS values it and sets the sanction amount.
const fillValidForm = async ({ purpose = 'Bridge finance' } = {}) => {
  await pick('Collateral type, line 1', 'Equity')
  await pick('Security, line 1', 'Reliance Industries')
  await act(async () => { fireEvent.change(field('Quantity, line 1'), { target: { value: '200' } }) })
  if (purpose) type(/Purpose of loan/, purpose)
  await act(async () => { await new Promise((r) => setTimeout(r, 0)) })
}
// The sanction's lookups as LAS's own endpoints answer them (the portal's stand-in reads them through getLasLookup).
const LOOKUPS = {
  'sap/business-partners': { records: [{ partner: '1000123', name: 'Neekhat A', customerType: 'Organization' }] },
  // SAP's whole company code list, as LAS gives it: the lending company code (9990) is not first.
  'sap/company-codes': { records: [{ code: '0001', name: 'SAP SE' }, { code: '1000', name: 'Template' }, { code: '9990', name: 'Lending Company' }] },
  'sap/sanction-collateral-types': { records: [{ code: '23C' }, { code: '23B' }] },
  // A master record is keyed by its SAP entity set and security class, as a collateral line submits them.
  'sap/collateral-master': { records: [{ id: 'ZFS_LAS_WEB_T002/200300', entitySet: 'ZFS_LAS_WEB_T002', securityClass: '200300', isin: 'INE002A01018', longName: 'Reliance Industries', productType: '23C', lendable: true, ltvPercent: 50 }] },
  'fsdb/rates': { rates: [{ isin: 'INE002A01018', price: 2500, timeIst: '2026-11-16 10:00:00' }], unavailable: [] },
  'fsdb/tickers': { tickers: [] },
  'sap/product-types': { records: [] },
}

const READY = { demat: { ready: true, missing: [], request: null }, bank: { ready: true, missing: [], request: null }, unavailable: false }
const DEMAT_MISSING = [{ key: 'dp_id', label: 'DP ID' }, { key: 'bo_id', label: 'BO ID' }]
beforeEach(() => {
  api.getMyLoanApplications.mockResolvedValue({ applications: [APPROVED], lasUnavailable: false })
  api.getReadiness.mockResolvedValue(READY)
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
      'Application', 'Loan Type', 'Amount', 'Tenure', 'Start Date', 'End Date', 'Submitted', 'Penal Interest', 'Sanction No.', 'Utilised', 'Outstanding', 'Available', 'Drawdowns', 'Valid Until', 'Status', 'Details',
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

  it.each([['Pending (01)', APP], ['Correction Required (04)', REVERSED]])('keeps Apply on while one is %s', async (_, open) => {
    api.getMyLoanApplications.mockResolvedValue({ applications: [open, REJECTED], lasUnavailable: false })
    await renderSection()
    expect(applyButton().disabled).toBe(false)
    expect(screen.queryByText(/Once Your Current Application Is Decided/)).toBeNull()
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
    expect(screen.getByText('No Loan Applications Yet.')).toBeTruthy()
    expect(applyButton().disabled).toBe(false)
  })

  it('checks the form before sending, then sends the application to LAS', async () => {
    api.getMyLoanApplications.mockResolvedValue({ applications: [], lasUnavailable: false })
    api.submitLasSanction.mockResolvedValue({ application: { ...APP, id: '1000-60' } })
    await renderSection()
    await act(async () => { fireEvent.click(applyButton()) })
    expect(within(dialog()).getByRole('heading', { name: 'New Loan Application' })).toBeTruthy()
    // The customer, the customer type and the company code are not shown (2026-11-25); they are still sent, below. The penal interest is LAS's, not typed.
    expect(within(dialog()).queryByLabelText(/^Customer$/)).toBeNull()
    expect(within(dialog()).queryByLabelText(/Customer type/)).toBeNull()
    expect(within(dialog()).queryByLabelText(/Company code/)).toBeNull()
    // a worked-out value is plain text under its caption (no input box)
    expect(within(dialog()).getByText(/Penal interest/).closest('label').querySelector('data').textContent).toBe('18%')
    // LAS's form stops at the first thing wrong, named by its field.
    await act(async () => { fireEvent.click(submitButton()) })
    expect(api.submitLasSanction).not.toHaveBeenCalled()
    expect(within(dialog()).getAllByRole('alert').length).toBeGreaterThan(0)

    await fillValidForm({ purpose: '' })
    await act(async () => { fireEvent.click(submitButton()) })
    expect(api.submitLasSanction).not.toHaveBeenCalled()
    expect(within(dialog()).getAllByRole('alert').map((a) => a.textContent).join(' ')).toContain('Purpose of loan: Enter the purpose of the loan.')

    type(/Purpose of loan/, 'Bridge finance')
    await act(async () => { fireEvent.click(submitButton()) })
    // LAS asks before it is sent to its maker.
    await act(async () => { fireEvent.click(confirmButton()) })
    expect(api.submitLasSanction).toHaveBeenCalledWith(expect.objectContaining({ purpose: 'Bridge finance', companyCode: '9990', partner: '1000123', customerType: 'Organization' }))
    expect(api.submitLasSanction.mock.calls[0][0].companyCode).not.toBe('0001')
    expect(screen.queryByRole('dialog')).toBeNull()
    render(<ToastRegion />) // the app mounts this once (App.jsx); the sent message is a toast
    expect(screen.getByText('Sent to LAS. Application 1000-60 is Pending with the LAS maker.')).toBeTruthy()
    expect(api.getMyLoanApplications).toHaveBeenCalledTimes(2)
  })

  it.each([
    [409, 'You already have a loan application pending with LAS (1000-55).', 2],
    [422, 'Your SAP business partner has not been created yet.', 1],
    [503, 'Your application could not be sent to LAS right now. Please try again in a little while.', 1],
  ])('shows LAS’s own refusal as it says (%i)', async (status, said, loads) => {
    api.submitLasSanction.mockRejectedValue(Object.assign(new Error(said), { status }))
    await renderSection()
    await act(async () => { fireEvent.click(applyButton()) })
    await fillValidForm()
    await act(async () => { fireEvent.click(submitButton()) })
    await act(async () => { fireEvent.click(confirmButton()) })
    expect(within(dialog()).getAllByRole('alert').map((a) => a.textContent).join(' ')).toContain(said)
    expect(api.getMyLoanApplications).toHaveBeenCalledTimes(loads) // a 409 reloads to show the pending one
  })
})

describe('Status tabs, as LAS’s Applications & Sanctions screen has them', () => {
  const IN_AGREEMENT = { ...APP, id: '1000-60', stage: '10' }
  const RETURNED_TO_CUSTOMER = { ...APP, id: '1000-61', pushback: { status: 'Returned to Customer', round: 1, remarks: 'Fix the quantity', items: [] } }
  const tab = (name) => screen.getByRole('tab', { name: new RegExp(`^${name}`) })
  const countOf = (name) => tab(name).querySelector('span').textContent
  const choose = async (name) => { await act(async () => { fireEvent.click(tab(name)) }) }
  beforeEach(() => {
    api.getMyLoanApplications.mockResolvedValue({ applications: [APP, APPROVED, REJECTED, REVERSED, IN_AGREEMENT, RETURNED_TO_CUSTOMER], lasUnavailable: false })
  })

  it('counts each tab, opens on All, and lists only that status when one is chosen', async () => {
    await renderSection()
    expect(tab('All').getAttribute('aria-selected')).toBe('true')
    expect(['All', 'Approved', 'Pending', 'Reversed', 'Rejected', 'Agreement & Pledging'].map(countOf)).toEqual(['6', '1', '1', '2', '1', '1'])
    expect(card('1000-55')).toBeTruthy()
    await choose('Approved')
    expect(card('1000-54')).toBeTruthy()
    expect(card('1000-55')).toBeNull()
    await choose('Rejected')
    expect(card('1000-53')).toBeTruthy()
    expect(card('1000-54')).toBeNull()
  })

  it('puts LAS’s status 04 and an application returned to the customer under Reversed, and an agreement-stage one under Agreement & Pledging, not Pending', async () => {
    await renderSection()
    await choose('Reversed')
    expect(card('1000-52')).toBeTruthy()
    expect(card('1000-61')).toBeTruthy()
    expect(card('1000-55')).toBeNull()
    await choose('Agreement & Pledging')
    expect(card('1000-60')).toBeTruthy()
    await choose('Pending')
    expect(card('1000-55')).toBeTruthy()
    expect(card('1000-60')).toBeNull()
  })

  it('shows the Agreement & Pledging tab only once an application is in that stage, and keeps Apply beside the tabs', async () => {
    api.getMyLoanApplications.mockResolvedValue({ applications: [APP, APPROVED], lasUnavailable: false })
    await renderSection()
    expect(screen.queryByRole('tab', { name: /Agreement & Pledging/ })).toBeNull()
    expect(applyButton().disabled).toBe(false)
  })

  it('says so when a tab has no applications', async () => {
    api.getMyLoanApplications.mockResolvedValue({ applications: [APP], lasUnavailable: false })
    await renderSection()
    await choose('Rejected')
    expect(screen.getByText(/No Rejected Applications/)).toBeTruthy()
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


describe('Apply for a Loan and the Demat details LAS holds', () => {
  it('turns Apply off with the reason and a notice naming the missing fields while LAS lacks the Demat details', async () => {
    api.getReadiness.mockResolvedValue({ ...READY, demat: { ready: false, missing: DEMAT_MISSING, request: null } })
    await renderSection()
    expect(applyButton().disabled).toBe(true)
    expect(applyButton().getAttribute('aria-disabled')).toBe('true')
    expect(applyButton().getAttribute('title')).toBe('Add Your Demat Details to Apply for a Loan')
    const notice = screen.getByRole('region', { name: 'Add Your Demat Details to Apply for a Loan' })
    expect(applyButton().getAttribute('aria-describedby')).toBe(notice.id)
    expect(within(notice).getByText(/DP ID and BO ID/)).toBeTruthy()
    expect(within(notice).getByRole('button', { name: 'Update Your Demat Details' }).disabled).toBe(false)
    await act(async () => { fireEvent.click(applyButton()) })
    expect(screen.queryByRole('dialog')).toBeNull()
  })

  it('says Sent to LAS and keeps Apply off while the request is with LAS', async () => {
    api.getReadiness.mockResolvedValue({ ...READY, demat: { ready: false, missing: DEMAT_MISSING, request: { id: 'DU-1', status: 'Requested', requestedAt: '2026-11-21T10:00:00', remark: '' } } })
    await renderSection()
    expect(screen.getByText('Sent to LAS. Waiting for Your Details to Be Updated.')).toBeTruthy()
    expect(applyButton().disabled).toBe(true)
    expect(screen.getByRole('button', { name: 'Update Your Demat Details' }).disabled).toBe(true)
  })

  it('keeps Apply on when only the Bank details are missing', async () => {
    api.getReadiness.mockResolvedValue({ ...READY, bank: { ready: false, missing: [{ key: 'ifsc_code', label: 'IFSC' }], request: null } })
    await renderSection()
    expect(applyButton().disabled).toBe(false)
    expect(screen.queryByText('Add Your Demat Details to Apply for a Loan')).toBeNull()
    expect(screen.queryByText('Add Your Bank Details to Request a Drawdown')).toBeNull()
  })

  it('keeps Apply on, with no notice, when LAS holds the details or cannot say', async () => {
    await renderSection()
    expect(applyButton().disabled).toBe(false)
    expect(screen.queryByRole('region', { name: /Add Your Demat Details/ })).toBeNull()
    cleanup()
    api.getReadiness.mockResolvedValue({ ...READY, demat: { ready: false, missing: DEMAT_MISSING, request: null }, unavailable: true })
    await renderSection()
    expect(applyButton().disabled).toBe(false)
  })

  it('opens Apply once a refresh says LAS holds the details', async () => {
    api.getReadiness.mockResolvedValueOnce({ ...READY, demat: { ready: false, missing: DEMAT_MISSING, request: null } }).mockResolvedValue(READY)
    vi.useFakeTimers({ shouldAdvanceTime: true })
    try {
      await renderSection()
      expect(applyButton().disabled).toBe(true)
      await act(async () => { await vi.advanceTimersByTimeAsync(30500) })
      expect(applyButton().disabled).toBe(false)
      expect(screen.queryByRole('region', { name: /Add Your Demat Details/ })).toBeNull()
    } finally { vi.useRealTimers() }
  })
})
