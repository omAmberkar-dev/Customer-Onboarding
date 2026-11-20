// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest'
import { act, cleanup, fireEvent, render, screen, within } from '@testing-library/react'
import * as api from '../../api/vendorApi'
import { ClosureDialog, ClosureStrip } from './SanctionClosure'
import { closureOf } from '../../utils/closures'

// Sanction closure: the customer asks, LAS's maker and checker decide. Test data in the shape of the portal's closure API.
vi.mock('../../api/vendorApi', () => ({ requestClosure: vi.fn() }))

const SANCTION = { id: '9990-10000255', sanctionNo: '100134', requestNo: '10000255' }
const OPEN = { id: 'CL-1', sanctionId: '9990-10000255', sanctionNo: '100134', status: '01', statusText: 'Pending Approval', requestedOn: '2026-11-20T10:00:00', remark: '' }

afterEach(() => { cleanup(); vi.clearAllMocks() })

describe('closureOf', () => {
  it('offers closing only when LAS says the sanction can be closed and no request is open', () => {
    const options = [{ id: SANCTION.id, sanctionNo: '100134', canClose: true, reason: null }]
    expect(closureOf(SANCTION, { options, closures: [] })).toMatchObject({ canClose: true, request: null })
    expect(closureOf(SANCTION, { options, closures: [OPEN] })).toMatchObject({ canClose: false, request: OPEN })
    expect(closureOf(SANCTION, { options, closures: [{ ...OPEN, status: '05' }] }).canClose).toBe(false) // already closed (LAS's 05 Completed)
    expect(closureOf(SANCTION, { options, closures: [{ ...OPEN, status: '03' }] }).canClose).toBe(true) // rejected (03): may ask again
    expect(closureOf(SANCTION, { options, closures: [{ ...OPEN, status: '04' }] }).canClose).toBe(false) // pushed back to LAS's maker: still open
  })

  it('offers nothing without LAS’s answer or when LAS says no, and keeps LAS’s reason', () => {
    expect(closureOf(SANCTION, { options: null, closures: [] }).canClose).toBe(false)
    const no = [{ id: SANCTION.id, canClose: false, reason: 'Dues are outstanding.' }]
    expect(closureOf(SANCTION, { options: no, closures: [] })).toMatchObject({ canClose: false, reason: 'Dues are outstanding.' })
  })

  it('matches a sanction by its number when the ids differ, ignoring leading zeros', () => {
    const options = [{ id: 'other', sanctionNo: '0000100134', canClose: true }]
    expect(closureOf(SANCTION, { options, closures: [] }).canClose).toBe(true)
  })

  it('takes the newest request for a sanction', () => {
    const older = { ...OPEN, id: 'CL-0', status: '03', requestedOn: '2026-11-01T10:00:00' }
    expect(closureOf(SANCTION, { options: [], closures: [older, OPEN] }).request.id).toBe('CL-1')
  })
})

describe('ClosureStrip', () => {
  it('shows a Close sanction button when closing is allowed, and nothing when there is nothing to say', () => {
    const onRequest = vi.fn()
    const { rerender, container } = render(<ClosureStrip sanction={SANCTION} closure={{ canClose: true, request: null, reason: '' }} onRequest={onRequest} />)
    fireEvent.click(screen.getByRole('button', { name: /Close sanction/ }))
    expect(onRequest).toHaveBeenCalledWith(SANCTION)
    rerender(<ClosureStrip sanction={SANCTION} closure={{ canClose: false, request: null, reason: 'Dues are outstanding.' }} onRequest={onRequest} />)
    expect(container.textContent).toBe('')
  })

  it('shows the status of an open request instead of a button', () => {
    render(<ClosureStrip sanction={SANCTION} closure={{ canClose: false, request: OPEN, reason: '' }} onRequest={vi.fn()} />)
    expect(screen.getByText('Closure Pending Approval')).toBeTruthy()
    expect(screen.queryByRole('button')).toBeNull()
  })

  it('shows a rejected request’s remark and lets the customer ask again', () => {
    render(<ClosureStrip sanction={SANCTION} closure={{ canClose: true, request: { ...OPEN, status: '03', remark: 'Open drawdown found.' }, reason: '' }} onRequest={vi.fn()} />)
    expect(screen.getByText('Closure Not Approved')).toBeTruthy()
    expect(screen.getByText('Open drawdown found.')).toBeTruthy()
    expect(screen.getByRole('button', { name: /Request closure again/ })).toBeTruthy()
  })
})

describe('ClosureDialog', () => {
  const open = (props = {}) => render(<ClosureDialog sanction={SANCTION} onClose={vi.fn()} onDone={vi.fn()} {...props} />)
  const dialog = () => screen.getByRole('dialog')

  it('asks for a reason before it sends anything', async () => {
    open()
    await act(async () => { fireEvent.click(within(dialog()).getByRole('button', { name: 'Request closure' })) })
    expect(api.requestClosure).not.toHaveBeenCalled()
    expect(within(dialog()).getByRole('alert').textContent).toContain('why you want to close')
  })

  it('sends the sanction and the reason to LAS, then reports the new request', async () => {
    api.requestClosure.mockResolvedValue({ closure: OPEN })
    const onDone = vi.fn()
    open({ onDone })
    fireEvent.change(within(dialog()).getByLabelText(/Reason for closing/), { target: { value: '  Loan repaid in full  ' } })
    await act(async () => { fireEvent.click(within(dialog()).getByRole('button', { name: 'Request closure' })) })
    expect(api.requestClosure).toHaveBeenCalledWith({ sanctionId: '9990-10000255', sanctionNo: '100134', remarks: 'Loan repaid in full' })
    expect(onDone).toHaveBeenCalledWith(OPEN)
  })

  it('shows LAS’s own words when it refuses, and stays open to try again', async () => {
    api.requestClosure.mockRejectedValue(Object.assign(new Error('This sanction has dues outstanding in SAP.'), { status: 409 }))
    const onDone = vi.fn()
    open({ onDone })
    fireEvent.change(within(dialog()).getByLabelText(/Reason for closing/), { target: { value: 'Repaid' } })
    await act(async () => { fireEvent.click(within(dialog()).getByRole('button', { name: 'Request closure' })) })
    expect(within(dialog()).getByRole('alert').textContent).toBe('This sanction has dues outstanding in SAP.')
    expect(onDone).not.toHaveBeenCalled()
    expect(within(dialog()).getByRole('button', { name: 'Request closure' }).disabled).toBe(false)
  })

  it('closes on Cancel and on Escape', () => {
    const onClose = vi.fn()
    open({ onClose })
    fireEvent.click(within(dialog()).getByRole('button', { name: 'Cancel' }))
    fireEvent.keyDown(document, { key: 'Escape' })
    expect(onClose).toHaveBeenCalledTimes(2)
  })
})
