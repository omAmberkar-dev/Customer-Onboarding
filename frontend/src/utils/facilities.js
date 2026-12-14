// Drawdown Workbench: the customer's approved sanctions read the way LAS's own workbench reads its "facilities" (one row
// each, with limit, utilised, available, utilisation % and bucket). Pure helpers: the data is the same sanction list the
// drawdown form uses (GET /vendors/me/drawdowns/options), nothing extra is fetched or kept.

export const dmy = (value) => (/^\d{4}-\d{2}-\d{2}/.test(value || '') ? `${value.slice(8, 10)}-${value.slice(5, 7)}-${value.slice(0, 4)}` : '')
// Amounts as the Application & Sanction table reads them: two decimals, no currency sign, a missing or zero value left blank.
export const fig = (value) => (value === null || value === undefined || value === '' || !Number(value) ? '' : Number(value).toLocaleString('en-IN', { minimumFractionDigits: 2, maximumFractionDigits: 2 }))
// The KPI cards and the grid's amounts, as LAS's workbench shows them: Indian grouping, whole rupees.
export const whole = (value) => Number(value || 0).toLocaleString('en-IN', { maximumFractionDigits: 0 })
export const sanctionedOf = (s) => s.sanctionedAmount ?? s.maxLoanAmount ?? s.limit
export const availableOf = (s) => s.availableAmount ?? s.available
export const pct = (part, whole_) => (Number(whole_) > 0 ? Math.min(100, Math.max(0, (Number(part) / Number(whole_)) * 100)) : 0)
export const utilisedPct = (s) => pct(s.drawnAmount, sanctionedOf(s))

// The cards and the summary line add up INR facilities only, as LAS's workbench does: the rows can be in several currencies and
// there is no rate to convert them with, so another currency is left out of every sum (but still counts as a facility).
const isInr = (s) => (s.currency || 'INR') === 'INR'
export function totals(sanctions) {
  const sum = (pick) => sanctions.filter(isInr).reduce((acc, s) => acc + (Number(pick(s)) || 0), 0)
  const limit = sum(sanctionedOf), utilised = sum((s) => s.drawnAmount)
  return { facilities: sanctions.length, limit, utilised, available: sum(availableOf), utilisationPct: pct(utilised, limit) }
}

const DAY = 86400000
const at = (iso) => new Date(`${String(iso).slice(0, 10)}T00:00:00Z`).getTime()

/**
 * The tenor bucket of a facility (its Start Date to End Date), the grouping LAS's workbench shows in its Bucket column and filter.
 * These are LAS's own bands (its loanRules.js bucketOf, which LAS itself marks as assumed band edges). '' when the dates are unusable.
 */
export function tenorBucket(s) {
  const months = (at(s.endDate) - at(s.startDate)) / DAY / 30.4375
  if (Number.isNaN(months)) return ''
  if (months <= 3) return '01-03 MO'
  if (months <= 6) return '03-06 MO'
  if (months <= 12) return '06-12 MO'
  if (months <= 36) return '1-3 YR'
  if (months <= 60) return '3-5 YR'
  return '5+ YR'
}

// A facility's status, from its End Date as LAS's workbench reads it: EXPIRING SOON within 90 days of the end, EXPIRED after it.
// (Whether it may be drawn on is separate: a facility LAS will not draw on has its Draw button off, with the reason.)
export const EXPIRING_SOON_DAYS = 90
export function facilityStatus(s, today = new Date().toISOString().slice(0, 10)) {
  const left = Math.round((at(s.endDate) - at(today)) / DAY)
  if (Number.isNaN(left)) return 'active'
  return left < 0 ? 'expired' : left <= EXPIRING_SOON_DAYS ? 'expiring' : 'active'
}
export const STATUS_LABEL = { active: 'ACTIVE', expiring: 'EXPIRING SOON', expired: 'EXPIRED' }
export const STATUS_OPTIONS = [['', 'Status: All'], ['active', 'Active'], ['expiring', 'Expiring soon'], ['expired', 'Expired']]

// The toolbar's filters, in LAS's order: search, Facility No, Co.Code, Status, Bucket.
export function filterFacilities(list, { query = '', facilityNo = '', company = '', status = '', bucket = '' } = {}) {
  const needle = query.trim().toLowerCase()
  const no = facilityNo.trim().toLowerCase()
  return list.filter((s) => (!company || s.companyCode === company)
    && (!status || facilityStatus(s) === status)
    && (!bucket || tenorBucket(s) === bucket)
    && (!no || String(s.sanctionNo || '').toLowerCase().includes(no))
    && (!needle || [s.id, s.productType?.label, s.productType?.key].some((v) => String(v || '').toLowerCase().includes(needle))))
}

// Column key -> the value the grid sorts on.
export const SORT_VALUE = {
  companyCode: (s) => String(s.companyCode || ''),
  sanctionNo: (s) => String(s.sanctionNo || s.id || ''),
  id: (s) => String(s.id || ''),
  startDate: (s) => String(s.startDate || ''),
  endDate: (s) => String(s.endDate || ''),
  limit: (s) => Number(sanctionedOf(s)) || 0,
  utilised: (s) => Number(s.drawnAmount) || 0,
  available: (s) => Number(availableOf(s)) || 0,
  utilisation: (s) => utilisedPct(s),
  bucket: (s) => tenorBucket(s),
  status: (s) => facilityStatus(s),
}
export function sortFacilities(list, key, dir) {
  const value = SORT_VALUE[key]
  if (!value) return list
  const sign = dir === 'desc' ? -1 : 1
  return [...list].sort((a, b) => {
    const x = value(a), y = value(b)
    return sign * (typeof x === 'number' ? x - y : String(x).localeCompare(String(y), undefined, { numeric: true }))
  })
}

const csvCell = (v) => `"${String(v ?? '').replace(/"/g, '""')}"`
// The rows on screen as a CSV (built in the browser and handed to the download; nothing is stored).
export function facilitiesCsv(list) {
  const head = ['Co.Code', 'Facility No', 'Application ID', 'Product Type', 'Start Date', 'End Date', 'Limit Amount', 'Curr', 'Utilised', 'Available', 'Utilisation %', 'Bucket', 'Status']
  const rows = list.map((s) => [s.companyCode, s.sanctionNo, s.id, s.productType?.label, dmy(s.startDate), dmy(s.endDate), sanctionedOf(s), s.currency || 'INR',
    s.drawnAmount, availableOf(s), utilisedPct(s).toFixed(1), tenorBucket(s), STATUS_LABEL[facilityStatus(s)]])
  return [head, ...rows].map((r) => r.map(csvCell).join(',')).join('\r\n')
}
