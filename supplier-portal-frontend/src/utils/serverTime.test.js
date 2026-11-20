import { describe, expect, it } from 'vitest'
import { formatServerDate, formatServerDateTime, formatServerTime, parseServerTime } from './serverTime'

// Instants are UTC in storage and IST on screen, whatever zone the test machine (or a customer's device) is in.
describe('serverTime', () => {
  it('reads a zone-less database timestamp as UTC', () => {
    expect(parseServerTime('2026-11-20 10:04:37').toISOString()).toBe('2026-11-20T10:04:37.000Z')
    expect(parseServerTime('2026-11-20T10:04:37').toISOString()).toBe('2026-11-20T10:04:37.000Z')
  })

  it('keeps an explicit zone as sent', () => {
    expect(parseServerTime('2026-11-20T15:34:37+05:30').toISOString()).toBe('2026-11-20T10:04:37.000Z')
    expect(parseServerTime('2026-11-20T10:04:37Z').toISOString()).toBe('2026-11-20T10:04:37.000Z')
  })

  it('shows an instant in IST', () => {
    expect(formatServerDateTime('2026-11-20 10:04:37')).toMatch(/^20 Nov 2026, 0?3:34\s?pm$/i)
    expect(formatServerTime('2026-11-20T10:04:37Z')).toMatch(/^0?3:34\s?pm$/i)
  })

  it('rolls the IST date over when UTC is late evening', () => {
    expect(formatServerDate('2026-11-20T19:00:00Z')).toBe('21 Nov 2026')
  })

  it('shows a calendar day as the same day, never shifted', () => {
    expect(formatServerDate('2026-11-20')).toBe('20 Nov 2026')
    expect(formatServerDateTime('2026-11-20')).toBe('20 Nov 2026')
  })

  it('shows a dash for nothing', () => {
    expect(formatServerDateTime('')).toBe('—')
    expect(formatServerDate(null)).toBe('—')
  })
})
