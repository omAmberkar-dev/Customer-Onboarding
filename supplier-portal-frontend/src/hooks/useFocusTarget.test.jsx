// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { act, cleanup, render } from '@testing-library/react'
import useFocusTarget, { FOCUS_MS } from './useFocusTarget'

/*
 * A notification opens its record, not just its page: once the screen is ready the element named is scrolled to and ringed for a few
 * seconds, once per target. An element that is not there (not this customer's record, or gone) does nothing at all.
 */
function Screen({ target, ready = true }) {
  useFocusTarget(target, ready)
  return (
    <ul>
      <li id="row-a">A</li>
      <li id="row-b">B</li>
    </ul>
  )
}

beforeEach(() => {
  vi.useFakeTimers()
  Element.prototype.scrollIntoView = vi.fn()
})
afterEach(() => { cleanup(); vi.useRealTimers() })

describe('useFocusTarget', () => {
  it('scrolls to the record and rings it, then lets go', () => {
    const { container } = render(<Screen target="row-b" />)
    const row = container.querySelector('#row-b')
    expect(row.scrollIntoView).toBeDefined()
    expect(Element.prototype.scrollIntoView).toHaveBeenCalledTimes(1)
    expect(row.className).toContain('outline-brand-600')
    expect(container.querySelector('#row-a').className).toBe('')
    act(() => { vi.advanceTimersByTime(FOCUS_MS + 1) })
    expect(row.className).not.toContain('outline-brand-600')
  })

  it('waits until the screen is ready, and does it once per target', () => {
    const { rerender } = render(<Screen target="row-a" ready={false} />)
    expect(Element.prototype.scrollIntoView).not.toHaveBeenCalled()
    rerender(<Screen target="row-a" ready />)
    expect(Element.prototype.scrollIntoView).toHaveBeenCalledTimes(1)
    rerender(<Screen target="row-a" ready />) // a refresh of the same screen leaves the page where it is
    expect(Element.prototype.scrollIntoView).toHaveBeenCalledTimes(1)
    rerender(<Screen target="row-b" ready />)
    expect(Element.prototype.scrollIntoView).toHaveBeenCalledTimes(2)
  })

  it('does nothing for a record that is not on the screen, or for no target', () => {
    const { container, rerender } = render(<Screen target="row-of-another-customer" />)
    expect(Element.prototype.scrollIntoView).not.toHaveBeenCalled()
    rerender(<Screen target="" />)
    rerender(<Screen target={undefined} />)
    expect(Element.prototype.scrollIntoView).not.toHaveBeenCalled()
    expect(container.querySelectorAll('[class*="outline"]')).toHaveLength(0)
  })
})
