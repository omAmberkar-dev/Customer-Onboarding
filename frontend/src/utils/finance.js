import { formatMoney as baseFormatMoney } from './loans'
// Money with LAS: how the finance LAS sends (GET /vendors/me/finance, LAS customer-finance.mjs) reads on the screens.
// Every amount is LAS's; nothing here adds up a figure the summary does not already carry, except the per-row filters.
import { useCallback, useEffect, useState } from 'react'
import { getMyFinance } from '../api/vendorApi'
import useLiveRefresh from '../hooks/useLiveRefresh'

export { formatLoanDate as formatDate, formatMoney } from './loans'

// Chart colours, validated for the white surface (dataviz validate_palette: blue/orange and blue/aqua pass; aqua is
// under 3:1, so its values are always written next to it). Text never takes a series colour.
export const CHART_COLORS = { inflow: '#1769e8', outflow: '#eb6834', utilised: '#1769e8', available: '#1baf7a', track: '#edf2f7', grid: '#edf0f4' }

// ₹ in lakh / crore for chart axes and tight tiles, e.g. ₹12.5 L, ₹3.2 Cr. Tooltips and tables use the full figure.
export const compactMoney = (value) => {
  const n = Number(value)
  if (value === null || value === undefined || Number.isNaN(n)) return '—'
  const abs = Math.abs(n)
  const sign = n < 0 ? '−' : ''
  if (abs >= 1e7) return `${sign}₹${(abs / 1e7).toFixed(abs >= 1e9 ? 0 : 2).replace(/\.?0+$/, '')} Cr`
  if (abs >= 1e5) return `${sign}₹${(abs / 1e5).toFixed(2).replace(/\.?0+$/, '')} L`
  return `${sign}₹${abs.toLocaleString('en-IN', { maximumFractionDigits: 0 })}`
}

export const monthLabel = (ym) => {
  const d = /^\d{4}-\d{2}$/.test(ym || '') ? new Date(`${ym}-01T00:00:00`) : null
  return d ? d.toLocaleDateString('en-IN', { month: 'short', year: '2-digit' }) : ym || '—'
}

// The words for LAS's codes, as the statements use them too (customer_finance.py LABELS).
export const LABELS = {
  disbursement: 'Loan Disbursement', principal_repayment: 'Principal Repayment', interest_payment: 'Interest Payment',
  fee_payment: 'Fees and Charges', payment: 'Payment', reversal: 'Reversal', interest_charge: 'Interest Charged', fee_charge: 'Fees and GST Charged',
  posted: 'Posted', scheduled: 'Scheduled', pending: 'Pending Verification', rejected: 'Not Accepted', cancelled: 'Cancelled',
  confirmed: 'Confirmed', allocated: 'Applied to Dues',
  principal: 'Principal', interest: 'Interest', fee: 'Fees and Charges', tax: 'GST',
  paid: 'Paid', overdue: 'Overdue', due: 'Due', partially_paid: 'Partially Paid', upcoming: 'Upcoming',
  submitted: 'Submitted', pending_approval: 'Pending Approval', approved: 'Approved', disbursed: 'Disbursed',
  active: 'Active', expired: 'Expired',
  unallocated: 'Unallocated', partially_allocated: 'Partially Allocated', issued: 'Issued',
}
export const label = (code) => LABELS[code] || code || '—'

// A receipt's allocation state (LAS allocationStatus) has its own words: there "allocated" means fully allocated.
export const ALLOCATION_LABELS = {
  pending_approval: 'Pending Approval', unallocated: 'Unallocated', partially_allocated: 'Partially Allocated', allocated: 'Allocated',
  rejected: 'Not Accepted', cancelled: 'Cancelled',
}

// Status pill colours: green done, blue in progress, amber needs attention soon, red overdue/refused, grey otherwise.
const TONE = {
  posted: 'green', confirmed: 'green', allocated: 'green', paid: 'green', disbursed: 'green', approved: 'green', active: 'green',
  scheduled: 'blue', issued: 'blue', pending: 'blue', pending_approval: 'blue', submitted: 'blue', upcoming: 'blue', partially_paid: 'blue',
  partially_allocated: 'blue', interest_charge: 'grey', fee_charge: 'grey',
  due: 'amber', unallocated: 'amber', maker: 'amber', checker: 'blue',
  overdue: 'red', rejected: 'red',
  cancelled: 'grey', expired: 'grey',
}
export const toneOf = (code) => TONE[code] || 'grey'

// The status badge's tone for each code (components/common/StatusBadge.jsx): what the state means, not just its colour.
const BADGE = {
  posted: 'success', confirmed: 'success', allocated: 'success', paid: 'success', disbursed: 'success', approved: 'success', active: 'success',
  scheduled: 'progress', issued: 'progress', upcoming: 'progress', partially_paid: 'progress', partially_allocated: 'progress',
  pending: 'pending', pending_approval: 'pending', due: 'pending', unallocated: 'pending',
  submitted: 'submitted', maker: 'review', checker: 'review',
  overdue: 'failed', rejected: 'failed', cancelled: 'expired', expired: 'expired',
}
export const badgeOf = (code) => BADGE[code] || 'neutral'

// The filters every money table shares, the same rules the statement uses on the server (customer_finance.filtered):
// a date range on the row's own date, and exact matches on disbursement, type and status; `search` matches text.
export function filterRows(rows, { from = '', to = '', disbursement = '', type = '', status = '', search = '' } = {}, { dateField, typeField, searchFields = [] }) {
  const needle = search.trim().toLowerCase()
  return (rows || []).filter((row) => {
    const on = String(row[dateField] || '')
    if ((from && on < from) || (to && on > to)) return false
    if (disbursement && String(row.disbursementNo || '') !== disbursement) return false
    if (type && typeField && row[typeField] !== type) return false
    if (status && row.status !== status) return false
    if (needle && !searchFields.some((f) => [String(row[f] ?? ''), label(row[f])].some((text) => text.toLowerCase().includes(needle)))) return false
    return true
  })
}

// The distinct disbursement numbers in some rows, for the filter.
export const disbursementsOf = (rows) => [...new Set((rows || []).map((r) => r.disbursementNo).filter(Boolean))].sort()

// One shared request for every money screen in a visit: opening the next page reuses it for a minute.
const CACHE_MS = 60_000
let cached = null // { at, promise }
export function loadFinance({ fresh = false } = {}) {
  if (fresh || !cached || Date.now() - cached.at > CACHE_MS) {
    const promise = getMyFinance()
    cached = { at: Date.now(), promise }
    promise.catch(() => { if (cached?.promise === promise) cached = null })
  }
  return cached.promise
}
export const clearFinanceCache = () => { cached = null }

// { data, error, loading, reload } for a screen.
export function useFinance() {
  const [state, setState] = useState({ data: null, error: '', loading: true })
  const run = useCallback((fresh) => {
    setState((s) => ({ ...s, loading: true, error: '' }))
    loadFinance({ fresh })
      .then((data) => setState({ data, error: '', loading: false }))
      .catch((err) => setState({ data: null, error: err.message || 'Unable to Load Your Loan Figures.', loading: false }))
  }, [])
  useEffect(() => { run(false) }, [run])
  // Fetches the new position quietly, keeping what is on screen until it arrives (a failed quiet fetch leaves it as it is).
  // Returns the promise, so a timed refresh (hooks/useAutoRefresh.js) can wait for it.
  const quiet = useCallback(() => loadFinance({ fresh: true }).then((data) => setState({ data, error: '', loading: false })).catch(() => {}), [])
  // LAS pushed something for this customer (a receipt decided, money allocated, an invoice issued).
  useLiveRefresh(quiet)
  return { ...state, reload: () => run(true), quiet }
}

// The schedule as instalments: one row per disbursement and due date, its principal, interest and charges (fees and
// GST) side by side, and the status the customer most needs to see (overdue, due, partially paid, upcoming, paid).
const RANK = ['overdue', 'due', 'partially_paid', 'upcoming', 'paid']
const cents = (v) => Math.round((Number(v) || 0) * 100)
export function instalmentsOf(schedule) {
  const groups = new Map()
  for (const line of schedule || []) {
    const key = `${line.disbursementNo}|${line.dueDate}`
    const g = groups.get(key) || { id: key, disbursementNo: line.disbursementNo, sanctionNo: line.sanctionNo, instalment: line.instalment, dueDate: line.dueDate, currency: line.currency || 'INR', principal: 0, interest: 0, charges: 0, total: 0, paid: 0, outstanding: 0, statuses: [], lines: [] }
    const part = line.kind === 'principal' ? 'principal' : line.kind === 'interest' ? 'interest' : 'charges'
    g[part] += cents(line.amount)
    g.total += cents(line.amount)
    g.paid += cents(line.paid)
    g.outstanding += cents(line.outstanding)
    g.statuses.push(line.status)
    g.lines.push(line)
    groups.set(key, g)
  }
  return [...groups.values()].map(({ statuses, ...g }) => {
    let status = RANK.find((r) => statuses.includes(r)) || 'upcoming'
    // Some of it paid, the rest not yet due: partially paid, whatever each line says.
    if (status === 'upcoming' && g.paid > 0 && g.outstanding > 0) status = 'partially_paid'
    return { ...g, principal: g.principal / 100, interest: g.interest / 100, charges: g.charges / 100, total: g.total / 100, paid: g.paid / 100, outstanding: g.outstanding / 100, status }
  })
}

// The schedule loan by loan: each sanction, then each of its drawdowns, then that drawdown's instalments, with what is
// due, paid and still left at each level (added in paise). Sanctions and drawdowns in number order, instalments by date.
export function scheduleBySanction(instalments) {
  const sanctions = new Map()
  for (const row of instalments || []) {
    const sKey = row.sanctionNo || ''
    const s = sanctions.get(sKey) || { sanctionNo: sKey, total: 0, paid: 0, outstanding: 0, drawdowns: new Map() }
    const d = s.drawdowns.get(row.disbursementNo) || { disbursementNo: row.disbursementNo, total: 0, paid: 0, outstanding: 0, instalments: [] }
    for (const g of [s, d]) for (const k of ['total', 'paid', 'outstanding']) g[k] += cents(row[k])
    d.instalments.push(row)
    s.drawdowns.set(row.disbursementNo, d)
    sanctions.set(sKey, s)
  }
  const money = (g) => ({ ...g, total: g.total / 100, paid: g.paid / 100, outstanding: g.outstanding / 100 })
  return [...sanctions.values()].sort((a, b) => a.sanctionNo.localeCompare(b.sanctionNo)).map((s) => ({
    ...money(s),
    drawdowns: [...s.drawdowns.values()].sort((a, b) => String(a.disbursementNo).localeCompare(String(b.disbursementNo)))
      .map((d) => ({ ...money(d), instalments: [...d.instalments].sort((a, b) => a.dueDate.localeCompare(b.dueDate)) })),
  }))
}

// A drawdown's approval as the customer follows it (LAS sends `approval` from the journey's stage): the maker raises it,
// the checker approves or rejects it, and a return goes back to the maker. LAS has no authorizer step for a drawdown.
export const APPROVAL_STEPS = [['maker', 'Maker'], ['checker', 'Checker'], ['approved', 'Approved']]
export function approvalSteps(approval) {
  if (!approval) return []
  if (approval === 'rejected') return [['maker', 'Maker', 'done'], ['checker', 'Checker', 'done'], ['rejected', 'Rejected', 'stopped']]
  const at = APPROVAL_STEPS.findIndex(([key]) => key === approval)
  return APPROVAL_STEPS.map(([key, text], i) => [key, text, approval === 'approved' || i < at ? 'done' : i === at ? 'current' : 'upcoming'])
}
export const APPROVAL_LABELS = { maker: 'With the Maker', checker: 'With the Checker', approved: 'Approved', rejected: 'Rejected' }

// Compact rupees for the home tiles: ₹8.53 Cr, ₹40.64 L; the full figure stays on hover (formatMoney).
export function formatCompactMoney(value, currency = 'INR') {
  const formatMoney = baseFormatMoney
  const n = Number(value)
  if (value === null || value === undefined || !Number.isFinite(n)) return formatMoney(value, currency)
  const abs = Math.abs(n)
  if (abs >= 1e7) return `₹${(n / 1e7).toLocaleString('en-IN', { maximumFractionDigits: 2, minimumFractionDigits: 2 })} Cr`
  if (abs >= 1e5) return `₹${(n / 1e5).toLocaleString('en-IN', { maximumFractionDigits: 2, minimumFractionDigits: 2 })} L`
  return formatMoney(n, currency)
}
