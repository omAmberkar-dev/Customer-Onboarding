// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { act, cleanup, fireEvent, render, screen, within } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import AppRoutes from '../routes/AppRoutes'
import * as api from '../api/vendorApi'
import { initialValues, optionsFor, parseAmount, validateDrawdown } from '../utils/drawdowns'

/*
 * Loans & Drawdown (/drawdowns) through the real routes, with vendorApi fully mocked (test/vendorApiMock.js). The data is
 * isolated test data in the shape of LAS's drawdown API (backend drawdowns.py), never live. A drawdown is requested through
 * LAS's own "Request a drawdown" form (src/las/LasForms.jsx), which is fed by LAS's drawdown context (getLasDrawdownContext).
 */
vi.mock('../api/vendorApi', async (importOriginal) => (await import('../test/vendorApiMock')).mockVendorApi(await importOriginal(), {
  getDrawdownOptions: vi.fn(),
  getMyDrawdowns: vi.fn(),
  getLasDrawdownContext: vi.fn(),
  submitDrawdown: vi.fn(),
  resubmitDrawdown: vi.fn(),
}))

// LAS's collateral master (its own API client, used by the form's collateral lines): none in this test's data.
vi.mock('../las/src/api/endpoints.js', async (importOriginal) => ({
  ...(await importOriginal()),
  getCollateralMaster: vi.fn(async () => ({ records: [] })),
}))

const FIELDS = [
  { key: 'drawdownProduct', label: 'Product Type', type: 'select', required: true },
  { key: 'startDate', label: 'Drawdown start date', type: 'date', required: true },
  { key: 'endDate', label: 'Drawdown end date', type: 'date', required: true },
  { key: 'amount', label: 'Drawdown amount (₹)', type: 'amount', required: true },
  { key: 'interestCategory', label: 'Interest category', type: 'select', required: true },
  { key: 'rate', label: 'Interest rate (%)', type: 'percent', required: true },
  { key: 'frequency', label: 'Frequency', type: 'select', required: true },
  { key: 'repaymentType', label: 'Principal repayment type', type: 'select', required: true },
  { key: 'repaymentFreq', label: 'Principal repayment frequency', type: 'select', required: false },
]
const CHOICES = {
  products: [{ key: 'TERM_LOAN', label: 'Term Loan' }, { key: 'CREDIT_LINE_REGULAR', label: 'Credit Line – Regular' }],
  interestCategories: [{ key: '1', label: 'Fixed' }, { key: '2', label: 'Variable' }],
  frequencies: [{ key: '01', label: 'Monthly' }],
  repaymentTypes: [{ key: '02', label: 'Bullet' }, { key: '03', label: 'EMI' }, { key: '01', label: 'Repayment' }, { key: '04', label: 'Maturity' }],
  repaymentFrequencies: [{ key: '01', label: 'Monthly' }, { key: '02', label: 'Quarterly' }],
}
const S1 = { id: 'PRP-1', sanctionNo: '100411', productType: null, currency: 'INR', sanctionedAmount: 5000000, drawnAmount: 1000000,
  availableAmount: 4000000, startDate: '2026-10-01', endDate: '2027-09-30', drawable: true, blockReason: '' }
const S2 = { id: 'PRP-2', sanctionNo: '100422', productType: { key: 'TERM_LOAN', label: 'Term Loan' }, currency: 'INR', sanctionedAmount: 2000000,
  drawnAmount: 2000000, availableAmount: 0, startDate: '2026-09-01', endDate: '2027-08-31', drawable: false,
  blockReason: 'A Term Loan permits one drawdown, and this sanction already has one.' }
const OPTIONS = { sanctions: [S1, S2], choices: CHOICES, defaults: { interestCategory: '1', frequency: '01' }, fields: FIELDS, lasUnavailable: false }
// LAS's drawdown context for this customer (the shape LAS's own form reads): the drawable sanction PRP-1 only.
const LAS_CONTEXT = {
  proposals: [{ id: 'PRP-1', companyCode: '9990', productId: 'LAS03', customerId: 'CUST-84', partner: '0000700000693', partnerDesc: 'SilverOak Engineering Works',
    sanctionNo: '100411', sanctionName: 'Credit line', stage: 60, returned: false, startDate: '2026-10-01', endDate: '2027-09-30', rate: 9.5,
    frequency: 'Monthly', interestCalc: '3', collateralLines: [] }],
  requests: [],
  drawingPower: { 'PRP-1': 4000000 },
  products: [{ id: 'LAS03', name: 'Term Loan' }, { id: 'LAS01', name: 'Credit Line – Regular' }],
  customers: [{ id: 'CUST-84', name: 'SilverOak Engineering Works', customerCode: '700000693' }],
}
const DD = { id: 'REQ-7', sanctionId: 'PRP-1', sanctionNo: '100411', amount: 250000, currency: 'INR', startDate: '2026-11-20', endDate: '2027-05-20',
  terms: {}, status: '01', statusText: 'Pending', stage: 'maker', returnRemark: '', decisionRemark: '', transactionNo: '',
  submittedAt: '2026-11-16T05:00:00Z', round: 1, source: 'portal' }
const RETURNED = { ...DD, id: 'REQ-8', status: '04', statusText: 'Returned for Correction', stage: 'returned', returnRemark: 'The rate must be 9.25%.',
  submittedAt: '2026-11-15T05:00:00Z', terms: { drawdownProduct: 'CREDIT_LINE_REGULAR', interestCategory: 'Fixed', rate: 9.5, frequency: 'Monthly', repaymentType: '02' } }
const DRAWDOWNS = [
  DD,
  { ...DD, id: 'REQ-6', stage: 'checker', submittedAt: '2026-11-14T05:00:00Z' },
  RETURNED,
  { ...DD, id: 'REQ-5', status: '03', statusText: 'Rejected', stage: 'rejected', decisionRemark: 'Collateral short.', submittedAt: '2026-11-10T05:00:00Z' },
  { ...DD, id: 'REQ-4', status: '02', statusText: 'Approved', stage: 'approved', transactionNo: '23000068', source: 'las', submittedAt: '2026-11-01T05:00:00Z' },
]

async function renderPage() {
  sessionStorage.setItem('vendor-onboarding-auth', JSON.stringify({ email: 'n@x.test', vendor_id: 84, token: 't' }))
  await act(async () => { render(<MemoryRouter initialEntries={['/drawdowns']}><AppRoutes /></MemoryRouter>) })
}
const click = async (el) => { await act(async () => { fireEvent.click(el) }) }
const type = async (labelText, value) => { await act(async () => { fireEvent.change(within(dialog()).getByLabelText(labelText), { target: { value } }) }) }
const pick = async (labelText, option) => {
  await click(within(dialog()).getByRole('combobox', { name: labelText }))
  await click(screen.getByRole('option', { name: option }))
}
const dialog = () => screen.getByRole('dialog')
const sanctionTable = () => screen.getByRole('table', { name: 'Your Sanctions' })
const sanctionRow = (no) => within(sanctionTable()).getByText(no, { selector: 'td button' }).closest('tr')
const openList = () => click(screen.getByRole('tab', { name: 'List Of Drawdowns' }))
const ddTable = () => screen.getByRole('table', { name: 'Drawdown Requests' })
const ddRow = (id) => within(ddTable()).getByText(id, { selector: 'td button' }).closest('tr')
// LAS's form, with its fields filled as a customer asks for a Credit Line – Regular drawdown of 25 lakh.
const fillNew = async () => {
  await pick('Product Type', 'Credit Line – Regular')
  await type(/Drawdown amount/, '25L')
}
const openRequestFor = async (no) => click(within(sanctionRow(no)).getByRole('button', { name: /Request drawdown/ }))

const READY = { demat: { ready: true, missing: [], request: null }, bank: { ready: true, missing: [], request: null }, unavailable: false }
const BANK_MISSING = [{ key: 'bank_account_no', label: 'Account No' }, { key: 'ifsc_code', label: 'IFSC' }]
beforeEach(() => {
  api.getReadiness.mockResolvedValue(READY)
  api.getDrawdownOptions.mockResolvedValue(OPTIONS)
  api.getMyDrawdowns.mockResolvedValue({ drawdowns: DRAWDOWNS, lasUnavailable: false })
  api.getLasDrawdownContext.mockResolvedValue(LAS_CONTEXT)
})
afterEach(() => { cleanup(); localStorage.clear(); sessionStorage.clear(); vi.clearAllMocks() })

describe('Loans & Drawdown (/drawdowns)', () => {
  it('is titled Loans & Drawdown in the page, breadcrumb and sidebar', async () => {
    await renderPage()
    expect(screen.getByRole('heading', { level: 1, name: 'Loans & Drawdown' })).toBeTruthy()
    const sidebar = screen.getByRole('complementary', { name: 'Sections' })
    expect(within(sidebar).getByRole('link', { name: 'Loans & Drawdown' }).getAttribute('aria-current')).toBe('page')
    expect(screen.queryByText('Drawdown History')).toBeNull()
  })

  it('shows each sanction with sanctioned, drawn and available, and blocks one that cannot be drawn with LAS’s reason', async () => {
    await renderPage()
    const row = sanctionRow('100411')
    expect(within(row).getByText('₹50,00,000.00')).toBeTruthy()
    expect(within(row).getByText('₹10,00,000.00')).toBeTruthy()
    expect(within(row).getByText('₹40,00,000.00')).toBeTruthy()
    expect(within(row).getByRole('progressbar').getAttribute('aria-valuenow')).toBe('20')
    expect(within(row).getByRole('button', { name: /Request drawdown on sanction 100411/ }).disabled).toBe(false)
    // A sanction LAS will not draw on has no Request drawdown: LAS's reason is shown in its place.
    const blocked = sanctionRow('100422')
    expect(within(blocked).queryByRole('button', { name: /Request drawdown/ })).toBeNull()
    expect(screen.getByText(/permits one drawdown/)).toBeTruthy()
  })

  it('lists drawdowns with status pills, stage hints, remarks and source tags', async () => {
    await renderPage()
    await openList()
    const pill = (id) => ddRow(id).querySelector('[data-status]')
    expect([pill('REQ-7').textContent, pill('REQ-8').textContent, pill('REQ-5').textContent, pill('REQ-4').textContent])
      .toEqual(['Pending', 'Returned for Correction', 'Rejected', 'Approved'])
    expect(pill('REQ-7').className).toMatch(/amber/)
    expect(pill('REQ-8').className).toMatch(/orange/)
    expect(pill('REQ-5').className).toMatch(/red/)
    expect(pill('REQ-4').className).toMatch(/emerald/)
    expect(within(ddRow('REQ-7')).getByText('With LAS maker')).toBeTruthy()
    expect(within(ddRow('REQ-6')).getByText('With LAS checker')).toBeTruthy()
    // A remark from LAS sits on the line under its request.
    expect(ddRow('REQ-8').nextElementSibling.textContent).toMatch(/The rate must be 9.25%/)
    expect(within(ddRow('REQ-8')).getByRole('button', { name: /Correct and resubmit drawdown request REQ-8/ })).toBeTruthy()
    expect(within(ddRow('REQ-7')).queryByRole('button', { name: /Correct and resubmit/ })).toBeNull()
    expect(ddRow('REQ-5').nextElementSibling.textContent).toMatch(/Collateral short/)
    expect(within(ddRow('REQ-4')).getByText('23000068')).toBeTruthy()
    expect(within(ddRow('REQ-7')).getByText('Requested by you')).toBeTruthy()
    expect(within(ddRow('REQ-4')).getByText('Raised by LAS')).toBeTruthy()
    await click(screen.getByRole('button', { name: /^Returned for Correction/ }))
    expect(within(ddTable()).getAllByRole('cell', { name: /^REQ-/ })).toHaveLength(1)
  })

  it('renders LAS’s fields with its choices and defaults, in LAS’s order', async () => {
    await renderPage()
    await openRequestFor('100411')
    const form = dialog()
    expect(within(form).getByRole('heading', { name: 'Request a drawdown' })).toBeTruthy()
    // The captions of LAS's fields in the order LAS shows them: the sanction is fixed (shown, not picked); the Product category, the
    // company code and the customer are left out of the portal's form (still sent).
    const captions = [...form.querySelectorAll('label.field > span:first-child')].map((s) => s.textContent.replace('*', '').trim())
    expect(captions).toEqual([
      'Sanction details',
      'Product Type', 'Drawdown start date', 'Drawdown end date', 'Drawdown amount (₹)', 'Interest category', 'Interest rate (%)',
      'Interest Frequency', 'Interest calc. method', 'Month end', 'Principal repayment type',
      'Total collateral value (₹)', 'Max eligible loan amount (₹)', 'Available to draw (₹)',
    ])
    expect(within(form).getByRole('combobox', { name: 'Product Type' }).textContent).toBe('Term Loan') // the default
    expect(within(form).getByRole('combobox', { name: 'Interest category' }).textContent).toBe('Fixed')
    expect(within(form).getByRole('combobox', { name: 'Month end' }).textContent).toBe('Yes')
    expect(within(form).getByLabelText(/Drawdown start date/).value).toBe('2026-10-01') // the sanction's start
    // the sanction's end: 36 months is past it; shown as plain text, not an input
    const endDate = within(form).getByText(/Drawdown end date/).closest('label')
    expect(endDate.querySelector('data').textContent).toBe('30-09-2027')
    expect(endDate.querySelector('input')).toBeNull()
    await click(within(form).getByRole('combobox', { name: 'Principal repayment type' }))
    expect(screen.getAllByRole('option').map((o) => o.textContent)).toEqual(['Bullet', 'EMI']) // Term Loan allows these; Maturity is not offered
    await click(within(form).getByRole('combobox', { name: 'Principal repayment type' }))
    // Bullet takes no repayment frequency, so the field is not shown at all.
    expect(within(form).queryByLabelText(/Principal repayment frequency/)).toBeNull()
  })

  it('moves the drawdown end date 36 months on whenever the start date changes, capped at the sanction end', async () => {
    // A sanction that runs well past 36 months, so the cap at its end does not hide the change.
    const LONG = '2029-11-30'
    api.getDrawdownOptions.mockResolvedValue({ ...OPTIONS, sanctions: [{ ...S1, endDate: LONG }, S2] })
    api.getLasDrawdownContext.mockResolvedValue({ ...LAS_CONTEXT, proposals: [{ ...LAS_CONTEXT.proposals[0], endDate: LONG }] })
    await renderPage()
    await openRequestFor('100411')
    const endText = () => within(dialog()).getByText(/Drawdown end date/).closest('label').querySelector('data').textContent
    expect(endText()).toBe('01-10-2029') // the sanction's own start (2026-10-01) + 36 months
    await type(/Drawdown start date/, '2026-11-15')
    expect(endText()).toBe('15-11-2029')
    await type(/Drawdown start date/, '2027-02-10')
    expect(endText()).toBe('30-11-2029') // 2030-02-10 is past the sanction end, so it is capped there
    await type(/Drawdown start date/, '2027-03-05')
    expect(endText()).toBe('30-11-2029') // still capped
    await type(/Drawdown start date/, '2026-10-20')
    expect(endText()).toBe('20-10-2029') // back under the cap: 36 months on again
  })

  it('a drawdown started 5 months after the sanction start ends 36 months after its own start date', async () => {
    api.getDrawdownOptions.mockResolvedValue({ ...OPTIONS, sanctions: [{ ...S1, endDate: '2031-12-31' }, S2] })
    api.getLasDrawdownContext.mockResolvedValue({ ...LAS_CONTEXT, proposals: [{ ...LAS_CONTEXT.proposals[0], endDate: '2031-12-31' }] })
    await renderPage()
    await openRequestFor('100411')
    const endText = () => within(dialog()).getByText(/Drawdown end date/).closest('label').querySelector('data').textContent
    expect(within(dialog()).getByLabelText(/Drawdown start date/).value).toBe('2026-10-01') // the sanction's start, by default
    await type(/Drawdown start date/, '2027-03-01') // 5 months after the sanction start
    expect(endText()).toBe('01-03-2030') // 2027-03-01 + 36 months, not the sanction start + 36
  })

  it('blocks an amount over what the sanction may still draw, and dates outside the sanction', async () => {
    await renderPage()
    await openRequestFor('100411')
    await fillNew()
    await type(/Drawdown amount/, '45,00,000')
    await type(/Drawdown start date/, '2026-09-01')
    await click(within(dialog()).getByRole('button', { name: /Submit drawdown request/ }))
    const amountField = within(dialog()).getByLabelText(/Drawdown amount/).closest('label')
    expect(within(amountField).getByRole('alert').textContent).toBe('Cannot exceed the 40,00,000 this sanction may still draw.')
    const startField = within(dialog()).getByLabelText(/Drawdown start date/).closest('label')
    expect(within(startField).getByRole('alert').textContent).toBe('Cannot be before the sanction starts (01-10-2026).')
    // The first problem, in the footer too.
    expect(within(dialog()).getAllByRole('alert').find((a) => a.className === 'error').textContent)
      .toBe('Drawdown start date: Cannot be before the sanction starts (01-10-2026).')
    expect(api.submitDrawdown).not.toHaveBeenCalled()
  })

  it('submits a valid request to LAS and says it is with the LAS maker', async () => {
    api.submitDrawdown.mockResolvedValue({ drawdown: { ...DD, id: 'REQ-9' } })
    await renderPage()
    await openRequestFor('100411')
    await fillNew()
    await click(within(dialog()).getByRole('button', { name: /Submit drawdown request/ }))
    expect(api.submitDrawdown).toHaveBeenCalledTimes(1)
    const body = api.submitDrawdown.mock.calls[0][0]
    expect(body).toEqual(expect.objectContaining({
      sanctionId: 'PRP-1', drawdownProduct: 'CREDIT_LINE_REGULAR', startDate: '2026-10-01', endDate: '2027-09-30', amount: 2500000,
      interestCategory: '1', frequency: '01', repaymentType: '02',
    }))
    expect(body).not.toHaveProperty('rate') // the interest rate is set by the LAS maker, never sent from here
    expect(screen.queryByRole('dialog')).toBeNull()
    expect(screen.getByText(/Drawdown request REQ-9 is Pending with the LAS maker/)).toBeTruthy()
    expect(api.getMyDrawdowns).toHaveBeenCalledTimes(3) // the page's two loads, and the form's own read of the customer's drawdowns (Product Type lock)
  })

  it('shows LAS’s own refusal as it is', async () => {
    api.submitDrawdown.mockRejectedValue(Object.assign(new Error('Amount exceeds available drawing power, including pending requests.'), { status: 400 }))
    await renderPage()
    await openRequestFor('100411')
    await fillNew()
    await click(within(dialog()).getByRole('button', { name: /Submit drawdown request/ }))
    expect(within(dialog()).getAllByRole('alert').find((a) => a.className === 'error').textContent)
      .toMatch(/Amount exceeds available drawing power, including pending requests\./)
  })

  it('corrects a returned request and resubmits the same one (PUT), pre-filled from its terms', async () => {
    api.resubmitDrawdown.mockResolvedValue({ drawdown: { ...RETURNED, status: '01', round: 2 } })
    await renderPage()
    await openList()
    await click(within(ddRow('REQ-8')).getByRole('button', { name: /Correct and resubmit drawdown request REQ-8/ }))
    const form = dialog()
    expect(within(form).getByRole('heading', { name: 'Correct & resubmit drawdown' })).toBeTruthy()
    // Opens with what the returned request carries: its Product Type, and its interest category as stored ("Fixed").
    expect(within(form).getByRole('combobox', { name: 'Product Type' }).textContent).toBe('Credit Line – Regular')
    expect(within(form).getByRole('combobox', { name: 'Interest category' }).textContent).toBe('Fixed')
    await type(/Drawdown amount/, '3L')
    await click(within(form).getByRole('button', { name: /Resubmit drawdown request/ }))
    expect(api.submitDrawdown).not.toHaveBeenCalled()
    expect(api.resubmitDrawdown).toHaveBeenCalledWith('REQ-8', expect.objectContaining({
      sanctionId: 'PRP-1', drawdownProduct: 'CREDIT_LINE_REGULAR', amount: 300000, interestCategory: '1', frequency: '01', repaymentType: '02',
    }))
    expect(screen.getByText(/REQ-8 is back with the LAS maker/)).toBeTruthy()
  })

  it('shows the amber note when LAS can’t be reached', async () => {
    api.getDrawdownOptions.mockResolvedValue({ sanctions: [], choices: {}, defaults: {}, fields: [], lasUnavailable: true })
    api.getMyDrawdowns.mockResolvedValue({ drawdowns: [], lasUnavailable: true })
    await renderPage()
    expect(screen.getByText(/LAS can’t be reached right now/)).toBeTruthy()
    expect(screen.queryByText(/No drawdown requests yet/)).toBeNull()
  })

  it('opens a drawdown’s Details, and its History tab, from its row', async () => {
    await renderPage()
    await openList()
    await click(within(ddRow('REQ-7')).getByRole('button', { name: 'Open details of drawdown request REQ-7' }))
    expect(dialog().getAttribute('aria-label')).toBe('Drawdown request REQ-7')
    expect(within(dialog()).getByText('Request No.')).toBeTruthy()
    await click(within(dialog()).getByRole('tab', { name: 'History' }))
    expect(within(dialog()).getByText('No changes recorded yet.')).toBeTruthy()
    await click(within(dialog()).getByRole('button', { name: 'Close dialog' }))
    expect(screen.queryByRole('dialog')).toBeNull()
  })
})

describe('Drawdown Workbench and List Of Drawdowns tabs', () => {
  it('opens on the Drawdown Workbench with LAS’s four totals, and switches to the List Of Drawdowns', async () => {
    await renderPage()
    expect(screen.getByRole('tab', { name: 'Drawdown Workbench' }).getAttribute('aria-selected')).toBe('true')
    expect(screen.getByText('Total Facilities').nextElementSibling.textContent).toBe('2')
    expect(screen.getByText('Total Limit (INR)').nextElementSibling.textContent).toBe('70,00,000')
    expect(screen.getByText('Utilised (INR)').nextElementSibling.textContent).toBe('30,00,000')
    expect(screen.getByText('Available (INR)').nextElementSibling.textContent).toBe('40,00,000')
    expect(screen.queryByRole('table', { name: 'Drawdown Requests' })).toBeNull()
    await openList()
    expect(screen.getByRole('tab', { name: 'List Of Drawdowns' }).getAttribute('aria-selected')).toBe('true')
    expect(screen.queryByRole('table', { name: 'Your Sanctions' })).toBeNull()
    expect(ddTable()).toBeTruthy()
  })

  it('filters the facility records by search, counts them, and resets', async () => {
    await renderPage()
    expect(screen.getByText('2 Records')).toBeTruthy()
    await act(async () => { fireEvent.change(screen.getByPlaceholderText('Facility No'), { target: { value: '100422' } }) })
    expect(screen.getByText('1 Record')).toBeTruthy()
    expect(within(sanctionTable()).queryByText('100411', { selector: 'td button' })).toBeNull()
    await click(screen.getByRole('button', { name: 'Reset' }))
    expect(screen.getByText('2 Records')).toBeTruthy()
    await act(async () => { fireEvent.change(screen.getByPlaceholderText('Facility No'), { target: { value: '100411' } }) })
    expect(screen.getByText('1 Record')).toBeTruthy()
  })

  it('shows LAS’s summary line under the grid for the rows on screen, and the cards with zeros when there is nothing', async () => {
    await renderPage()
    expect(screen.getByText(/Available total \(INR\):/).textContent).toBe('Available total (INR): 40,00,000 | Utilisation (INR): 43%')
    await act(async () => { fireEvent.change(screen.getByPlaceholderText('Facility No'), { target: { value: '100411' } }) })
    expect(screen.getByText(/Available total \(INR\):/).textContent).toBe('Available total (INR): 40,00,000 | Utilisation (INR): 20%')
    cleanup()
    api.getDrawdownOptions.mockResolvedValue({ sanctions: [], choices: {}, defaults: {}, fields: [], lasUnavailable: true })
    api.getMyDrawdowns.mockResolvedValue({ drawdowns: [], lasUnavailable: true })
    await renderPage()
    expect(screen.getByText('Total Facilities').nextElementSibling.textContent).toBe('0')
    expect(screen.getByText('Available (INR)').nextElementSibling.textContent).toBe('0')
    expect(screen.getByText(/can’t be shown right now/)).toBeTruthy()
  })

  it('opens the List Of Drawdowns for a notification’s drawdown (?request=)', async () => {
    sessionStorage.setItem('vendor-onboarding-auth', JSON.stringify({ email: 'n@x.test', vendor_id: 84, token: 't' }))
    await act(async () => { render(<MemoryRouter initialEntries={['/drawdowns?request=REQ-7']}><AppRoutes /></MemoryRouter>) })
    expect(screen.getByRole('tab', { name: 'List Of Drawdowns' }).getAttribute('aria-selected')).toBe('true')
    expect(ddRow('REQ-7')).toBeTruthy()
  })
})

describe('drawdown rules (utils/drawdowns)', () => {
  it('reads amounts as LAS’s form does', () => {
    expect([parseAmount('2,50,000'), parseAmount('25L'), parseAmount('5Cr'), parseAmount('10k'), parseAmount('1.5L')]).toEqual([250000, 2500000, 50000000, 10000, 150000])
    expect(parseAmount('abc')).toBeNaN()
  })

  it('takes the sanction’s Product Type and only the repayment types it allows', () => {
    const values = initialValues(OPTIONS, S2)
    expect(values.drawdownProduct).toBe('TERM_LOAN')
    expect(optionsFor(FIELDS[0], { choices: CHOICES, sanction: S2, values }).map((o) => o.key)).toEqual(['TERM_LOAN'])
    const credit = { ...values, drawdownProduct: 'CREDIT_LINE_REGULAR' }
    expect(optionsFor(FIELDS[7], { choices: CHOICES, sanction: S1, values: credit }).map((o) => o.key)).toEqual(['02'])
    const { errors } = validateDrawdown({ ...values, drawdownProduct: 'CREDIT_LINE_REGULAR', amount: '1', rate: '9', repaymentType: '02', endDate: '2027-01-01' },
      { options: OPTIONS, sanction: { ...S2, drawable: true, availableAmount: 10 }, resubmit: false })
    expect(errors.drawdownProduct).toMatch(/must be Term Loan too/)
  })

  it('needs a repayment frequency for Repayment and EMI, and a rate above 0% and at most 50%', () => {
    const base = { ...initialValues(OPTIONS, S1), drawdownProduct: 'TERM_LOAN', amount: '100', endDate: '2027-01-01', repaymentType: '03' }
    const { errors } = validateDrawdown({ ...base, rate: '51' }, { options: OPTIONS, sanction: S1 })
    expect(errors.repaymentFreq).toBe('Select One.')
    expect(errors.rate).toBe('Cannot Be More Than 50%.')
    expect(validateDrawdown({ ...base, rate: '9', repaymentFreq: '01' }, { options: OPTIONS, sanction: S1 }).payload).toBeTruthy()
  })
})

describe('Request a drawdown and the Bank details LAS holds', () => {
  const requestButton = () => within(sanctionRow('100411')).getByRole('button', { name: /Request drawdown on sanction 100411/ })

  it('turns Request drawdown (and Correct and resubmit) off with the reason and a notice while LAS lacks the Bank details', async () => {
    api.getReadiness.mockResolvedValue({ ...READY, bank: { ready: false, missing: BANK_MISSING, request: null } })
    await renderPage()
    expect(requestButton().disabled).toBe(true)
    expect(requestButton().getAttribute('aria-disabled')).toBe('true')
    expect(requestButton().getAttribute('title')).toBe('Add Your Bank Details to Request a Drawdown')
    const notice = screen.getByRole('region', { name: 'Add Your Bank Details to Request a Drawdown' })
    expect(requestButton().getAttribute('aria-describedby')).toBe(notice.id)
    expect(within(notice).getByText(/Account No and IFSC/)).toBeTruthy()
    expect(within(notice).getByRole('button', { name: 'Update Your Bank Details' }).disabled).toBe(false)
    await click(requestButton())
    expect(screen.queryByRole('dialog')).toBeNull()
    await openList()
    expect(within(ddRow('REQ-8')).getByRole('button', { name: /Correct and resubmit drawdown request REQ-8/ }).disabled).toBe(true)
  })

  it('says Sent to LAS and keeps the buttons off while the request is with LAS', async () => {
    api.getReadiness.mockResolvedValue({ ...READY, bank: { ready: false, missing: BANK_MISSING, request: { id: 'DU-2', status: 'Requested', requestedAt: '2026-11-21T10:00:00', remark: '' } } })
    await renderPage()
    expect(screen.getByText('Sent to LAS. Waiting for Your Details to Be Updated.')).toBeTruthy()
    expect(requestButton().disabled).toBe(true)
    expect(screen.getByRole('button', { name: 'Update Your Bank Details' }).disabled).toBe(true)
  })

  it('keeps Request drawdown on when only the Demat details are missing', async () => {
    api.getReadiness.mockResolvedValue({ ...READY, demat: { ready: false, missing: [{ key: 'dp_id', label: 'DP ID' }], request: null } })
    await renderPage()
    expect(requestButton().disabled).toBe(false)
    expect(screen.queryByText('Add Your Bank Details to Request a Drawdown')).toBeNull()
    expect(screen.queryByText('Add Your Demat Details to Apply for a Loan')).toBeNull()
  })

  it('keeps Request drawdown on when LAS holds the details or cannot say', async () => {
    await renderPage()
    expect(requestButton().disabled).toBe(false)
    expect(screen.queryByRole('region', { name: /Add Your Bank Details/ })).toBeNull()
    cleanup()
    api.getReadiness.mockResolvedValue({ ...READY, bank: { ready: false, missing: BANK_MISSING, request: null }, unavailable: true })
    await renderPage()
    expect(requestButton().disabled).toBe(false)
  })
})
