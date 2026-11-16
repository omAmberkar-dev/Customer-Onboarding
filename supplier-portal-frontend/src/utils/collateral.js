// Collateral as LAS sends it (2026-11-16): the securities behind each sanction (journey.sanctions[i].collateral), the
// customer's collateral health (journey.collateralSummary / collateralAvailable), top-up and release requests
// (journey.collateralRequests), and the lines the LAS maker sets on a loan application (application.lasCollateral).
// Older LAS builds send none of these keys: everything here treats a missing or odd value as empty, never throws.

export const lines = (value) => (Array.isArray(value) ? value.filter((line) => line && typeof line === 'object') : [])

export const formatQuantity = (value) => {
  const n = Number(value)
  return value === null || value === undefined || value === '' || Number.isNaN(n) ? '—' : n.toLocaleString('en-IN', { maximumFractionDigits: 4 })
}

export const formatPct = (value) => {
  const n = Number(value)
  return value === null || value === undefined || value === '' || Number.isNaN(n) ? '—' : `${n.toLocaleString('en-IN', { maximumFractionDigits: 2 })}%`
}

const GREEN = 'border-emerald-200 bg-emerald-50 text-emerald-800'
const BLUE = 'border-brand-100 bg-brand-50 text-brand-700'
const AMBER = 'border-amber-200 bg-amber-50 text-amber-800'
const RED = 'border-red-200 bg-red-50 text-red-700'
const GREY = 'border-slate-200 bg-slate-100 text-slate-600'

// Pledge status of one security line.
const PLEDGE = { Pledged: GREEN, Pending: BLUE, Released: GREY }
export const pledgeTone = (status) => PLEDGE[status] || GREY

// Collateral health: OK green, Shortfall amber, Margin call red.
const HEALTH = { OK: GREEN, Shortfall: AMBER, 'Margin call': RED }
export const healthTone = (status) => HEALTH[status] || GREY

// Top-up / release requests use LAS's maker / checker statuses; Reversed is back with LAS's maker.
const REQUEST = {
  Pending: { text: 'Pending', tone: BLUE },
  Approved: { text: 'Approved', tone: GREEN },
  Rejected: { text: 'Rejected', tone: RED },
  Reversed: { text: 'Correction Required', tone: AMBER },
}
export const requestStatus = (status) => REQUEST[status] || { text: status || 'Pending', tone: BLUE }

// The application's loan type: LAS sends a plain string or { code, label }.
export const loanTypeText = (value) => {
  if (typeof value === 'string') return value.trim()
  if (value && typeof value === 'object') return String(value.label || value.code || '').trim()
  return ''
}

// What the health strip shows: null while LAS couldn't read collateral (collateralAvailable false) or sent no summary.
export function collateralHealth(journey) {
  const summary = journey?.collateralSummary
  if (journey?.collateralAvailable === false || !summary || typeof summary !== 'object' || Array.isArray(summary)) return null
  return summary
}
