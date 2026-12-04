// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest'
import { act, cleanup, fireEvent, render, screen } from '@testing-library/react'
import SessionActiveNotice from './SessionActiveNotice'
import * as api from '../../api/vendorApi'

vi.mock('../../api/vendorApi', () => ({ sendSessionTakeoverCode: vi.fn(), confirmSessionTakeover: vi.fn() }))

const INFO = { error: 'Another session is already signed in to this account.', device: { kind: 'Mobile', os: 'Android', browser: 'Chrome' }, since: 1764500000, can_sign_out_other: true, phone_hint: '+91•••••••210' }
// The sign-in page draws the verify button from onCodeStep (it is not inside the notice), so the tests read it from there.
const show = (info = INFO, onSignedIn = vi.fn(), onCodeStep = vi.fn()) => { render(<SessionActiveNotice info={info} email="a@x.test" password="pw" onSignedIn={onSignedIn} onCodeStep={onCodeStep} />); return onSignedIn }
const click = async (el) => { await act(async () => { fireEvent.click(el) }) }

afterEach(() => { cleanup(); vi.clearAllMocks() })

describe('Another session is already signed in', () => {
  it('names the device holding the account, on screen and on hover', () => {
    show()
    expect(screen.getByRole('alert').getAttribute('title')).toMatch(/Mobile · Android · Chrome/)
    expect(screen.getByText(/Mobile · Android · Chrome/)).toBeTruthy()
  })

  it('signs the other device out only after a WhatsApp code, then signs this one in', async () => {
    api.sendSessionTakeoverCode.mockResolvedValue({ verification_id: 'v1', phone_hint: '+91•••••••210', resend_after_seconds: 60 })
    api.confirmSessionTakeover.mockResolvedValue({ vendor_id: 'CR1', token: 't' })
    const onCodeStep = vi.fn()
    const onSignedIn = show(INFO, vi.fn(), onCodeStep)
    await click(screen.getByRole('button', { name: 'Sign Out the Other Device' }))
    expect(api.sendSessionTakeoverCode).toHaveBeenCalledWith('a@x.test', 'pw')
    await act(async () => { fireEvent.change(screen.getByLabelText('WhatsApp code'), { target: { value: '123456' } }) })
    const takeover = onCodeStep.mock.calls.at(-1)[0]
    expect(takeover.ready).toBe(true)
    await act(async () => { await takeover.verify() })
    expect(api.confirmSessionTakeover).toHaveBeenCalledWith('a@x.test', 'pw', 'v1', '123456')
    expect(onSignedIn).toHaveBeenCalledWith({ vendor_id: 'CR1', token: 't' })
  })

  it('says one attempt is left after the first code', async () => {
    api.sendSessionTakeoverCode.mockResolvedValue({ verification_id: 'v1', resend_after_seconds: 60, attempts_left: 1 })
    show()
    await click(screen.getByRole('button', { name: 'Sign Out the Other Device' }))
    expect(screen.getByText('Only one attempt left.')).toBeTruthy()
  })

  it('stops offering a new code once both attempts are used', async () => {
    api.sendSessionTakeoverCode.mockResolvedValue({ verification_id: 'v2', resend_after_seconds: 60, attempts_left: 0 })
    show()
    await click(screen.getByRole('button', { name: 'Sign Out the Other Device' }))
    expect(screen.queryByText('Only one attempt left.')).toBeNull()
    expect(screen.getByRole('button', { name: /^Send Again/ }).disabled).toBe(true)
  })

  it('offers no sign-out when the account has no mobile to send a code to', () => {
    show({ ...INFO, can_sign_out_other: false })
    expect(screen.queryByRole('button', { name: 'Sign Out the Other Device' })).toBeNull()
  })
})
