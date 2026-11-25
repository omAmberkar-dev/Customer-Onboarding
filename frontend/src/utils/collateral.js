import { productLabelOf } from './productType'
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

// Status badge tones (components/common/StatusBadge.jsx).
const GREEN = 'success'
const BLUE = 'progress'
const AMBER = 'pending'
const RED = 'failed'
const GREY = 'expired'

// Pledge status of one security line.
const PLEDGE = { Pledged: GREEN, Pending: BLUE, Released: GREY }
export const pledgeTone = (status) => PLEDGE[status] || GREY

// Collateral health: OK green, Shortfall amber, Margin call red.
const HEALTH = { OK: GREEN, Shortfall: AMBER, 'Margin call': RED }
export const healthTone = (status) => HEALTH[status] || GREY

// Top-up / release requests use LAS's maker / checker statuses; Reversed is back with LAS's maker.
const REQUEST = {
  Pending: { text: 'Pending', tone: AMBER },
  Approved: { text: 'Approved', tone: GREEN },
  Rejected: { text: 'Rejected', tone: RED },
  Reversed: { text: 'Correction Required', tone: 'returned' },
}
export const requestStatus = (status) => REQUEST[status] || { text: status || 'Pending', tone: AMBER }

// The application's loan type: LAS sends a plain string or { code, label }.
// A legacy "LAS" code reads as Term Loan, as LAS's own product list has it (productLabelOf).
export const loanTypeText = (value) => {
  if (typeof value === 'string') return productLabelOf(value)
  if (value && typeof value === 'object') return productLabelOf({ code: value.code, label: value.label || value.code })
  return ''
}

// What the health strip shows: null while LAS couldn't read collateral (collateralAvailable false) or sent no summary.
export function collateralHealth(journey) {
  const summary = journey?.collateralSummary
  if (journey?.collateralAvailable === false || !summary || typeof summary !== 'object' || Array.isArray(summary)) return null
  return summary
}

// True once any collateral is pledged: LAS values pledged securities in the summary, and each sanction lists its lines with a pledge status.
export function hasPledgedCollateral(journey) {
  if (Number(collateralHealth(journey)?.totalValue) > 0) return true
  return (journey?.sanctions || []).some((s) => (s?.collateral || []).some((line) => String(line?.pledgeStatus || '').toLowerCase() === 'pledged'))
}
