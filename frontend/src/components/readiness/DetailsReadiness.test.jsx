// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { act, cleanup, fireEvent, render, screen, within } from '@testing-library/react'
import * as api from '../../api/vendorApi'
import DetailsNotice from './DetailsReadiness'
import useReadiness from '../../hooks/useReadiness'
import { gateOf } from '../../utils/readiness'

/*
 * The Demat / Bank notice and its Update Your ... Details dialog (DetailsReadiness.jsx) with the backend stubbed at the API module:
 * isolated test data in the shape of the portal's readiness answer (customer_readiness.py), never presented as live. LAS is the
 * record: the dialog sends the details to LAS, and the notice follows what LAS says (missing, Requested, Declined).
 */
vi.mock('../../api/vendorApi', async (importOriginal) => (await import('../../test/vendorApiMock')).mockVendorApi(await importOriginal(), {
  getReadiness: vi.fn(),
  submitDetailsRequest: vi.fn(),
  verifyDematId: vi.fn(),
}))

const READY = { demat: { ready: true, missing: [], request: null }, bank: { ready: true, missing: [], request: null }, unavailable: false }
const DEMAT_MISSING = [{ key: 'dp_id', label: 'DP ID' }, { key: 'bo_id', label: 'BO ID' }]
const BANK_MISSING = [{ key: 'bank_account_no', label: 'Account No' }, { key: 'ifsc_code', label: 'IFSC' }]
const REQUESTED = { id: 'DU-1', status: 'Requested', requestedAt: '2026-11-21T10:00:00', remark: '' }
const missing = (kind, list, request = null) => ({ ...READY, [kind]: { ready: false, missing: list, request } })

// The notice for one kind as a screen uses it: the readiness hook, the gate, and the notice.
function Harness({ kind }) {
  const readiness = useReadiness()
  const gate = gateOf(readiness.data, kind)
  return <><DetailsNotice kind={kind} gate={gate} onSent={readiness.refresh} /><p data-testid="blocked">{String(gate.blocked)}</p></>
}
const show = async (kind) => { await act(async () => { render(<Harness kind={kind} />) }) }
const click = async (el) => { await act(async () => { fireEvent.click(el) }) }
const dialog = () => screen.getByRole('dialog')
const field = (label) => within(dialog()).getByLabelText(label)
const type = async (label, value) => { await act(async () => { fireEvent.change(field(label), { target: { value } }) }) }
const send = () => click(within(dialog()).getByRole('button', { name: 'Submit' }))

beforeEach(() => {
  api.getReadiness.mockResolvedValue(READY)
  Element.prototype.scrollIntoView = vi.fn() // the pick list scrolls its active row into view; jsdom has no layout
})
afterEach(() => { cleanup(); vi.clearAllMocks() })

describe('the details notice', () => {
  it('shows nothing when LAS holds the details, or cannot say', async () => {
    await show('demat')
    expect(screen.queryByText('Add Your Demat Details to Apply for a Loan')).toBeNull()
    cleanup()
    api.getReadiness.mockResolvedValue({ ...READY, unavailable: true })
    await show('demat')
    expect(screen.getByTestId('blocked').textContent).toBe('false')
    cleanup()
    api.getReadiness.mockRejectedValue(new Error('down'))
    await show('bank')
    expect(screen.getByTestId('blocked').textContent).toBe('false')
  })

  it('treats an unavailable answer as ready even when it lists missing fields', async () => {
    api.getReadiness.mockResolvedValue({ ...missing('demat', DEMAT_MISSING), unavailable: true })
    await show('demat')
    expect(screen.getByTestId('blocked').textContent).toBe('false')
  })

  it('names the missing Demat fields with a primary button', async () => {
    api.getReadiness.mockResolvedValue(missing('demat', DEMAT_MISSING))
    await show('demat')
    expect(screen.getByRole('heading', { name: 'Add Your Demat Details to Apply for a Loan' })).toBeTruthy()
    expect(screen.getByText(/DP ID and BO ID/)).toBeTruthy()
    expect(screen.getByRole('button', { name: 'Update Your Demat Details' }).disabled).toBe(false)
  })

  it('names the missing Bank fields with a primary button', async () => {
    api.getReadiness.mockResolvedValue(missing('bank', BANK_MISSING))
    await show('bank')
    expect(screen.getByRole('heading', { name: 'Add Your Bank Details to Request a Drawdown' })).toBeTruthy()
    expect(screen.getByText(/Account No and IFSC/)).toBeTruthy()
    expect(screen.getByRole('button', { name: 'Update Your Bank Details' }).disabled).toBe(false)
  })

  it('says Sent to LAS and turns the button off while the request is with LAS', async () => {
    api.getReadiness.mockResolvedValue(missing('demat', DEMAT_MISSING, REQUESTED))
    await show('demat')
    expect(screen.getByText('Sent to LAS. Waiting for Your Details to Be Updated.')).toBeTruthy()
    expect(screen.getByRole('button', { name: 'Update Your Demat Details' }).disabled).toBe(true)
  })

  it('shows the reason when LAS declined, and lets the customer send again', async () => {
    api.getReadiness.mockResolvedValue(missing('bank', BANK_MISSING, { ...REQUESTED, status: 'Declined', remark: 'The IFSC does not match the bank.' }))
    await show('bank')
    expect(screen.getByText(/The IFSC does not match the bank\./)).toBeTruthy()
    expect(screen.queryByText(/Sent to LAS/)).toBeNull()
    expect(screen.getByRole('button', { name: 'Update Your Bank Details' }).disabled).toBe(false)
  })
})

describe('the Update Your Details dialog', () => {
  it('asks only for the missing Demat fields', async () => {
    api.getReadiness.mockResolvedValue(missing('demat', DEMAT_MISSING))
    await show('demat')
    await click(screen.getByRole('button', { name: 'Update Your Demat Details' }))
    expect(field('DP ID')).toBeTruthy()
    expect(field('BO ID')).toBeTruthy()
    expect(within(dialog()).queryByLabelText('Demat ID')).toBeNull()
    expect(within(dialog()).queryByRole('combobox', { name: 'Depository' })).toBeNull()
  })

  it('offers the Depository as CDSL or NSDL when it is missing', async () => {
    api.getReadiness.mockResolvedValue(missing('demat', [{ key: 'demat_id', label: 'Demat ID' }, { key: 'depository', label: 'Depository' }]))
    await show('demat')
    await click(screen.getByRole('button', { name: 'Update Your Demat Details' }))
    expect(field('Demat ID')).toBeTruthy()
    await click(within(dialog()).getByRole('combobox', { name: 'Depository' }))
    expect(screen.getAllByRole('option').map((o) => o.textContent).filter((t) => /^(CDSL|NSDL)$/.test(t))).toEqual(['CDSL', 'NSDL'])
  })

  it('asks only for the missing Bank fields', async () => {
    api.getReadiness.mockResolvedValue(missing('bank', BANK_MISSING))
    await show('bank')
    await click(screen.getByRole('button', { name: 'Update Your Bank Details' }))
    expect(field('Account No')).toBeTruthy()
    expect(field('IFSC')).toBeTruthy()
    expect(within(dialog()).queryByLabelText('Branch')).toBeNull()
  })

  it('checks the details like the onboarding form and sends nothing while one is wrong', async () => {
    api.getReadiness.mockResolvedValue(missing('bank', BANK_MISSING))
    await show('bank')
    await click(screen.getByRole('button', { name: 'Update Your Bank Details' }))
    await send()
    expect(within(dialog()).getByText('Enter Your Account No')).toBeTruthy()
    expect(within(dialog()).getByText('Enter Your IFSC')).toBeTruthy()
    await type('Account No', '12345')
    await type('IFSC', 'HDFC1001234')
    await send()
    expect(within(dialog()).getByText('Enter a valid 6–17 digit account number (digits only)')).toBeTruthy()
    expect(within(dialog()).getByText('Enter a valid IFSC, e.g. HDFC0001234')).toBeTruthy()
    expect(api.submitDetailsRequest).not.toHaveBeenCalled()
  })

  it('checks the Demat IDs', async () => {
    api.getReadiness.mockResolvedValue(missing('demat', DEMAT_MISSING))
    await show('demat')
    await click(screen.getByRole('button', { name: 'Update Your Demat Details' }))
    await type('DP ID', 'IN30')
    await type('BO ID', '123')
    await send()
    expect(within(dialog()).getByText(/Enter a Valid DP ID/)).toBeTruthy()
    expect(within(dialog()).getByText(/Enter a Valid BO ID/)).toBeTruthy()
    expect(api.submitDetailsRequest).not.toHaveBeenCalled()
  })

  it('sends the cleaned values to LAS, closes, and the notice then says Sent to LAS', async () => {
    api.getReadiness.mockResolvedValueOnce(missing('bank', BANK_MISSING)).mockResolvedValue(missing('bank', BANK_MISSING, REQUESTED))
    api.submitDetailsRequest.mockResolvedValue({ request: REQUESTED })
    await show('bank')
    await click(screen.getByRole('button', { name: 'Update Your Bank Details' }))
    await type('Account No', '1234 5678 9012')
    await type('IFSC', 'hdfc0001234')
    await send()
    expect(api.submitDetailsRequest).toHaveBeenCalledWith({ kind: 'bank', values: { bank_account_no: '123456789012', ifsc_code: 'HDFC0001234' } })
    expect(screen.queryByRole('dialog')).toBeNull()
    expect(screen.getByText('Sent to LAS. Waiting for Your Details to Be Updated.')).toBeTruthy()
    expect(screen.getByRole('button', { name: 'Update Your Bank Details' }).disabled).toBe(true)
  })

  it('shows the Sending state while the request is out, and does not send twice', async () => {
    api.getReadiness.mockResolvedValue(missing('demat', DEMAT_MISSING))
    let finish
    api.submitDetailsRequest.mockReturnValue(new Promise((resolve) => { finish = resolve }))
    await show('demat')
    await click(screen.getByRole('button', { name: 'Update Your Demat Details' }))
    await type('DP ID', 'in300214')
    await type('BO ID', '1234567890123456')
    await send()
    expect(within(dialog()).getByRole('button', { name: /Sending/ }).disabled).toBe(true)
    await act(async () => { fireEvent.submit(within(dialog()).getByRole('form', { name: 'Update Your Demat Details' })) })
    expect(api.submitDetailsRequest).toHaveBeenCalledTimes(1)
    expect(api.submitDetailsRequest).toHaveBeenCalledWith({ kind: 'demat', values: { dp_id: 'IN300214', bo_id: '1234567890123456' } })
    await act(async () => { finish({ request: REQUESTED }) })
  })

  it('shows a refusal from LAS inline and keeps what was typed', async () => {
    api.getReadiness.mockResolvedValue(missing('demat', DEMAT_MISSING))
    api.submitDetailsRequest.mockRejectedValue(Object.assign(new Error('The DP ID is not one LAS knows.'), { status: 400 }))
    await show('demat')
    await click(screen.getByRole('button', { name: 'Update Your Demat Details' }))
    await type('DP ID', 'IN300214')
    await type('BO ID', '1234567890123456')
    await send()
    expect(within(dialog()).getByRole('alert').textContent).toMatch(/The DP ID is not one LAS knows\./)
    expect(field('DP ID').value).toBe('IN300214')
    expect(within(dialog()).getByRole('button', { name: 'Submit' }).disabled).toBe(false)
  })
})

// The Demat ID and the bank account number are looked up on their own, a moment after the last key (no Verify buttons): the state shows
// inside the box (a spinner, then a green tick), and a value the service refused is not sent again until it is edited.
const settle = (ms = 1150) => act(async () => { await new Promise((resolve) => setTimeout(resolve, ms)) })
const verified = () => within(dialog()).queryByRole('img', { name: 'Verified' })

describe('the Demat ID check in the dialog', () => {
  const ALL_DEMAT = [{ key: 'demat_id', label: 'Demat ID' }, { key: 'dp_id', label: 'DP ID' }, { key: 'bo_id', label: 'BO ID' }, { key: 'depository', label: 'Depository' }]
  const open = async () => {
    api.getReadiness.mockResolvedValue(missing('demat', ALL_DEMAT))
    await show('demat')
    await click(screen.getByRole('button', { name: 'Update Your Demat Details' }))
  }
  const submit = () => within(dialog()).getByRole('button', { name: 'Submit' })

  it('has no Verify button, keeps Submit off until the Demat ID is verified, and waits while it is still being typed', async () => {
    await open()
    expect(within(dialog()).queryByRole('button', { name: /Verify/ })).toBeNull()
    expect(submit().disabled).toBe(true)
    expect(within(dialog()).getByText('Your Demat ID has to be verified before you can send your details.')).toBeTruthy()
    await type('Demat ID', '12081600')
    expect(submit().disabled).toBe(true)
    expect(api.verifyDematId).not.toHaveBeenCalled()
  })

  it('looks the Demat ID up by itself, fills the DP ID, BO ID and Depository, then sends them', async () => {
    api.verifyDematId.mockResolvedValue({ verified: true, message: 'Demat ID verified. The DP ID, BO ID and depository are filled in.', fill: { dp_id: '12081600', bo_id: '1208160012345678', depository: 'CDSL' } })
    api.submitDetailsRequest.mockResolvedValue({ request: REQUESTED })
    await open()
    await type('Demat ID', '1208 1600')
    await settle()
    expect(api.verifyDematId).toHaveBeenCalledWith('12081600')
    expect(field('DP ID').value).toBe('12081600')
    expect(field('BO ID').value).toBe('1208160012345678')
    expect(within(dialog()).getByRole('combobox', { name: 'Depository' }).textContent).toContain('CDSL')
    expect(verified()).toBeTruthy()
    expect(within(dialog()).getByText(/Demat ID verified/)).toBeTruthy()
    expect(submit().disabled).toBe(false)
    await click(submit())
    expect(api.submitDetailsRequest).toHaveBeenCalledWith({ kind: 'demat', values: { demat_id: '12081600', dp_id: '12081600', bo_id: '1208160012345678', depository: 'CDSL' } })
  })

  it('shows a spinner inside the box while the answer is awaited', async () => {
    let answer
    api.verifyDematId.mockReturnValue(new Promise((resolve) => { answer = resolve }))
    await open()
    await type('Demat ID', '12081600')
    await settle()
    expect(within(dialog()).getByRole('status', { name: 'Verifying' })).toBeTruthy()
    await act(async () => { answer({ verified: true, message: 'Demat ID verified.', fill: {} }) })
    expect(within(dialog()).queryByRole('status', { name: 'Verifying' })).toBeNull()
    expect(verified()).toBeTruthy()
  })

  it('leaves a depository other than CDSL or NSDL for the customer to choose', async () => {
    api.verifyDematId.mockResolvedValue({ verified: true, message: 'Demat ID verified.', fill: { dp_id: '12081600', bo_id: '1208160012345678' } })
    await open()
    await type('Demat ID', '12081600')
    await settle()
    expect(within(dialog()).getByRole('combobox', { name: 'Depository' }).textContent).toContain('Select Depository')
  })

  it('says so and keeps Submit off when the service does not find the Demat ID, and does not ask again for the same value', async () => {
    api.verifyDematId.mockResolvedValue({ verified: false, message: 'No Demat details found for this Demat ID.' })
    await open()
    await type('Demat ID', '12081600')
    await settle()
    expect(within(dialog()).getByText('No Demat details found for this Demat ID.')).toBeTruthy()
    expect(verified()).toBeNull()
    expect(submit().disabled).toBe(true)
    await settle()
    expect(api.verifyDematId).toHaveBeenCalledTimes(1)
  })

  it('shows the check is not possible when the service is unavailable, and (as the onboarding form does) still lets the details go', async () => {
    api.verifyDematId.mockRejectedValue(Object.assign(new Error('Verification is unavailable right now. Please try again shortly.'), { unavailable: true }))
    api.submitDetailsRequest.mockResolvedValue({ request: REQUESTED })
    await open()
    await type('Demat ID', '12081600')
    await settle()
    expect(within(dialog()).getByText('Verification is unavailable right now. Please try again shortly.')).toBeTruthy()
    expect(within(dialog()).getByText(/You can still send it, and LAS will check it/)).toBeTruthy()
    expect(submit().disabled).toBe(false)
  })

  it('does not ask the service about a Demat ID that is too short', async () => {
    await open()
    await type('Demat ID', '12')
    await settle()
    expect(api.verifyDematId).not.toHaveBeenCalled()
    expect(submit().disabled).toBe(true)
  })

  it('undoes the verification when the Demat ID is edited, and checks the new one', async () => {
    api.verifyDematId.mockResolvedValue({ verified: true, message: 'Demat ID verified.', fill: {} })
    await open()
    await type('Demat ID', '12081600')
    await settle()
    expect(submit().disabled).toBe(false)
    await type('Demat ID', '12081601')
    expect(submit().disabled).toBe(true)
    await settle()
    expect(api.verifyDematId).toHaveBeenLastCalledWith('12081601')
    expect(submit().disabled).toBe(false)
  })

  it('does not ask to verify when the Demat ID is not one of the missing fields', async () => {
    api.getReadiness.mockResolvedValue(missing('demat', DEMAT_MISSING))
    await show('demat')
    await click(screen.getByRole('button', { name: 'Update Your Demat Details' }))
    expect(verified()).toBeNull()
    expect(submit().disabled).toBe(false)
  })
})


describe('the bank account number is looked up with FS TPI on its own and fills in the rest', () => {
  const ALL_BANK = ['bank_account_no', 'account_holder_name', 'bank_name', 'branch_name', 'ifsc_code'].map((key) => ({ key, label: key }))
  const FILL = { ifsc_code: 'HDFC0000123', account_holder_name: 'Tarang Capital Holdings Pvt Ltd', bank_name: 'HDFC Bank Ltd', branch_name: 'Nariman Point, Mumbai' }
  const open = async (list = ALL_BANK) => {
    api.getReadiness.mockResolvedValue(missing('bank', list))
    api.verifyBankAccount.mockResolvedValue({ verified: true, message: 'Bank account verified.', fill: FILL })
    await show('bank')
    await click(screen.getByRole('button', { name: 'Update Your Bank Details' }))
  }
  const submit = () => within(dialog()).getByRole('button', { name: 'Submit' })

  it('asks for the account number first, and has no Verify button', async () => {
    await open()
    const labels = [...dialog().querySelectorAll('label')].map((l) => l.textContent.replace('*', '').trim())
    expect(labels[0]).toBe('Account No')
    expect(within(dialog()).queryByRole('button', { name: /Verify/ })).toBeNull()
  })

  it('fills in the holder, bank, branch and IFSC from the account number alone, then sends them', async () => {
    api.submitDetailsRequest.mockResolvedValue({ request: REQUESTED })
    await open()
    expect(submit().disabled).toBe(true)
    await type('Account No', '50200012345678')
    expect(api.verifyBankAccount).not.toHaveBeenCalled() // an account number can still grow: it waits a moment after the last key
    await settle()
    expect(api.verifyBankAccount).toHaveBeenCalledWith('50200012345678', { ifsc: '', holderName: '' })
    expect(field('Account Holder').value).toBe('Tarang Capital Holdings Pvt Ltd')
    expect(field('Bank').value).toBe('HDFC Bank Ltd')
    expect(field('Branch').value).toBe('Nariman Point, Mumbai')
    expect(field('IFSC').value).toBe('HDFC0000123')
    expect(verified()).toBeTruthy()
    expect(submit().disabled).toBe(false)
    await send()
    expect(api.submitDetailsRequest).toHaveBeenCalledWith({ kind: 'bank', values: {
      bank_account_no: '50200012345678', account_holder_name: 'Tarang Capital Holdings Pvt Ltd', bank_name: 'HDFC Bank Ltd', branch_name: 'Nariman Point, Mumbai', ifsc_code: 'HDFC0000123' } })
  })

  it('fills in nothing for an account that is not the customer’s, says why, and verifies by matching once the IFSC and holder name are typed', async () => {
    await open()
    api.verifyBankAccount.mockResolvedValueOnce({ verified: false, message: 'This account could not be matched to your PAN, so its details cannot be filled in.' })
    await type('Account No', '50200012345678')
    await settle()
    expect(within(dialog()).getByText(/could not be matched to your PAN/)).toBeTruthy()
    expect(field('Account Holder').value).toBe('')
    expect(submit().disabled).toBe(true)
    api.verifyBankAccount.mockResolvedValueOnce({ verified: true, message: 'Bank account verified.' })
    await type('Account Holder', 'Tarang Capital')
    await type('IFSC', 'HDFC0000123')
    await settle()
    expect(api.verifyBankAccount).toHaveBeenLastCalledWith('50200012345678', { ifsc: 'HDFC0000123', holderName: 'Tarang Capital' })
    expect(verified()).toBeTruthy()
  })

  it('asks for a fresh check when the account number or a filled-in detail is edited afterwards', async () => {
    await open()
    await type('Account No', '50200012345678')
    await settle()
    expect(submit().disabled).toBe(false)
    await type('IFSC', 'HDFC0000124')
    expect(submit().disabled).toBe(true)
    await type('IFSC', 'HDFC0000123')
    await type('Account No', '50200012345679')
    expect(submit().disabled).toBe(true)
    expect(verified()).toBeNull()
  })

  it('only helps fill when LAS already holds the holder name: Submit is not held for it', async () => {
    await open([ALL_BANK[0], ALL_BANK[4]])
    expect(submit().disabled).toBe(false)
    await type('Account No', '50200012345678')
    await settle()
    expect(field('IFSC').value).toBe('HDFC0000123')
    expect(within(dialog()).queryByLabelText('Account Holder')).toBeNull()
  })

  it('says so when the service cannot be reached, and does not hold the details back (as with the Demat ID)', async () => {
    await open()
    api.verifyBankAccount.mockRejectedValueOnce(Object.assign(new Error('Verification is unavailable right now. Please try again shortly.'), { unavailable: true }))
    await type('Account No', '50200012345678')
    await settle()
    expect(within(dialog()).getByText(/could not be checked right now/)).toBeTruthy()
    expect(submit().disabled).toBe(false)
  })

  it('never asks which services the onboarding form can verify', async () => {
    await open()
    expect(api.getVerificationServices).not.toHaveBeenCalled()
  })
})
