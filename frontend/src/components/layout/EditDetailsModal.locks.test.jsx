// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest'
import { act, cleanup, fireEvent, render, screen, within } from '@testing-library/react'
import { REQUIRED_FORM_FIELDS } from '../../schemas/vendorRequestSchema'
import { requiredKeys } from './profileFields'
import * as api from '../../api/vendorApi'
import EditDetailsModal from './EditDetailsModal'
import { CHANGE_REQUEST_LOCKED_FIELDS } from '../../utils/changeRequestLocks'

/*
 * The details a change request may not touch (utils/changeRequestLocks.js): read-only on the change-details form, with or without a value on
 * record. The eligibility check is stubbed at the API module (isolated test data).
 */
vi.mock('../../api/vendorApi', async (importOriginal) => (await import('../../test/vendorApiMock')).mockVendorApi(await importOriginal(), {
  getUpdateEligibility: vi.fn(),
  createUpdateRequest: vi.fn(),
}))

const PROFILE = {
  vendor_id: 84, vendor_legal_name: 'Osprey Ltd', email: 'a@x.test', contact_no: '+919876543210', vendor_type: 'Organization', year_established: '2001',
  currency: 'INR', registration_number: 'R-1', msme_status: 'Not applicable', gstin: '27ABCDE1234F1Z5', pan: 'ABCDE1234F', aadhaar_no: '',
  street: '1 Road', city: 'Pune', district: 'Pune', region: 'Maharashtra', postal_code: '411001',
  account_holder_name: 'Osprey Ltd', bank_name: 'Bank', branch_name: 'Main', bank_account_no: '1234567890', ifsc_code: 'HDFC0000001',
}

async function openEditor(profile = PROFILE) {
  await act(async () => { render(<EditDetailsModal open profile={profile} onClose={vi.fn()} onSent={vi.fn()} />) })
  return screen.getByRole('dialog', { name: 'Edit Details' })
}
// The control on the editable (right) half for a label.
const control = (dialog, label) => {
  const caption = [...dialog.querySelectorAll('label')].find((item) => item.textContent.replace('*', '').replace('Changed', '').trim().toLowerCase() === label.toLowerCase())
  return caption ? dialog.querySelector(`#${caption.htmlFor}`) : null
}
const readOnly = (element) => Boolean(element && (element.disabled || element.readOnly))

afterEach(() => { cleanup(); vi.clearAllMocks() })

describe('details a change request may not touch', () => {
  it('lists the thirteen the user decided on, in the one constant', () => {
    expect([...CHANGE_REQUEST_LOCKED_FIELDS].sort()).toEqual([
      'aadhaar_no', 'cin', 'gstin', 'msme_status', 'pan', 'postal_code', 'region', 'registration_number', 'street', 'udyam_number', 'vendor_legal_name', 'vendor_type', 'year_established',
    ])
  })

  it('shows them read-only and keeps the rest editable', async () => {
    api.getUpdateEligibility.mockResolvedValue({ allowed: true, reason: null })
    const dialog = await openEditor()
    for (const label of ['Customer Legal Name', 'Customer Type', 'Year established', 'PAN', 'GSTIN', 'MSME Status', 'Address Line 1', 'State', 'Postal / PIN Code']) {
      expect(control(dialog, label), label).toBeTruthy()
      expect(readOnly(control(dialog, label)), label).toBe(true)
    }
    expect(readOnly(within(dialog).getByLabelText(/^City/))).toBe(false)
    expect(readOnly(within(dialog).getByLabelText(/^Branch/))).toBe(false)
  })

  it('keeps one with no value on record read-only too: it cannot be requested', async () => {
    api.getUpdateEligibility.mockResolvedValue({ allowed: true, reason: null })
    const dialog = await openEditor({ ...PROFILE, msme_status: 'Registered', udyam_number: '' })
    expect(readOnly(within(dialog).getByLabelText(/Udyam/))).toBe(true)
    expect(readOnly(control(dialog, 'Aadhaar Number'))).toBe(true)
  })

  it('asks for exactly what the onboarding form always asks for: bank details are optional, so a phone-only change sends without them', async () => {
    api.getUpdateEligibility.mockResolvedValue({ allowed: true, reason: null })
    api.createUpdateRequest.mockResolvedValue({ request_id: 50 })
    const noBank = { ...PROFILE, account_holder_name: '', bank_name: '', branch_name: '', bank_account_no: '', ifsc_code: '' }
    const onSent = vi.fn()
    await act(async () => { render(<EditDetailsModal open profile={noBank} onClose={vi.fn()} onSent={onSent} />) })
    const dialog = screen.getByRole('dialog', { name: 'Edit Details' })
    for (const label of [/^Account holder name/i, /^Bank name/i, /^Branch name/i, /^Account number/i, /^IFSC code/i]) expect(within(dialog).getByLabelText(label).required).toBe(false)
    for (const label of [/^City/, /^District/]) expect(within(dialog).getByLabelText(label).required).toBe(true)
    fireEvent.change(within(dialog).getByLabelText(/^City/), { target: { value: 'Mumbai' } })
    await act(async () => { fireEvent.submit(dialog) })
    expect(api.createUpdateRequest).toHaveBeenCalled()
    expect(onSent).toHaveBeenCalled()
  })

  it('takes its required list from the onboarding schema, so the two cannot drift', () => {
    expect([...requiredKeys].sort()).toEqual(['city', 'contact_no', 'currency', 'district', 'email', 'msme_status', 'postal_code', 'region', 'street', 'vendor_legal_name', 'vendor_type'])
    expect([...REQUIRED_FORM_FIELDS].sort()).toEqual(['currency', 'msmeStatus', 'registeredAddress1', 'registeredCity', 'registeredDistrict', 'registeredPostalCode', 'registeredState', 'vendorEmail', 'vendorLegalName', 'vendorPhone', 'vendorType'])
  })

  it('also locks what the server names in the eligibility answer', async () => {
    api.getUpdateEligibility.mockResolvedValue({ allowed: true, reason: null, locked_fields: ['bank_name'] })
    const dialog = await openEditor()
    await act(async () => {})
    expect(readOnly(within(dialog).getByLabelText(/^Bank name/i))).toBe(true)
  })
})
