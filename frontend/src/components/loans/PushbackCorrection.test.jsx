// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest'
import { act, cleanup, fireEvent, render, screen } from '@testing-library/react'
import * as api from '../../api/vendorApi'
import PushbackCorrection, { PushbackNotice } from './PushbackCorrection'

vi.mock('../../api/vendorApi', async (importOriginal) => (await import('../../test/vendorApiMock')).mockVendorApi(await importOriginal(), {
  resubmitLoanApplication: vi.fn(),
}))

const PUSHBACK = {
  status: 'Returned to Customer', round: 2, returnedAt: '2026-11-25T05:00:00Z', remarks: 'Please correct the amount.',
  items: [{ field_key: 'requestedAmount', label: 'Loan amount', remark: 'Does not match the securities' }],
}
const APP = { id: '9990-10000278', status: '01', currency: 'INR', requestedAmount: 500000, tenureMonths: 12, startDate: '2027-01-10',
  purpose: 'Working capital', remarks: 'Original remark', collateral: [{ security_name: 'ABC Ltd', isin: 'INE002A01018', quantity: '10' }], pushback: PUSHBACK }

afterEach(() => { cleanup(); vi.clearAllMocks() })

describe('Pushback to Customer', () => {
  it('shows LAS’s remarks and each requested change, and says what to do', () => {
    render(<PushbackNotice app={APP} onCorrect={() => {}} />)
    expect(screen.getByText(/Action Required: Your LAS application has been returned for corrections/)).toBeTruthy()
    expect(screen.getByText(/Please correct the amount\./)).toBeTruthy()
    expect(screen.getByText('Loan amount').closest('li').textContent).toContain('Does not match the securities')
    expect(screen.getByRole('button', { name: 'Correct and Resubmit' })).toBeTruthy()
  })

  it('lets only the asked field be edited, and sends only that correction once it is changed', async () => {
    const onResubmitted = vi.fn()
    api.resubmitLoanApplication.mockResolvedValue({ application: {} })
    render(<PushbackCorrection app={APP} onClose={() => {}} onResubmitted={onResubmitted} />)
    const amount = screen.getByLabelText(/^Loan amount/)
    expect(amount.readOnly).toBe(false)
    expect(amount.className).toContain('app-field--flagged')
    for (const label of [/^Tenure/, /^Start date/, /^Purpose/, /^Remarks/]) expect(screen.getByLabelText(label).readOnly).toBe(true)
    // Resubmit is closed until the asked field is corrected or confirmed.
    const resubmit = screen.getByRole('button', { name: /Resubmit to LAS/ })
    expect(resubmit.disabled).toBe(true)
    await act(async () => { fireEvent.change(amount, { target: { value: '600000' } }) })
    expect(resubmit.disabled).toBe(false)
    await act(async () => { fireEvent.click(resubmit) })
    expect(api.resubmitLoanApplication).toHaveBeenCalledWith('9990-10000278', { changes: { requestedAmount: 600000 }, confirmed: [] })
    expect(onResubmitted).toHaveBeenCalled()
  })

  it('also accepts "correct as entered" for an asked field, sending no change for it', async () => {
    api.resubmitLoanApplication.mockResolvedValue({ application: {} })
    render(<PushbackCorrection app={APP} onClose={() => {}} onResubmitted={() => {}} />)
    await act(async () => { fireEvent.click(screen.getByLabelText('This is correct as entered')) })
    await act(async () => { fireEvent.click(screen.getByRole('button', { name: /Resubmit to LAS/ })) })
    expect(api.resubmitLoanApplication).toHaveBeenCalledWith('9990-10000278', { changes: {}, confirmed: ['requestedAmount'] })
  })

  it('shows a refusal in the customer’s words and stays open', async () => {
    api.resubmitLoanApplication.mockRejectedValue(new Error('This application is no longer waiting for your correction.'))
    render(<PushbackCorrection app={APP} onClose={() => {}} onResubmitted={() => {}} />)
    await act(async () => { fireEvent.change(screen.getByLabelText(/^Loan amount/), { target: { value: '600000' } }) })
    await act(async () => { fireEvent.click(screen.getByRole('button', { name: /Resubmit to LAS/ })) })
    expect(screen.getByRole('alert').textContent).toContain('no longer waiting for your correction')
  })
})
