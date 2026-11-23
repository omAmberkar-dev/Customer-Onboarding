// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { cleanup, render } from '@testing-library/react'
import useAutoRefresh, { AUTO_REFRESH_MS } from './useAutoRefresh'

/* The dashboard keeps its figures current without a push: a quiet refresh every AUTO_REFRESH_MS while the tab is in view, again
   when the customer returns to it, never piled up behind a slow answer, and never stopping on a failure. */
function Probe({ refresh }) {
  useAutoRefresh(refresh)
  return null
}
const visibility = (state) => {
  Object.defineProperty(document, 'visibilityState', { value: state, configurable: true })
  document.dispatchEvent(new Event('visibilitychange'))
}

beforeEach(() => { vi.useFakeTimers(); visibility('visible') })
afterEach(() => { cleanup(); vi.useRealTimers() })

describe('useAutoRefresh', () => {
  it('refreshes every interval while the tab is visible, and not while it is hidden', async () => {
    const refresh = vi.fn(async () => {})
    render(<Probe refresh={refresh} />)
    refresh.mockClear() // the tab-visible event above
    await vi.advanceTimersByTimeAsync(AUTO_REFRESH_MS)
    expect(refresh).toHaveBeenCalledTimes(1)
    await vi.advanceTimersByTimeAsync(AUTO_REFRESH_MS)
    expect(refresh).toHaveBeenCalledTimes(2)
    visibility('hidden')
    await vi.advanceTimersByTimeAsync(AUTO_REFRESH_MS * 3)
    expect(refresh).toHaveBeenCalledTimes(2)
  })

  it('refreshes straight away when the customer comes back to the tab', async () => {
    const refresh = vi.fn(async () => {})
    visibility('hidden')
    render(<Probe refresh={refresh} />)
    visibility('visible')
    await vi.advanceTimersByTimeAsync(0)
    expect(refresh).toHaveBeenCalledTimes(1)
  })

  it('skips a tick while the last refresh is still running', async () => {
    let finish
    const refresh = vi.fn(() => new Promise((resolve) => { finish = resolve }))
    render(<Probe refresh={refresh} />)
    await vi.advanceTimersByTimeAsync(AUTO_REFRESH_MS * 3)
    expect(refresh).toHaveBeenCalledTimes(1)
    finish()
    await vi.advanceTimersByTimeAsync(AUTO_REFRESH_MS)
    expect(refresh).toHaveBeenCalledTimes(2)
  })

  it('keeps going after a refresh fails, and stops when the screen goes', async () => {
    const refresh = vi.fn(async () => { throw new Error('LAS down') })
    const { unmount } = render(<Probe refresh={refresh} />)
    await vi.advanceTimersByTimeAsync(AUTO_REFRESH_MS * 2)
    expect(refresh).toHaveBeenCalledTimes(2)
    unmount()
    await vi.advanceTimersByTimeAsync(AUTO_REFRESH_MS * 2)
    expect(refresh).toHaveBeenCalledTimes(2)
  })
})
