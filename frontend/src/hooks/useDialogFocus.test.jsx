// @vitest-environment jsdom
import { useRef } from 'react'
import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import useDialogFocus from './useDialogFocus'

// The caller passes a fresh inline onClose on every render, as AppShell and VendorProfilePanel do.
function Dialog({ onClose, busy = false }) {
  const ref = useRef(null)
  useDialogFocus({ open: true, dialogRef: ref, onClose: () => onClose(), busy })
  return (
    <div ref={ref} role="dialog" tabIndex={-1}>
      <input aria-label="first" />
      <input aria-label="second" />
    </div>
  )
}

afterEach(cleanup)

describe('useDialogFocus', () => {
  it('moves focus in once, and a parent re-render does not take it away from the field being typed in', async () => {
    const { rerender } = render(<Dialog onClose={() => {}} />)
    await new Promise((resolve) => setTimeout(resolve, 5))
    expect(document.activeElement).toBe(screen.getByLabelText('first'))
    screen.getByLabelText('second').focus()
    rerender(<Dialog onClose={() => {}} />)
    rerender(<Dialog onClose={() => {}} />)
    await new Promise((resolve) => setTimeout(resolve, 5))
    expect(document.activeElement).toBe(screen.getByLabelText('second'))
  })

  it('Escape closes through the latest onClose, unless the dialog is busy', () => {
    const first = vi.fn()
    const second = vi.fn()
    const { rerender } = render(<Dialog onClose={first} />)
    rerender(<Dialog onClose={second} />)
    fireEvent.keyDown(document, { key: 'Escape' })
    expect(first).not.toHaveBeenCalled()
    expect(second).toHaveBeenCalledTimes(1)
    rerender(<Dialog onClose={second} busy />)
    fireEvent.keyDown(document, { key: 'Escape' })
    expect(second).toHaveBeenCalledTimes(1)
  })

  it('keeps Tab inside the dialog', () => {
    render(<Dialog onClose={() => {}} />)
    screen.getByLabelText('second').focus()
    fireEvent.keyDown(document, { key: 'Tab' })
    expect(document.activeElement).toBe(screen.getByLabelText('first'))
  })
})
