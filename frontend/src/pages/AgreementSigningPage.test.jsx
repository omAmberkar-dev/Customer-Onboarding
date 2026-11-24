// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest'
import { act, cleanup, fireEvent, render, screen, within } from '@testing-library/react'
import { MemoryRouter, useLocation } from 'react-router-dom'
import AppRoutes from '../routes/AppRoutes'
import * as api from '../api/vendorApi'

/*
 * The agreement pages through the real routes and auth provider, every backend call stubbed: a customer whose agreement
 * awaits the signature is led to /agreement from any page (support stays open, with the reference prefilled); "approved"
 * shows the agreement being prepared; "agreement_signed" the signed copy, sent to LAS. Isolated test data only.
 */
vi.mock('../api/vendorApi', async (importOriginal) => (await import('../test/vendorApiMock')).mockVendorApi(await importOriginal(), {
  getVendorProfile: vi.fn(),
  listAgreements: vi.fn(),
}))
vi.mock('../components/agreement/PdfDocument', () => ({ default: ({ title }) => <p>PDF {title}</p> }))

const SENT = {
  id: 'LASAGR-T1', version: 1, reference: 'AGR/TEST/1', status: 'sent', issued_at: '2026-11-18T10:00:00Z', document: { filename: 't.pdf' },
  can_sign: true, signed: null,
  signing: { method: 'esign', available: true, reason: null, signatory: { name: 'Test Signer', designation: 'Director', mobile_masked: '+91 ******1234' }, signature_methods: ['draw', 'type', 'upload'], otp: { length: 6 } },
}
const SIGNED = { ...SENT, status: 'signed', can_sign: false, signing: null, signed: { signed_at: '2026-11-19T10:00:00Z', filename: 't_signed.pdf' } }

function Where() {
  return <p data-testid="where">{useLocation().pathname}{useLocation().search}</p>
}

async function renderAt(path, stage, items = []) {
  api.getVendorProfile.mockResolvedValue({ vendor_id: 84, name: 'Test Customer', stage, agreement: stage === 'agreement' ? { id: SENT.id, reference: SENT.reference, version: 1, blocking: true } : null })
  api.listAgreements.mockResolvedValue({ items, stage })
  sessionStorage.setItem('vendor-onboarding-auth', JSON.stringify({ email: 't@x.test', vendor_id: 84, token: 't' }))
  URL.createObjectURL = vi.fn(() => 'blob:x')
  URL.revokeObjectURL = vi.fn()
  api.fetchAgreementDocumentUrl.mockResolvedValue('blob:issued')
  await act(async () => {
    render(<MemoryRouter initialEntries={[path]}><AppRoutes /><Where /></MemoryRouter>)
  })
}

afterEach(() => { cleanup(); sessionStorage.clear(); vi.clearAllMocks() })

describe('Agreement pages', () => {
  it('leads a customer whose agreement awaits the signature to /agreement from any page', async () => {
    await renderAt('/loans', 'agreement', [SENT])
    expect(screen.getByTestId('where').textContent).toBe('/agreement')
    expect(await screen.findByRole('heading', { name: 'Sign Your Agreement' })).toBeTruthy()
    // The signing screen no longer carries its own support link (2026-11-21); the shell's help link remains.
    const side = screen.getByRole('heading', { name: 'Sign Your Agreement' }).closest('aside')
    expect(within(side).queryByRole('link', { name: /Contact Support/ })).toBeNull()
  })

  it('keeps support open while the agreement awaits the signature, with the reference filled in', async () => {
    await renderAt('/support?topic=general&reference=AGR%2FTEST%2F1', 'agreement', [SENT])
    expect(screen.getByTestId('where').textContent).toBe('/support?topic=general&reference=AGR%2FTEST%2F1')
    expect(screen.getByDisplayValue('AGR/TEST/1')).toBeTruthy()
  })

  it('shows the agreement being prepared once onboarding is approved', async () => {
    await renderAt('/home', 'approved')
    expect(screen.getByTestId('where').textContent).toBe('/agreement')
    expect(screen.getByRole('heading', { name: 'Agreement Being Prepared' })).toBeTruthy()
    expect(api.listAgreements).not.toHaveBeenCalled()
  })

  it('shows a signed agreement read-only, sent to LAS, with its signed copy', async () => {
    await renderAt('/agreement', 'agreement_signed', [SIGNED])
    expect(await screen.findByRole('heading', { name: 'Agreement Signed' })).toBeTruthy()
    expect(screen.getByText('Sent to LAS')).toBeTruthy()
    expect(screen.getByRole('button', { name: /View Signed Copy/ })).toBeTruthy()
    expect(screen.getByRole('button', { name: /Download Signed Copy/ })).toBeTruthy()
    expect(screen.queryByRole('button', { name: /Sign Agreement/ })).toBeNull()
  })

  it('lists an active customer’s agreements, links a pending one to signing, and requests a renewal with a note', async () => {
    const OLD = { ...SIGNED, id: 'LASAGR-T0', reference: 'AGR/TEST/0', status: 'superseded' }
    api.getRenewal.mockResolvedValue({ agreement_id: SIGNED.id, reference: SIGNED.reference, end_date: '2027-11-18', renewal: { state: 'none' }, can_request: true, pending_agreement_id: null })
    api.requestRenewal.mockResolvedValue({ accepted: true })
    await renderAt('/agreements', 'active', [{ ...SENT, id: 'LASAGR-T2', reference: 'AGR/TEST/2' }, SIGNED, OLD])
    expect(screen.getByRole('link', { name: /Ready to Sign/ }).getAttribute('href')).toBe('/agreements/LASAGR-T2/sign')
    expect(screen.getByRole('region', { name: 'History' }).textContent).toContain('AGR/TEST/0')
    fireEvent.change(screen.getByLabelText(/Note/), { target: { value: 'Same terms please' } })
    await act(async () => { fireEvent.click(screen.getByRole('button', { name: /Request Renewal/ })) })
    expect(api.requestRenewal).toHaveBeenCalledWith({ note: 'Same terms please' })
    expect(screen.getByText('Your Renewal Request Was Sent.')).toBeTruthy()
  })
})
