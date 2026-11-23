// @vitest-environment jsdom
import { act, renderHook, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

vi.mock('../api/vendorApi', () => ({
  getVerificationServices: vi.fn(),
  verifyIdentity: vi.fn(),
}))

import { getVerificationServices, verifyIdentity } from '../api/vendorApi'
import useIdentityVerification from './useIdentityVerification'

const BASE = {
  pan: 'ABCDE1234F', gstin: '', aadhaar: '', msmeStatus: 'Not registered', udyamNumber: '', dateOfBirth: '',
  accountNumber: '', ifsc: '', accountHolderName: '',
}
const BANK = { accountNumber: '50200012345678', ifsc: 'HDFC0000123', accountHolderName: 'Tarang Capital Holdings Pvt Ltd' }

// Renders the hook with form values that tests can change, and waits for the server's list of verifiable services.
async function setup(initial, services = ['PAN', 'GSTIN', 'AADHAAR', 'UDYAM', 'BANK']) {
  getVerificationServices.mockResolvedValue(services)
  const hook = renderHook(({ values }) => useIdentityVerification(values), { initialProps: { values: { ...BASE, ...initial } } })
  await waitFor(() => expect(hook.result.current.available('BANK')).toBe(services.includes('BANK')))
  const change = (patch) => hook.rerender({ values: { ...BASE, ...initial, ...patch } })
  return { hook, change }
}

describe('bank account verification', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    verifyIdentity.mockResolvedValue({ verified: true, message: 'Bank account number verified.' })
  })

  it('never waits on a blank account number: the bank details are optional', async () => {
    const { hook } = await setup({})
    expect(hook.result.current.pending).toEqual(['PAN'])
    expect(hook.result.current.pendingOn(3)).toEqual([])
  })

  it('waits on an account number once one is entered, and only on the bank step', async () => {
    const { hook } = await setup(BANK)
    expect(hook.result.current.pending).toContain('BANK')
    expect(hook.result.current.pendingOn(3)).toEqual(['BANK'])
    expect(hook.result.current.pendingOn(1)).not.toContain('BANK')
  })

  it('does not wait on it while the server cannot verify bank accounts yet', async () => {
    const { hook } = await setup(BANK, ['PAN', 'GSTIN', 'AADHAAR'])
    expect(hook.result.current.pending).not.toContain('BANK')
  })

  it('sends the account number with the IFSC, holder name and PAN it is checked against', async () => {
    const { hook } = await setup(BANK)
    await act(async () => { await hook.result.current.verify('BANK') })
    expect(verifyIdentity).toHaveBeenCalledWith('BANK', '50200012345678', {
      pan: 'ABCDE1234F', gstin: '', ifsc: 'HDFC0000123', account_holder_name: 'Tarang Capital Holdings Pvt Ltd',
    })
    expect(hook.result.current.isVerified('BANK')).toBe(true)
    expect(hook.result.current.pendingOn(3)).toEqual([])
  })

  it.each([
    ['the IFSC', { ifsc: 'SBIN0001234' }],
    ['the account holder name', { accountHolderName: 'Someone Else' }],
    ['the account number', { accountNumber: '50200012345679' }],
  ])('drops the verification when %s changes', async (_label, patch) => {
    const { hook, change } = await setup(BANK)
    await act(async () => { await hook.result.current.verify('BANK') })
    expect(hook.result.current.isVerified('BANK')).toBe(true)
    change(patch)
    expect(hook.result.current.isVerified('BANK')).toBe(false)
  })

  it('shows why a refused account was refused, under the account number', async () => {
    verifyIdentity.mockResolvedValue({ verified: false, message: 'The IFSC does not match this bank account.' })
    const { hook } = await setup(BANK)
    await act(async () => { await hook.result.current.verify('BANK') })
    expect(hook.result.current.isVerified('BANK')).toBe(false)
    expect(hook.result.current.failure('BANK')).toBe('The IFSC does not match this bank account.')
  })

  it('does not send a badly shaped account number', async () => {
    const { hook } = await setup({ accountNumber: '123', ifsc: '', accountHolderName: '' })
    await act(async () => { await hook.result.current.verify('BANK') })
    expect(verifyIdentity).not.toHaveBeenCalled()
    expect(hook.result.current.failure('BANK')).toMatch(/valid Bank Account Number/)
  })
})
