// The backend sends database timestamps in UTC without a zone ("2026-11-16 05:00:00" or "2026-11-16T05:00:00"); they are
// read as UTC and shown in the viewer's own local time (as UpdateRequestsPage does).
export function parseServerTime(value) {
  if (!value) return null
  const text = String(value).trim().replace(' ', 'T')
  if (/^\d{4}-\d{2}-\d{2}$/.test(text)) {
    const day = new Date(`${text}T00:00:00`)
    return Number.isNaN(day.getTime()) ? null : day
  }
  const hasZone = /(Z|[+-]\d{2}:?\d{2})$/.test(text)
  const date = new Date(hasZone ? text : `${text}Z`)
  return Number.isNaN(date.getTime()) ? null : date
}

export function formatServerDate(value) {
  const date = parseServerTime(value)
  return date ? date.toLocaleDateString('en-IN', { day: '2-digit', month: 'short', year: 'numeric' }) : '—'
}

export function formatServerDateTime(value) {
  const date = parseServerTime(value)
  if (!date) return '—'
  if (/^\d{4}-\d{2}-\d{2}$/.test(String(value).trim())) return formatServerDate(value)
  return `${date.toLocaleDateString('en-IN', { day: '2-digit', month: 'short', year: 'numeric' })}, ${date.toLocaleTimeString('en-IN', { hour: '2-digit', minute: '2-digit' })}`
}
