// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest'
import { act, cleanup, fireEvent, render, screen, within } from '@testing-library/react'
import * as api from '../../api/vendorApi'
import PushbackCorrection, { PushbackNotice } from './PushbackCorrection'
import { isReturned, returnedLead, returnedRemark, statusOf } from '../../utils/drawdowns'
import { isWholePushback, returnedByText } from '../../utils/pushback'

/*
 * Pushback to Customer, Stage 1, as the backend sends it on every list row (camelCase `pushback`): a round with no items returns the whole
 * record. The notice (loan application, drawdown, closure, refund), the whole-record correction form, and the drawdown's returned state.
 * Isolated test data; the resubmit call is stubbed at the API module.
 */
vi.mock('../../api/vendorApi', async (importOriginal) => (await import('../../test/vendorApiMock')).mockVendorApi(await importOriginal(), {
  resubmitLoanApplication: vi.fn(),
}))

const ROUND = { status: 'Returned to Customer', round: 2, entityRound: 1, remarks: 'Please re-check everything.', returnedAt: '2026-12-05T10:00:00', returnedBy: 'checker', whole: true, etag: 'e1', items: [] }
const APP = { id: '9990-10000254', requestedAmount: 500000, tenureMonths: 12, startDate: '2027-01-10', purpose: 'Working capital', remarks: '', penalInterest: '', collateral: [], pushback: ROUND }
const FLAGGED = { ...ROUND, whole: false, items: [{ item_no: 1, field_key: 'requestedAmount', label: 'Loan amount', remark: 'Too high', fixed: false }] }

afterEach(() => { cleanup(); vi.clearAllMocks() })

describe('the returned notice', () => {
  it('says who returned it and when, shows the remark, and that the whole record can be corrected', () => {
    render(<PushbackNotice row={APP} noun="request" onCorrect={vi.fn()} />)
    const notice = screen.getByRole('region', { name: 'Returned for correction' })
    expect(within(notice).getByText(/Returned by the LAS Checker/)).toBeTruthy()
    expect(within(notice).getByText(/Round 2/)).toBeTruthy()
    expect(within(notice).getByText('Please re-check everything.')).toBeTruthy()
    expect(within(notice).getByText(/Your whole request was returned/)).toBeTruthy()
    expect(within(notice).queryByRole('list', { name: 'Requested changes' })).toBeNull()
  })

  it('has no button where the record cannot be resubmitted yet (closure, refund)', () => {
    render(<PushbackNotice row={APP} noun="request" />)
    expect(screen.queryByRole('button', { name: /Correct and Resubmit/ })).toBeNull()
  })

  it('still lists the flagged items, and only those, when the round has items', () => {
    render(<PushbackNotice row={{ ...APP, pushback: FLAGGED }} onCorrect={vi.fn()} />)
    expect(within(screen.getByRole('list', { name: 'Requested changes' })).getByText(/Loan amount/)).toBeTruthy()
    expect(screen.getByText(/Only the fields listed above can be changed/)).toBeTruthy()
  })
})

describe('the whole-record correction form', () => {
  it('opens the amount, start date, penal interest and remarks, keeps the rest read-only, and resubmits as it is', async () => {
    api.resubmitLoanApplication.mockResolvedValue({})
    const onResubmitted = vi.fn()
    render(<PushbackCorrection app={APP} onClose={vi.fn()} onResubmitted={onResubmitted} />)
    const form = screen.getByRole('form', { name: /Correct application/ })
    for (const label of [/^Loan amount/, /^Start date/, /^Penal interest/, /^Remarks/]) expect(within(form).getByLabelText(label).readOnly).toBe(false)
    for (const label of [/^Tenure/, /^Purpose/]) expect(within(form).getByLabelText(label).readOnly).toBe(true)
    // Nothing is flagged, so nothing has to be corrected first: an empty correction can be sent.
    const send = within(form).getByRole('button', { name: /Resubmit to LAS/ })
    expect(send.disabled).toBe(false)
    await act(async () => { fireEvent.click(send) })
    expect(api.resubmitLoanApplication).toHaveBeenCalledWith('9990-10000254', { changes: {}, confirmed: [] })
    expect(onResubmitted).toHaveBeenCalled()
  })

  it('sends only what was changed', async () => {
    api.resubmitLoanApplication.mockResolvedValue({})
    render(<PushbackCorrection app={APP} onClose={vi.fn()} onResubmitted={vi.fn()} />)
    fireEvent.change(screen.getByLabelText(/^Loan amount/), { target: { value: '450000' } })
    await act(async () => { fireEvent.click(screen.getByRole('button', { name: /Resubmit to LAS/ })) })
    expect(api.resubmitLoanApplication).toHaveBeenCalledWith('9990-10000254', { changes: { requestedAmount: 450000 }, confirmed: [] })
  })

  it('keeps the flagged-fields-only rule when the round has items', () => {
    render(<PushbackCorrection app={{ ...APP, pushback: FLAGGED }} onClose={vi.fn()} onResubmitted={vi.fn()} />)
    expect(screen.getByLabelText(/^Loan amount/).readOnly).toBe(false)
    expect(screen.getByLabelText(/^Start date/).readOnly).toBe(true)
    expect(screen.queryByLabelText(/^Penal interest/)).toBeNull()
    expect(screen.getByRole('button', { name: /Resubmit to LAS/ }).disabled).toBe(true)
  })
})

describe('a drawdown with an open return round', () => {
  const drawdown = { id: '9990-10000254', status: '01', statusText: 'Pending', pushback: ROUND }

  it('reads as returned for correction, by the checker, with the round’s remark, though its status is still Pending', () => {
    expect(isReturned(drawdown)).toBe(true)
    expect(statusOf(drawdown)).toMatchObject({ code: '04', text: 'Returned for Correction', tone: 'returned' })
    expect(returnedLead(drawdown)).toBe('Returned by the LAS Checker.')
    expect(returnedRemark(drawdown)).toBe('Please re-check everything.')
  })

  it('falls back to the maker and LAS’s return remark when the round does not say who', () => {
    const old = { id: 'd', status: '04', returnRemark: 'Fix the amount' }
    expect(isReturned(old)).toBe(true)
    expect(returnedLead(old)).toBe('Returned by the LAS Maker.')
    expect(returnedRemark(old)).toBe('Fix the amount')
  })
})

describe('reading the round', () => {
  it('is a whole-record return when the server says so, or the round has no items', () => {
    expect(isWholePushback(ROUND)).toBe(true)
    expect(isWholePushback({ ...ROUND, whole: undefined })).toBe(true)
    expect(isWholePushback(FLAGGED)).toBe(false)
    expect(isWholePushback(null)).toBe(false)
  })
  it('names who returned it', () => {
    expect(returnedByText({ returnedBy: 'maker' })).toBe('LAS Maker')
    expect(returnedByText({ returnedBy: null })).toBe('LAS')
  })
})
