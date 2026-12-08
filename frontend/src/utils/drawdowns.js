// Loans & Drawdown: the drawdown request form's rules, mirroring LAS's own Loans & Drawdown screen (LAS's
// src/forms/workflowForms.js drawdown form and server/services/commands/loans.mjs drawdownRequest / drawdownTerms). LAS
// is the authority and re-checks everything; these checks only make the form helpful. LAS's own message always wins.
import { formatMoney } from './loans'
import { todayIso } from './loanApplications'
import { isReturnedRow, returnedByText } from './pushback'

// LAS's statuses for a drawdown, and the status badge tone of each (components/common/StatusBadge.jsx).
export const DRAWDOWN_STATUS = {
  '01': { text: 'Pending', tone: 'pending' },
  '02': { text: 'Approved', tone: 'success' },
  '03': { text: 'Rejected', tone: 'failed' },
  '04': { text: 'Returned for Correction', tone: 'returned' },
}
export const RETURNED = '04'

const code = (status) => {
  const s = String(status ?? '').trim()
  return /^\d+$/.test(s) ? s.padStart(2, '0') : s
}
// Returned to the customer: LAS's status 04, or an open return round (pushback), which can exist while the status is still 01.
export const isReturned = (d) => code(d?.status) === RETURNED || isReturnedRow(d)
export const statusOf = (d) => {
  if (isReturnedRow(d)) return { code: RETURNED, text: DRAWDOWN_STATUS[RETURNED].text, tone: DRAWDOWN_STATUS[RETURNED].tone }
  const look = DRAWDOWN_STATUS[code(d?.status)]
  return { code: code(d?.status), text: look?.text || d?.statusText || 'Unknown', tone: look?.tone || 'neutral' }
}
// "Returned by the LAS Checker." (the maker, when LAS does not say), and the remark.
export const returnedLead = (d) => `Returned by the ${d?.pushback?.returnedBy ? returnedByText(d.pushback) : 'LAS Maker'}.`
export const returnedRemark = (d) => d?.returnRemark || d?.pushback?.remarks || 'Please Check the Details and Resubmit.'
// Where a Pending request is in LAS's maker / checker workflow.
export const stageHint = (d) => (code(d?.status) !== '01' ? '' : d?.stage === 'checker' ? 'With LAS checker' : 'With LAS maker')
export const sourceText = (d) => (d?.source === 'las' ? 'Raised by LAS' : 'Requested by you')

// Which of LAS's "choices" lists each field takes (LAS's form keys).
const CHOICE_FOR = {
  drawdownProduct: 'products', interestCategory: 'interestCategories', frequency: 'frequencies', interestCalc: 'calcMethods',
  monthEnd: 'monthEnd', repaymentType: 'repaymentTypes', repaymentFreq: 'repaymentFrequencies',
}
const NUMBER_TYPES = new Set(['amount', 'number', 'percent', 'decimal', 'money', 'integer', 'currency'])
// Principal repayment types: 01 Installment ("Repayment"), 02 Bullet, 03 EMI, 04 User Defined ("Maturity", not offered
// on LAS's request form). Installment and EMI take a repayment frequency.
const PERIODIC = ['01', '03']
const NOT_OFFERED = ['04']
// The repayment types each Product Type allows (LAS config/product-types.json), when LAS's choice does not say.
const PRODUCT_REPAYMENTS = { TERM_LOAN: ['02', '03'], CREDIT_LINE_REGULAR: ['02'], CREDIT_LINE_TRANCHE: ['02'] }

export const isPeriodic = (type) => PERIODIC.includes(String(type ?? ''))
export const isNumberField = (field) => NUMBER_TYPES.has(String(field?.type || '').toLowerCase())
export const isDateField = (field) => String(field?.type || '').toLowerCase() === 'date'
const shownDate = (iso) => String(iso || '').slice(0, 10).split('-').reverse().join('-')
const blank = (v) => v === null || v === undefined || String(v).trim() === ''

const toOption = (o) => (o && typeof o === 'object' ? { ...o, key: String(o.key ?? o.value ?? ''), label: String(o.label ?? o.key ?? o.value ?? '') } : { key: String(o), label: String(o) })
// The raw list a field's options come from: its own, a named "choices" list, or the one LAS's form uses for that key.
function choiceList(field, choices = {}) {
  if (Array.isArray(field.options)) return field.options.map(toOption)
  const named = typeof field.choices === 'string' ? choices[field.choices] : null
  const list = named || choices[CHOICE_FOR[field.key]]
  return Array.isArray(list) ? list.map(toOption) : null
}
// The Product Type a sanction's drawdowns must take (its earlier drawdowns'), or null for its first.
const sanctionProduct = (sanction) => (sanction?.productType?.key ? toOption(sanction.productType) : null)
export function productOf(choices, key) {
  if (!key) return null
  return (choices?.products || []).map(toOption).find((p) => p.key === key) || { key, label: key }
}
export const repaymentsAllowed = (product) => {
  if (!product) return null
  if (Array.isArray(product.repaymentTypes)) return product.repaymentTypes.map(String)
  return PRODUCT_REPAYMENTS[product.key] || null
}

// The options a select field offers now, or null for a field that is not a pick list.
export function optionsFor(field, { choices = {}, sanction = null, values = {} } = {}) {
  let list = choiceList(field, choices)
  if (field.key === 'drawdownProduct') {
    const own = sanctionProduct(sanction)
    if (own) list = (list || []).filter((o) => o.key === own.key).length ? list.filter((o) => o.key === own.key) : [own]
  }
  if (!list) return null
  if (field.key === 'repaymentType') {
    const allowed = repaymentsAllowed(productOf(choices, values.drawdownProduct))
    list = list.filter((o) => !NOT_OFFERED.includes(o.key) && (!allowed || allowed.includes(o.key)))
  }
  if (field.key === 'repaymentFreq' && !isPeriodic(values.repaymentType)) return []
  return list
}

export const formFields = (options) => (Array.isArray(options?.fields) ? options.fields : [])
  .filter((f) => f && typeof f.key === 'string' && f.key && !['heading', 'hidden'].includes(String(f.type || '').toLowerCase()) && !['portalId', 'sanctionId'].includes(f.key))

// A typed amount: 2,50,000 / 250000.50 / 25L / 5Cr / 10K (as LAS's amount field takes them). NaN when it is not one.
export function parseAmount(value) {
  if (typeof value === 'number') return value
  const text = String(value ?? '').replace(/[₹,\s%]/g, '')
  const m = /^(\d+(?:\.\d+)?)(cr|crore|l|lac|lakh|k)?$/i.exec(text)
  if (!m) return Number.NaN
  const unit = (m[2] || '').toLowerCase()
  const times = unit.startsWith('c') ? 1e7 : unit.startsWith('l') ? 1e5 : unit === 'k' ? 1e3 : 1
  return Math.round(Number(m[1]) * times * 100) / 100
}

// A stored term back to its option key: LAS may keep the value ("Monthly") rather than the key ("01").
function keyFor(field, value, ctx) {
  const list = optionsFor(field, ctx) || choiceList(field, ctx.choices) || []
  const s = String(value)
  return (list.find((o) => o.key === s) || list.find((o) => o.label.toLowerCase() === s.toLowerCase()))?.key ?? s
}

// A drawdown's tenor (user, 2026-11-16): its End Date is 36 months from the disbursement request date (the Start date),
// worked out by the form, never typed. A day the end month lacks falls to its last day (31 Jan → 31 Jan, 29 Feb → 28 Feb).
export const DRAWDOWN_TENOR_MONTHS = 36
export function endDateFor(start, months = DRAWDOWN_TENOR_MONTHS) {
  const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(String(start || '').slice(0, 10))
  if (!m) return ''
  const total = Number(m[2]) - 1 + months
  const year = Number(m[1]) + Math.floor(total / 12)
  const month = total % 12
  const last = new Date(Date.UTC(year, month + 1, 0)).getUTCDate()
  return `${year}-${String(month + 1).padStart(2, '0')}-${String(Math.min(Number(m[3]), last)).padStart(2, '0')}`
}

// What the form starts with: LAS's defaults, then the sanction's terms (as LAS's termsFrom), or, when correcting a
// returned request, that request's own values. The End Date is always the Start date + DRAWDOWN_TENOR_MONTHS.
export function initialValues(options, sanction, drawdown = null, today = todayIso()) {
  const fields = formFields(options)
  const defaults = options?.defaults || {}
  const values = Object.fromEntries(fields.map((f) => [f.key, blank(defaults[f.key]) ? '' : String(defaults[f.key])]))
  const has = (key) => fields.some((f) => f.key === key)
  if (drawdown) {
    const terms = drawdown.terms && typeof drawdown.terms === 'object' ? drawdown.terms : {}
    const saved = { ...terms, amount: drawdown.amount ?? terms.amount, startDate: drawdown.startDate || terms.startDate, endDate: drawdown.endDate || terms.endDate }
    const ctx = { choices: options?.choices, sanction, values: { ...values, ...saved } }
    for (const f of fields) {
      if (blank(saved[f.key])) continue
      values[f.key] = optionsFor(f, ctx) || choiceList(f, options?.choices) ? keyFor(f, saved[f.key], ctx) : String(saved[f.key]).slice(0, isDateField(f) ? 10 : undefined)
    }
    if (has('endDate')) values.endDate = endDateFor(values.startDate)
    return values
  }
  // The disbursement request date: today, but never before the sanction starts.
  if (has('startDate') && !defaults.startDate) {
    const sanctionStart = sanction?.startDate ? String(sanction.startDate).slice(0, 10) : ''
    values.startDate = sanctionStart && sanctionStart > today ? sanctionStart : today
  }
  if (has('endDate')) values.endDate = endDateFor(values.startDate)
  const own = sanctionProduct(sanction)
  if (own && has('drawdownProduct')) {
    values.drawdownProduct = own.key
    const repay = optionsFor({ key: 'repaymentType' }, { choices: options?.choices, sanction, values })
    if (repay?.length === 1) values.repaymentType = repay[0].key
  }
  return values
}

// What changing one value does to the others (as LAS's form): a Product Type that does not allow the repayment type
// clears it; a new repayment type starts its frequency afresh.
export function withChange(values, key, value, choices) {
  const next = { ...values, [key]: value }
  if (key === 'drawdownProduct') {
    const allowed = repaymentsAllowed(productOf(choices, value))
    if (allowed && next.repaymentType && !allowed.includes(next.repaymentType)) { next.repaymentType = ''; next.repaymentFreq = '' }
  }
  if (key === 'repaymentType' && 'repaymentFreq' in next) next.repaymentFreq = ''
  // The End Date follows the Start date: 36 months on.
  if (key === 'startDate' && 'endDate' in next) next.endDate = endDateFor(value)
  return next
}

/*
 * The checks LAS makes, before anything is sent: required fields, amount at least 1 and not more than the sanction may
 * still draw, dates inside the sanction, the rate above 0% and at most 50%, the picks among the offered options, and the
 * Product Type rules. Returns { errors: {key: message}, problem, payload } with payload null when anything is wrong.
 */
export function validateDrawdown(values, { options, sanction, resubmit = false } = {}) {
  const fields = formFields(options)
  const choices = options?.choices || {}
  const ctx = { choices, sanction, values }
  const errors = {}
  const payload = {}
  let problem = ''
  if (!resubmit) {
    if (!sanction) problem = 'Choose the Sanction to Draw From.'
    else if (sanction.drawable === false) problem = sanction.blockReason || 'This sanction cannot be drawn right now.'
    else payload.sanctionId = sanction.id
  }
  for (const f of fields) {
    const label = f.label || f.key
    const raw = values[f.key]
    const list = optionsFor(f, ctx)
    const required = Boolean(f.required) || (f.key === 'repaymentFreq' && isPeriodic(values.repaymentType))
    if (blank(raw)) {
      if (required) errors[f.key] = list ? 'Select One.' : `${label} is required.`
      continue
    }
    if (list) {
      // A Product Type other than the sanction's gets LAS's own words, below.
      const productRule = f.key === 'drawdownProduct' && sanctionProduct(sanction)
      if (!productRule && list.length && !list.some((o) => o.key === String(raw))) errors[f.key] = 'Select one of the options listed.'
      else payload[f.key] = String(raw)
      continue
    }
    if (isNumberField(f)) {
      const n = parseAmount(raw)
      if (!Number.isFinite(n)) { errors[f.key] = 'Enter a Number.'; continue }
      if (f.key === 'amount' || String(f.type).toLowerCase() === 'amount') {
        const available = sanction?.availableAmount
        if (n < 1) errors[f.key] = 'Must Be at Least 1.'
        else if (available !== null && available !== undefined && Number.isFinite(Number(available)) && n > Number(available)) {
          errors[f.key] = `Cannot exceed the ${formatMoney(available, sanction.currency || 'INR')} this sanction may still draw.`
        }
      } else if (f.key === 'rate') {
        if (n <= 0) errors[f.key] = 'Must Be Above 0%.'
        else if (n > 50) errors[f.key] = 'Cannot Be More Than 50%.'
      } else if (n < 0) errors[f.key] = 'Cannot Be Negative.'
      if (!errors[f.key]) payload[f.key] = n
      continue
    }
    if (isDateField(f)) {
      const day = String(raw).slice(0, 10)
      if (!/^\d{4}-\d{2}-\d{2}$/.test(day)) { errors[f.key] = 'Enter a Date.'; continue }
      payload[f.key] = day
      continue
    }
    payload[f.key] = String(raw).trim()
  }
  // Dates inside the sanction's window (LAS: a drawdown may start before today, not before its sanction).
  const start = payload.startDate
  const end = payload.endDate
  if (start && sanction?.startDate && start < String(sanction.startDate).slice(0, 10)) errors.startDate = `Cannot be before the sanction starts (${shownDate(sanction.startDate)}).`
  if (start && end && end < start) errors.endDate = 'Cannot Be Before the Start Date.'
  else if (end && sanction?.endDate && end > String(sanction.endDate).slice(0, 10)) errors.endDate = `36 months from the start date (${shownDate(end)}) is after the sanction ends (${shownDate(sanction.endDate)}). Choose an earlier start date or contact your relationship manager.`
  // The Product Type rules: a further drawdown takes its sanction's; each product allows only its repayment types.
  const own = sanctionProduct(sanction)
  if (own && payload.drawdownProduct && payload.drawdownProduct !== own.key) {
    errors.drawdownProduct = `This sanction's drawdowns are ${own.label}: a further drawdown must be ${own.label} too.`
  }
  const product = productOf(choices, payload.drawdownProduct)
  const allowed = repaymentsAllowed(product)
  if (allowed && payload.repaymentType && !allowed.includes(payload.repaymentType) && !errors.repaymentType) {
    const names = (choices.repaymentTypes || []).map(toOption).filter((o) => allowed.includes(o.key)).map((o) => o.label)
    errors.repaymentType = `A ${product.label} drawdown takes ${names.length ? names.join(' or ') : 'another'} repayment only.`
  }
  const first = Object.values(errors).find(Boolean)
  if (!problem && first) problem = first
  return { errors, problem, payload: problem ? null : payload }
}

// The Product Type rule on the request form (human, 2026-11-26): once a sanction has a drawdown with a Product Type, a further drawdown on it
// keeps that Product Type selected and offers no other. LAS's form applies the rule from the requests of its workspace (sanctionDrawdownProduct:
// the sanction's drawdowns, rejected ones aside), so the customer's own drawdowns, as the portal lists them, are added to those it was given
// (LAS names a sanction "<company code>/<SrNo>", the portal "<company code>-<SrNo>"). `except`: the drawdown being corrected, which does not
// count for itself.
export function withEarlierDrawdowns(context, drawdowns, except = '') {
  const have = new Set((context?.requests || []).map((r) => String(r?.id)))
  const added = (drawdowns || [])
    .filter((d) => d?.terms?.drawdownProduct && d.sanctionId && String(d.id) !== String(except) && !have.has(String(d.id)))
    .map((d) => ({ id: d.id, type: 'Drawdown', proposalId: String(d.sanctionId).replace(/^([^-/]+)-/, '$1/'), status: code(d.status) === '03' ? 'Rejected' : d.status, terms: d.terms }))
  return added.length ? { ...context, requests: [...(context?.requests || []), ...added] } : context
}
