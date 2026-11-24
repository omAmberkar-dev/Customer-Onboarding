// Time rule for the whole portal: instants are captured and stored in UTC, and shown in IST (Asia/Kolkata), always,
// whatever the viewer's own device zone is.
//
// The backend sends database timestamps in UTC without a zone ("2026-11-16 05:00:00" or "2026-11-16T05:00:00"); they
// are read as UTC here. Calendar days ("2026-11-16") are not instants: they are shown as that same day, never shifted.
export const DISPLAY_ZONE = 'Asia/Kolkata'

const DAY_ONLY = /^\d{4}-\d{2}-\d{2}$/

export function parseServerTime(value) {
  if (value === null || value === undefined || value === '') return null
  if (value instanceof Date) return Number.isNaN(value.getTime()) ? null : value
  const text = String(value).trim().replace(' ', 'T')
  if (DAY_ONLY.test(text)) {
    const day = new Date(`${text}T00:00:00Z`)
    return Number.isNaN(day.getTime()) ? null : day
  }
  const hasZone = /(Z|[+-]\d{2}:?\d{2})$/.test(text)
  const date = new Date(hasZone ? text : `${text}Z`)
  return Number.isNaN(date.getTime()) ? null : date
}

const isDayOnly = (value) => typeof value === 'string' && DAY_ONLY.test(value.trim())
// A calendar day keeps its own day (UTC midnight read in UTC); an instant is read in IST.
const zoneFor = (value) => (isDayOnly(value) ? 'UTC' : DISPLAY_ZONE)

const DATE = { day: '2-digit', month: 'short', year: 'numeric' }
const TIME = { hour: '2-digit', minute: '2-digit' }

export function formatServerDate(value, options = DATE) {
  const date = parseServerTime(value)
  return date ? date.toLocaleDateString('en-IN', { ...options, timeZone: zoneFor(value) }) : '—'
}

export function formatServerTime(value, options = TIME) {
  const date = parseServerTime(value)
  return date ? date.toLocaleTimeString('en-IN', { ...options, timeZone: DISPLAY_ZONE }) : '—'
}

export function formatServerDateTime(value, dateOptions = DATE, timeOptions = TIME) {
  const date = parseServerTime(value)
  if (!date) return '—'
  if (isDayOnly(value)) return formatServerDate(value, dateOptions)
  return `${formatServerDate(value, dateOptions)}, ${formatServerTime(value, timeOptions)}`
}
