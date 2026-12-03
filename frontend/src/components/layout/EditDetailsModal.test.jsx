// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest'
import { act, cleanup, fireEvent, render, screen, within } from '@testing-library/react'
import * as api from '../../api/vendorApi'
import EditDetailsModal from './EditDetailsModal'

/*
 * Edit details (EditDetailsModal.jsx): details can change only before loan disbursement. The eligibility check and the
 * request are stubbed at the API module (isolated test data, never presented as live).
 */
vi.mock('../../api/vendorApi', async (importOriginal) => (await import('../../test/vendorApiMock')).mockVendorApi(await importOriginal(), {
  getUpdateEligibility: vi.fn(),
  createUpdateRequest: vi.fn(),
}))

const PROFILE = {
  vendor_id: 84, vendor_legal_name: 'Osprey Ltd', email: 'a@x.test', contact_no: '+919876543210', vendor_type: '', year_established: '2001',
  currency: 'INR', registration_number: 'R-1', msme_status: 'Not applicable', gstin: '27ABCDE1234F1Z5', pan: 'ABCDE1234F', aadhaar_no: '',
  street: '1 Road', city: 'Pune', district: 'Pune', region: 'Maharashtra', postal_code: '411001',
  account_holder_name: 'Osprey Ltd', bank_name: 'Bank', branch_name: 'Main', bank_account_no: '1234567890', ifsc_code: 'HDFC0000001',
}
const LOCKED = 'Your details can’t be changed after your loan has been disbursed. Please contact support if something is wrong.'

async function openEditor(profile = PROFILE) {
  const onSent = vi.fn()
  await act(async () => { render(<EditDetailsModal open profile={profile} onClose={vi.fn()} onSent={onSent} />) })
  return { dialog: screen.getByRole('dialog', { name: 'Edit Details' }), onSent }
}
const send = (dialog) => within(dialog).getByRole('button', { name: /Send request/ })

afterEach(() => { cleanup(); vi.clearAllMocks() })

describe('Edit details before disbursement only', () => {
  it('says why details are locked and keeps Send off', async () => {
    api.getUpdateEligibility.mockResolvedValue({ allowed: false, reason: LOCKED })
    const { dialog } = await openEditor()
    expect(api.getUpdateEligibility).toHaveBeenCalledTimes(1)
    expect(within(dialog).getByRole('alert').textContent.trim()).toBe(LOCKED)
    fireEvent.change(within(dialog).getByLabelText(/^City/), { target: { value: 'Mumbai' } })
    expect(send(dialog).disabled).toBe(true)
  })

  it('sends when allowed, and shows the backend’s lock (409 details_locked) if it is refused meanwhile', async () => {
    api.getUpdateEligibility.mockResolvedValue({ allowed: true, reason: null })
    api.createUpdateRequest.mockRejectedValue(Object.assign(new Error(LOCKED), { status: 409, code: 'details_locked' }))
    const { dialog, onSent } = await openEditor()
    expect(within(dialog).queryByRole('alert')).toBeNull()
    fireEvent.change(within(dialog).getByLabelText(/^City/), { target: { value: 'Mumbai' } })
    expect(send(dialog).disabled).toBe(false)
    await act(async () => { fireEvent.submit(dialog) })
    expect(api.createUpdateRequest).toHaveBeenCalledWith(84, expect.objectContaining({ city: 'Mumbai' }))
    expect(onSent).not.toHaveBeenCalled()
    expect(within(dialog).getAllByRole('alert').map((a) => a.textContent.trim())).toEqual([LOCKED])
    expect(send(dialog).disabled).toBe(true)
  })

  it('still lets the backend decide when the check itself cannot be made', async () => {
    api.getUpdateEligibility.mockRejectedValue(new Error('down'))
    api.createUpdateRequest.mockResolvedValue({ request_id: 40 })
    const { dialog, onSent } = await openEditor()
    fireEvent.change(within(dialog).getByLabelText(/^City/), { target: { value: 'Mumbai' } })
    await act(async () => { fireEvent.submit(dialog) })
    expect(onSent).toHaveBeenCalled()
  })
})

describe('the MSME status decides between the CIN and the Udyam number, for every customer type (2026-11-16)', () => {
  const CIN = 'U74999MH2011PTC000042'
  const ORG = { ...PROFILE, vendor_type: 'Organization', msme_status: 'Not registered', cin: CIN, udyam_number: '' }
  const cinField = (dialog) => within(dialog).queryByLabelText(/^CIN/)
  const udyamField = (dialog) => within(dialog).queryByLabelText(/^MSME \/ Udyam number/)
  const setStatus = (dialog, value) => fireEvent.change(within(dialog).getByLabelText(/^MSME status/), { target: { value } })

  it('asks a registered Organization for the Udyam number only, and drops its CIN', async () => {
    api.getUpdateEligibility.mockResolvedValue({ allowed: true, reason: null })
    api.createUpdateRequest.mockResolvedValue({ request_id: 41 })
    const { dialog, onSent } = await openEditor(ORG)
    expect(cinField(dialog).required).toBe(true)
    expect(udyamField(dialog)).toBeNull()
    setStatus(dialog, 'Registered')
    expect(cinField(dialog)).toBeNull()
    expect(udyamField(dialog).required).toBe(true)
    await act(async () => { fireEvent.submit(dialog) })
    expect(within(dialog).getByRole('alert').textContent).toContain('Udyam Registration Number Is Required')
    expect(api.createUpdateRequest).not.toHaveBeenCalled()
    fireEvent.change(udyamField(dialog), { target: { value: 'UDYAM-MH-01-0000042' } })
    await act(async () => { fireEvent.submit(dialog) })
    expect(api.createUpdateRequest).toHaveBeenCalledWith(84, expect.objectContaining({ msme_status: 'Registered', udyam_number: 'UDYAM-MH-01-0000042', cin: '' }))
    expect(onSent).toHaveBeenCalled()
  })

  it('asks for the CIN only once the status is Not registered or Not applicable', async () => {
    api.getUpdateEligibility.mockResolvedValue({ allowed: true, reason: null })
    const { dialog } = await openEditor({ ...ORG, msme_status: 'Registered', udyam_number: 'UDYAM-MH-01-0000042', cin: '' })
    expect(cinField(dialog)).toBeNull()
    for (const status of ['Not registered', 'Not applicable']) {
      setStatus(dialog, status)
      expect(udyamField(dialog)).toBeNull()
      expect(cinField(dialog).required).toBe(true)
      await act(async () => { fireEvent.submit(dialog) })
      expect(within(dialog).getByRole('alert').textContent).toContain('CIN Is Required')
    }
    expect(api.createUpdateRequest).not.toHaveBeenCalled()
  })

  it('leaves a value already on record alone when the status is not changed', async () => {
    api.getUpdateEligibility.mockResolvedValue({ allowed: true, reason: null })
    api.createUpdateRequest.mockResolvedValue({ request_id: 42 })
    const { dialog } = await openEditor({ ...ORG, msme_status: 'Registered', udyam_number: 'UDYAM-MH-01-0000042' })
    fireEvent.change(within(dialog).getByLabelText(/^City/), { target: { value: 'Mumbai' } })
    await act(async () => { fireEvent.submit(dialog) })
    expect(api.createUpdateRequest).toHaveBeenCalledWith(84, expect.objectContaining({ city: 'Mumbai', cin: CIN, udyam_number: 'UDYAM-MH-01-0000042' }))
  })
})


describe('verifying the details that were changed (FS TPI)', () => {
  const SERVICES = ['PAN', 'GSTIN', 'AADHAAR', 'UDYAM', 'BANK']
  const AADHAAR = '2345 6789 0123'
  // A changed value is verified on its own once it is complete, a moment after the last key (a bank account number waits longer).
  const settle = (ms = 400) => act(async () => { await new Promise((resolve) => setTimeout(resolve, ms)) })
  const setup = async (profile = PROFILE) => {
    api.getUpdateEligibility.mockResolvedValue({ allowed: true, reason: null })
    api.getVerificationServices.mockResolvedValue(SERVICES)
    api.verifyIdentity.mockResolvedValue({ verified: true, message: 'verified' })
    api.createUpdateRequest.mockResolvedValue({ request_id: 41 })
    return openEditor(profile)
  }

  it('has no Verify buttons, and checks nothing, for details that were not changed', async () => {
    const { dialog } = await setup()
    expect(within(dialog).queryAllByRole('button', { name: /^Verify/ })).toHaveLength(0)
    fireEvent.change(within(dialog).getByLabelText(/^City/), { target: { value: 'Mumbai' } })
    expect(within(dialog).queryAllByRole('button', { name: /^Verify/ })).toHaveLength(0)
    await act(async () => { fireEvent.submit(dialog) })
    expect(api.verifyIdentity).not.toHaveBeenCalled()
    expect(api.createUpdateRequest).toHaveBeenCalled()
  })

  it('holds a changed Aadhaar number until it is verified, then sends', async () => {
    const { dialog, onSent } = await setup()
    fireEvent.change(within(dialog).getByLabelText(/^Aadhaar number/), { target: { value: AADHAAR } })
    await act(async () => { fireEvent.submit(dialog) })
    expect(api.createUpdateRequest).not.toHaveBeenCalled()
    expect(within(dialog).getAllByRole('alert').map((a) => a.textContent.trim())).toContain('Verify the Aadhaar number before sending.')
    await settle()
    expect(api.verifyIdentity).toHaveBeenCalledWith('AADHAAR', '234567890123', expect.objectContaining({ pan: 'ABCDE1234F' }))
    expect(within(dialog).getByRole('img', { name: 'Verified' })).toBeTruthy()
    await act(async () => { fireEvent.submit(dialog) })
    expect(onSent).toHaveBeenCalled()
  })

  it('verifies a changed bank account against the IFSC, holder name and PAN on file, and shows why it was refused', async () => {
    const { dialog } = await setup()
    api.verifyIdentity.mockResolvedValue({ verified: false, message: 'The IFSC does not match this bank account.' })
    fireEvent.change(within(dialog).getByLabelText(/^Account number/), { target: { value: '50200012345678' } })
    await settle(1200)
    expect(api.verifyIdentity).toHaveBeenCalledWith('BANK', '50200012345678', expect.objectContaining({ pan: 'ABCDE1234F', ifsc: 'HDFC0000001', account_holder_name: 'Osprey Ltd' }))
    expect(within(dialog).getByText('The IFSC does not match this bank account.')).toBeTruthy()
    await act(async () => { fireEvent.submit(dialog) })
    expect(api.createUpdateRequest).not.toHaveBeenCalled()
  })

  it('drops a verification when the number is edited again', async () => {
    const { dialog } = await setup()
    const field = within(dialog).getByLabelText(/^Aadhaar number/)
    fireEvent.change(field, { target: { value: AADHAAR } })
    await settle()
    expect(within(dialog).getByRole('img', { name: 'Verified' })).toBeTruthy()
    fireEvent.change(field, { target: { value: '2345 6789 0124' } })
    expect(within(dialog).queryByRole('img', { name: 'Verified' })).toBeNull()
    await settle()
    expect(api.verifyIdentity).toHaveBeenLastCalledWith('AADHAAR', '234567890124', expect.anything())
    expect(within(dialog).getByRole('img', { name: 'Verified' })).toBeTruthy()
  })

  it('does not ask for a bank or Udyam check the server cannot make yet', async () => {
    api.getUpdateEligibility.mockResolvedValue({ allowed: true, reason: null })
    api.getVerificationServices.mockResolvedValue(['PAN', 'GSTIN', 'AADHAAR'])
    api.createUpdateRequest.mockResolvedValue({ request_id: 41 })
    const { dialog, onSent } = await openEditor()
    fireEvent.change(within(dialog).getByLabelText(/^Account number/), { target: { value: '50200012345678' } })
    expect(within(dialog).queryByRole('button', { name: /^Verify/ })).toBeNull()
    await act(async () => { fireEvent.submit(dialog) })
    expect(onSent).toHaveBeenCalled()
  })
})
