// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { act, cleanup, fireEvent, render, screen, within } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import AppRoutes from '../routes/AppRoutes'
import * as api from '../api/vendorApi'
import { initialValues, optionsFor, parseAmount, validateDrawdown } from '../utils/drawdowns'

/*
 * Loans & Drawdown (/drawdowns) through the real routes, with vendorApi fully mocked (test/vendorApiMock.js). The data is
 * isolated test data in the shape of LAS's drawdown API (backend drawdowns.py), never live.
 */
vi.mock('../api/vendorApi', async (importOriginal) => (await import('../test/vendorApiMock')).mockVendorApi(await importOriginal(), {
  getDrawdownOptions: vi.fn(),
  getMyDrawdowns: vi.fn(),
  submitDrawdown: vi.fn(),
  resubmitDrawdown: vi.fn(),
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
  localStorage.setItem('vendor-onboarding-auth', JSON.stringify({ email: 'n@x.test', vendor_id: 84, token: 't' }))
  await act(async () => { render(<MemoryRouter initialEntries={['/drawdowns']}><AppRoutes /></MemoryRouter>) })
}
const click = async (el) => { await act(async () => { fireEvent.click(el) }) }
const type = async (labelText, value) => { await act(async () => { fireEvent.change(within(dialog()).getByLabelText(labelText), { target: { value } }) }) }
const dialog = () => screen.getByRole('dialog')
const row = (id) => screen.getByRole('heading', { name: new RegExp(`Request ${id}`) }).closest('li')
const fillNew = async () => {
  await type(/Product Type/, 'CREDIT_LINE_REGULAR')
  await type(/Drawdown end date/, '2027-03-31')
  await type(/Drawdown amount/, '25L')
  await type(/Interest rate/, '9.5')
  await type(/Principal repayment type/, '02')
}

beforeEach(() => {
  api.getDrawdownOptions.mockResolvedValue(OPTIONS)
  api.getMyDrawdowns.mockResolvedValue({ drawdowns: DRAWDOWNS, lasUnavailable: false })
})
afterEach(() => { cleanup(); localStorage.clear(); vi.clearAllMocks() })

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
    const card = screen.getByRole('heading', { name: 'Sanction 100411' }).closest('article')
    expect(within(card).getByText('₹50,00,000.00')).toBeTruthy()
    expect(within(card).getByText('₹10,00,000.00')).toBeTruthy()
    expect(within(card).getByText('₹40,00,000.00')).toBeTruthy()
    expect(within(card).getByRole('progressbar').getAttribute('aria-valuenow')).toBe('20')
    expect(within(card).getByRole('button', { name: /Request drawdown/ }).disabled).toBe(false)
    const blocked = screen.getByRole('heading', { name: 'Sanction 100422' }).closest('article')
    expect(within(blocked).getByRole('button', { name: /Request drawdown/ }).disabled).toBe(true)
    expect(within(blocked).getByText(/permits one drawdown/)).toBeTruthy()
  })

  it('lists drawdowns with status pills, stage hints, remarks and source tags', async () => {
    await renderPage()
    const pill = (id) => row(id).querySelector('[data-status]')
    expect([pill('REQ-7').textContent, pill('REQ-8').textContent, pill('REQ-5').textContent, pill('REQ-4').textContent])
      .toEqual(['Pending', 'Returned for Correction', 'Rejected', 'Approved'])
    expect(pill('REQ-7').className).toMatch(/amber/)
    expect(pill('REQ-8').className).toMatch(/orange/)
    expect(pill('REQ-5').className).toMatch(/red/)
    expect(pill('REQ-4').className).toMatch(/emerald/)
    expect(within(row('REQ-7')).getByText('With LAS maker')).toBeTruthy()
    expect(within(row('REQ-6')).getByText('With LAS checker')).toBeTruthy()
    expect(within(row('REQ-8')).getByText(/The rate must be 9.25%/)).toBeTruthy()
    expect(within(row('REQ-8')).getByRole('button', { name: /Correct & resubmit/ })).toBeTruthy()
    expect(within(row('REQ-7')).queryByRole('button', { name: /Correct & resubmit/ })).toBeNull()
    expect(within(row('REQ-5')).getByText(/Collateral short/)).toBeTruthy()
    expect(within(row('REQ-4')).getAllByText(/23000068/).length).toBeGreaterThan(0)
    expect(within(row('REQ-7')).getByText('Requested by you')).toBeTruthy()
    expect(within(row('REQ-4')).getByText('Raised by LAS')).toBeTruthy()
    await click(screen.getByRole('button', { name: /^Returned for Correction/ }))
    expect(within(screen.getByRole('list', { name: 'Drawdown requests' })).getAllByRole('listitem')).toHaveLength(1)
  })

  it('renders LAS’s fields with its choices and defaults, in LAS’s order', async () => {
    await renderPage()
    await click(within(screen.getByRole('heading', { name: 'Sanction 100411' }).closest('article')).getByRole('button', { name: /Request drawdown/ }))
    const form = dialog()
    expect(within(form).getByRole('heading', { name: 'Request a drawdown' })).toBeTruthy()
    const labels = [...form.querySelectorAll('label')].map((l) => l.textContent.replace('*', ''))
    expect(labels).toEqual(FIELDS.map((f) => f.label))
    expect(within(form).getByLabelText(/Interest category/).value).toBe('1')
    expect(within(form).getByLabelText(/Drawdown start date/).value).toBe('2026-10-01') // the sanction's start
    expect(within(form).getByLabelText(/Drawdown end date/).value).toBe('2027-09-30')
    const repay = [...within(form).getByLabelText(/Principal repayment type/).options].map((o) => o.textContent)
    expect(repay).toEqual(['Select Principal repayment type', 'Bullet', 'EMI', 'Repayment']) // Maturity is not offered
    expect(within(form).getByLabelText(/Principal repayment frequency/).disabled).toBe(true)
  })

  it('blocks an amount over what the sanction may still draw, and dates outside the sanction', async () => {
    await renderPage()
    await click(screen.getAllByRole('button', { name: /Request drawdown on sanction 100411/ })[0])
    await fillNew()
    await type(/Drawdown amount/, '45,00,000')
    await type(/Drawdown end date/, '2027-12-31')
    await click(within(dialog()).getByRole('button', { name: /Submit request/ }))
    expect(dialog().querySelector('#dd-amount-error').textContent).toBe('Cannot exceed the ₹40,00,000.00 this sanction may still draw.')
    expect(within(dialog()).getByRole('alert').textContent).toMatch(/Cannot exceed/) // the first problem, in the footer too
    expect(within(dialog()).getByText(/Cannot be after the sanction ends \(30-09-2027\)/)).toBeTruthy()
    expect(api.submitDrawdown).not.toHaveBeenCalled()
  })

  it('submits a valid request to LAS and says it is with the LAS maker', async () => {
    api.submitDrawdown.mockResolvedValue({ drawdown: { ...DD, id: 'REQ-9' } })
    await renderPage()
    await click(screen.getByRole('button', { name: /Request drawdown on sanction 100411/ }))
    await fillNew()
    await click(within(dialog()).getByRole('button', { name: /Submit request/ }))
    expect(api.submitDrawdown).toHaveBeenCalledWith({
      sanctionId: 'PRP-1', drawdownProduct: 'CREDIT_LINE_REGULAR', startDate: '2026-10-01', endDate: '2027-03-31', amount: 2500000,
      interestCategory: '1', rate: 9.5, frequency: '01', repaymentType: '02',
    })
    expect(screen.queryByRole('dialog')).toBeNull()
    expect(screen.getByText(/Drawdown request REQ-9 is Pending with the LAS maker/)).toBeTruthy()
    expect(api.getMyDrawdowns).toHaveBeenCalledTimes(2)
  })

  it('shows LAS’s own refusal as it is', async () => {
    api.submitDrawdown.mockRejectedValue(Object.assign(new Error('Amount exceeds available drawing power, including pending requests.'), { status: 400 }))
    await renderPage()
    await click(screen.getByRole('button', { name: /Request drawdown on sanction 100411/ }))
    await fillNew()
    await click(within(dialog()).getByRole('button', { name: /Submit request/ }))
    expect(within(dialog()).getByRole('alert').textContent).toMatch(/Amount exceeds available drawing power, including pending requests\./)
  })

  it('corrects a returned request and resubmits the same one (PUT), pre-filled from its terms', async () => {
    api.resubmitDrawdown.mockResolvedValue({ drawdown: { ...RETURNED, status: '01', round: 2 } })
    await renderPage()
    await click(within(row('REQ-8')).getByRole('button', { name: /Correct & resubmit/ }))
    const form = dialog()
    expect(within(form).getByRole('heading', { name: 'Correct & resubmit drawdown REQ-8' })).toBeTruthy()
    expect(within(form).getByText(/The rate must be 9.25%/)).toBeTruthy()
    expect(within(form).getByLabelText(/Drawdown amount/).value).toBe('250000')
    expect(within(form).getByLabelText(/Interest category/).value).toBe('1') // stored as "Fixed"
    expect(within(form).getByLabelText(/Frequency/).value).toBe('01') // stored as "Monthly"
    expect(within(form).getByLabelText(/Interest rate/).value).toBe('9.5')
    await type(/Interest rate/, '9.25')
    await click(within(form).getByRole('button', { name: /Resubmit request/ }))
    expect(api.submitDrawdown).not.toHaveBeenCalled()
    expect(api.resubmitDrawdown).toHaveBeenCalledWith('REQ-8', {
      drawdownProduct: 'CREDIT_LINE_REGULAR', startDate: '2026-11-20', endDate: '2027-05-20', amount: 250000, interestCategory: '1',
      rate: 9.25, frequency: '01', repaymentType: '02',
    })
    expect(screen.getByText(/REQ-8 is back with the LAS maker/)).toBeTruthy()
  })

  it('shows the amber note when LAS can’t be reached', async () => {
    api.getDrawdownOptions.mockResolvedValue({ sanctions: [], choices: {}, defaults: {}, fields: [], lasUnavailable: true })
    api.getMyDrawdowns.mockResolvedValue({ drawdowns: [], lasUnavailable: true })
    await renderPage()
    expect(screen.getByText(/LAS can’t be reached right now/)).toBeTruthy()
    expect(screen.queryByText(/No drawdown requests yet/)).toBeNull()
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
    expect(errors.repaymentFreq).toBe('Select one.')
    expect(errors.rate).toBe('Cannot be more than 50%.')
    expect(validateDrawdown({ ...base, rate: '9', repaymentFreq: '01' }, { options: OPTIONS, sanction: S1 }).payload).toBeTruthy()
  })
})
