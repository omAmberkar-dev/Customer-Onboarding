// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import SigningWizard from './SigningWizard'
import { displayedStep, loadProof, saveProof } from './signingState'
import { signingMessage } from './signingErrors'
import * as api from '../../api/vendorApi'

/*
 * The signing wizard's state machine: the step on screen is derived from the requested step and the OTP proof; a lapsed
 * proof shows Verify again without losing the signature; invalid_otp shows the attempts left and clears the code;
 * otp_required resets the proof; agreement_already_signed after Sign counts as success. pdf.js and the signature canvas
 * cannot run in jsdom, so the PDF document and the signature input are stand-ins. Isolated test data only.
 */
vi.mock('../../api/vendorApi', () => ({
  sendSigningOtp: vi.fn(),
  verifySigningOtp: vi.fn(),
  previewSignedAgreement: vi.fn(),
  signAgreement: vi.fn(),
  savePdf: vi.fn(),
  fetchAgreementDocumentUrl: vi.fn(async () => 'blob:issued'),
  downloadAgreementDocument: vi.fn(),
}))
vi.mock('./PdfDocument', () => ({ default: ({ title }) => <p>PDF {title}</p> }))
vi.mock('./SignatureInput', () => ({
  default: ({ onChange }) => <button type="button" onClick={() => onChange({ method: 'draw', dataUrl: 'data:image/png;base64,AAAA' })}>Stand-in Signature</button>,
}))

const AGREEMENT = {
  id: 'LASAGR-T1', version: 1, reference: 'AGR/TEST/1', status: 'sent', issued_at: '2026-11-18T10:00:00Z',
  document: { filename: 'test.pdf' }, can_sign: true, signed: null,
  signing: {
    method: 'esign', available: true, reason: null, signatory: { name: 'Test Signer', designation: 'Director', mobile_masked: '+91 ******1234' },
    signature_methods: ['draw', 'type', 'upload'], otp: { length: 6, expires_in_seconds: 600, resend_after_seconds: 60, max_attempts: 5 },
  },
}

const failure = (code, body = {}) => Object.assign(new Error(code), { code, body: { code, ...body } })

let t
const clock = () => t
function renderWizard(props = {}) {
  const handlers = { onSigned: vi.fn(), onStale: vi.fn() }
  render(<SigningWizard agreement={AGREEMENT} clock={clock} {...handlers} {...props} />)
  return handlers
}

beforeEach(() => {
  t = 1_000_000
  URL.createObjectURL = vi.fn(() => 'blob:preview')
  URL.revokeObjectURL = vi.fn()
})
afterEach(() => { cleanup(); sessionStorage.clear(); vi.clearAllMocks(); vi.useRealTimers() })

describe('signing state', () => {
  it('derives the step: Sign without a valid proof is Verify', () => {
    expect(displayedStep('review', null, 0)).toBe('review')
    expect(displayedStep('sign', { token: 'p', expiresAt: 100 }, 50)).toBe('sign')
    expect(displayedStep('sign', { token: 'p', expiresAt: 100 }, 100)).toBe('verify')
    expect(displayedStep('sign', null, 0)).toBe('verify')
  })

  it('keeps the proof per agreement in sessionStorage while it is valid', () => {
    saveProof('A', { token: 'p', expiresAt: 500 })
    expect(loadProof('A', 100)).toEqual({ token: 'p', expiresAt: 500 })
    expect(loadProof('B', 100)).toBeNull()
    expect(loadProof('A', 600)).toBeNull()
    expect(sessionStorage.getItem('agreement-signing-proof:A')).toBeNull()
  })

  it('has a message for every code, with the attempts left', () => {
    expect(signingMessage(failure('invalid_otp', { attempts_remaining: 2 }))).toBe('That code is not correct. 2 attempts left.')
    expect(signingMessage(failure('otp_resend_wait', { retry_after_seconds: 30 }))).toMatch(/30 seconds/)
    expect(signingMessage(new Error('Plain'))).toBe('Plain')
  })
})

describe('SigningWizard', () => {
  it('goes Review -> Verify -> Sign, clearing a wrong code, then signs with the proof', async () => {
    api.sendSigningOtp.mockResolvedValue({ sent_to: '+91 ******1234', expires_in_seconds: 600, resend_after_seconds: 60, attempts_allowed: 5, otp_token: 'otp-1' })
    api.verifySigningOtp
      .mockRejectedValueOnce(failure('invalid_otp', { attempts_remaining: 4 }))
      .mockResolvedValueOnce({ verified: true, valid_for_seconds: 900, proof_token: 'proof-1' })
    api.signAgreement.mockResolvedValue({ ...AGREEMENT, status: 'signed' })
    const { onSigned } = renderWizard()

    expect(screen.getByRole('region', { name: 'Signatory' }).textContent).toContain('Test Signer')
    expect(await screen.findByText('PDF AGR/TEST/1')).toBeTruthy()
    fireEvent.click(screen.getByRole('button', { name: /Continue to Verify/ }))
    await act(async () => { fireEvent.click(screen.getByRole('button', { name: /Send Code/ })) })
    expect(screen.getByRole('status').textContent).toMatch(/Code sent to \+91 \*+1234\. It expires in 10:00/)
    expect(screen.getByRole('button', { name: /Resend Code in 1:00/ }).disabled).toBe(true)

    const input = screen.getByLabelText('Verification Code')
    fireEvent.change(input, { target: { value: '111111' } })
    await act(async () => { fireEvent.click(screen.getByRole('button', { name: /Verify Code/ })) })
    expect(screen.getByRole('alert').textContent).toBe('That code is not correct. 4 attempts left.')
    expect(input.value).toBe('')
    await waitFor(() => expect(document.activeElement).toBe(input))

    fireEvent.change(input, { target: { value: '123456' } })
    await act(async () => { fireEvent.click(screen.getByRole('button', { name: /Verify Code/ })) })
    expect(api.verifySigningOtp).toHaveBeenLastCalledWith('LASAGR-T1', { otp: '123456', otpToken: 'otp-1' })
    expect(JSON.parse(sessionStorage.getItem('agreement-signing-proof:LASAGR-T1'))).toEqual({ token: 'proof-1', expiresAt: t + 900000 })

    const signArea = screen.getByRole('region', { name: 'Sign' })
    const signButton = within(signArea).getByRole('button', { name: /Sign Agreement/ })
    expect(signButton.disabled).toBe(true)
    fireEvent.click(within(signArea).getByRole('button', { name: 'Stand-in Signature' }))
    fireEvent.click(within(signArea).getByRole('checkbox'))
    await act(async () => { fireEvent.click(signButton) })
    expect(api.signAgreement).toHaveBeenCalledWith('LASAGR-T1', { signature: 'data:image/png;base64,AAAA', method: 'draw', proofToken: 'proof-1' })
    expect(onSigned).toHaveBeenCalledWith(expect.objectContaining({ status: 'signed' }))
    expect(sessionStorage.getItem('agreement-signing-proof:LASAGR-T1')).toBeNull()
  })

  it('resumes at Sign after a refresh, and shows Verify again once the proof lapses, keeping the signature', async () => {
    vi.useFakeTimers({ toFake: ['setInterval', 'clearInterval'] })
    saveProof(AGREEMENT.id, { token: 'proof-1', expiresAt: t + 5000 })
    renderWizard()
    expect(screen.getByRole('region', { name: 'Sign' })).toBeTruthy()
    fireEvent.click(screen.getByRole('button', { name: 'Stand-in Signature' }))

    t += 6000
    act(() => { vi.advanceTimersByTime(1000) })
    expect(screen.queryByRole('region', { name: 'Sign' })).toBeNull()
    expect(screen.getByRole('region', { name: 'Verify' })).toBeTruthy()
    expect(screen.getByText(/Your Verification Has Expired/)).toBeTruthy()
    expect(sessionStorage.getItem('agreement-signing-proof:LASAGR-T1')).toBeNull()

    // Verifying again returns to Sign with the same signature still chosen.
    api.sendSigningOtp.mockResolvedValue({ sent_to: 'x', expires_in_seconds: 600, resend_after_seconds: 60, otp_token: 'otp-2' })
    api.verifySigningOtp.mockResolvedValue({ verified: true, valid_for_seconds: 900, proof_token: 'proof-2' })
    await act(async () => { fireEvent.click(screen.getByRole('button', { name: /Send Code/ })) })
    fireEvent.change(screen.getByLabelText('Verification Code'), { target: { value: '123456' } })
    await act(async () => { fireEvent.click(screen.getByRole('button', { name: /Verify Code/ })) })
    const signArea = screen.getByRole('region', { name: 'Sign' })
    fireEvent.click(within(signArea).getByRole('checkbox'))
    expect(within(signArea).getByRole('button', { name: /Sign Agreement/ }).disabled).toBe(false)
  })

  it('treats agreement_already_signed after Sign as success', async () => {
    saveProof(AGREEMENT.id, { token: 'proof-1', expiresAt: t + 60000 })
    api.signAgreement.mockRejectedValue(failure('agreement_already_signed'))
    const { onSigned, onStale } = renderWizard()
    fireEvent.click(screen.getByRole('button', { name: 'Stand-in Signature' }))
    fireEvent.click(screen.getByRole('checkbox'))
    await act(async () => { fireEvent.click(screen.getByRole('button', { name: /Sign Agreement/ })) })
    expect(onSigned).toHaveBeenCalledWith(null)
    expect(onStale).not.toHaveBeenCalled()
  })

  it('resets the proof on otp_required and reloads on agreement_superseded', async () => {
    saveProof(AGREEMENT.id, { token: 'proof-1', expiresAt: t + 60000 })
    api.signAgreement.mockRejectedValueOnce(failure('otp_required'))
    const { onStale } = renderWizard()
    fireEvent.click(screen.getByRole('button', { name: 'Stand-in Signature' }))
    fireEvent.click(screen.getByRole('checkbox'))
    await act(async () => { fireEvent.click(screen.getByRole('button', { name: /Sign Agreement/ })) })
    expect(screen.getByRole('region', { name: 'Verify' })).toBeTruthy()
    expect(screen.getByText(/verify your mobile number again/)).toBeTruthy()
    expect(sessionStorage.getItem('agreement-signing-proof:LASAGR-T1')).toBeNull()

    api.sendSigningOtp.mockRejectedValue(failure('agreement_superseded'))
    await act(async () => { fireEvent.click(screen.getByRole('button', { name: /Send Code/ })) })
    expect(onStale).toHaveBeenCalled()
  })

  it('cannot start when the signatory mobile is missing', () => {
    renderWizard({ agreement: { ...AGREEMENT, can_sign: false, signing: { ...AGREEMENT.signing, available: false, reason: 'signatory_mobile_missing' } } })
    expect(screen.getByText(/no mobile number for the signatory/)).toBeTruthy()
    expect(screen.getByRole('button', { name: /Continue to Verify/ }).disabled).toBe(true)
  })
})
