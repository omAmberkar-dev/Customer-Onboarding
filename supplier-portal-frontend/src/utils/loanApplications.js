// Loan applications the customer sends to LAS from the portal (2026-11-16). The portal keeps none: the backend passes
// each one to LAS, which creates it in SAP as 01 Pending (LAS's maker stage), and reads them back from LAS
// (GET /vendors/me/loan-applications -> { applications, lasUnavailable }). Here: how each one reads on the Loans &
// Sanctions page, and the form's checks (the same rules as the backend's loan_applications.validate, so most mistakes are
// caught before sending; the backend's / LAS's own message is still shown for anything else).

// LAS's statuses, in the customer's words. 04 is LAS's "Reversed": back with LAS's own maker, who corrects it.
export const LAS_STATUS = {
  '01': { text: 'Pending', tone: 'border-brand-100 bg-brand-50 text-brand-700' },
  '02': { text: 'Approved', tone: 'border-emerald-200 bg-emerald-50 text-emerald-800' },
  '03': { text: 'Rejected', tone: 'border-red-200 bg-red-50 text-red-700' },
  '04': { text: 'Correction Required', tone: 'border-amber-200 bg-amber-50 text-amber-800' },
}
export const statusOf = (app) => LAS_STATUS[app?.status] || { text: app?.statusText || app?.statusLabel || 'Pending', tone: LAS_STATUS['01'].tone }

// While one is Pending (01) or being corrected in LAS (04) the customer cannot send another (LAS answers 409).
export const BLOCKING_STATUSES = ['01', '04']
export const blocksNewApplication = (app) => BLOCKING_STATUSES.includes(app?.status)

// Two steps: Submitted to LAS -> Decision. A step is done, current, stopped (rejected) or upcoming.
export function applicationSteps(app) {
  const submitted = { key: 'submitted', label: 'Submitted to LAS', state: 'done', at: app?.submittedAt || '', note: '' }
  const decision = { key: 'decision', label: 'Decision', state: 'current', at: '', note: 'With the LAS Maker' }
  if (app?.status === '02') Object.assign(decision, { state: 'done', note: 'Approved' })
  else if (app?.status === '03') Object.assign(decision, { state: 'stopped', note: 'Rejected' })
  else if (app?.status === '04') decision.note = 'LAS is correcting it'
  return [submitted, decision]
}

// ---- the form ---------------------------------------------------------------------------------------------------------

export const MAX_COLLATERAL = 50
const ISIN = /^[A-Z]{2}[A-Z0-9]{9}[0-9]$/
const blankSecurity = () => ({ security_name: '', isin: '', quantity: '' })

export const emptyApplication = () => ({ requested_amount: '', tenure_months: '', start_date: '', purpose: '', customer_remarks: '', collateral: [blankSecurity()] })
export const addSecurity = (form) => ({ ...form, collateral: [...form.collateral, blankSecurity()] })

// Today in the customer's own time zone, as YYYY-MM-DD (the earliest start date).
export function todayIso(now = new Date()) {
  const pad = (n) => String(n).padStart(2, '0')
  return `${now.getFullYear()}-${pad(now.getMonth() + 1)}-${pad(now.getDate())}`
}

const squash = (value) => String(value ?? '').replace(/\s+/g, ' ').trim()
const number = (value) => String(value ?? '').replace(/[,\s]/g, '')

// Checks the form: { errors, payload }. errors maps a field (or `collateral.<n>.<field>`) to its message; payload is what
// the backend takes, only when there are no errors.
export function validateApplication(form, today = todayIso()) {
  const errors = {}
  const amount = number(form.requested_amount)
  if (!amount) errors.requested_amount = 'Enter the Loan Amount You Need.'
  else if (/^\d+\.\d{3,}$/.test(amount)) errors.requested_amount = 'The Loan Amount Can Have at Most 2 Decimal Places.'
  else if (!/^\d+(\.\d{1,2})?$/.test(amount)) errors.requested_amount = 'Enter the Loan Amount You Need.'
  else if (Number(amount) <= 0) errors.requested_amount = 'The Loan Amount Must Be More Than 0.'
  else if (Number(amount) > 1e12) errors.requested_amount = 'The Loan Amount Is Too Large.'

  const tenure = String(form.tenure_months ?? '').trim()
  if (tenure && !/^\d+$/.test(tenure)) errors.tenure_months = 'The Tenure Is a Whole Number of Months.'
  else if (tenure && (Number(tenure) < 1 || Number(tenure) > 360)) errors.tenure_months = 'The Tenure Must Be Between 1 and 360 Months.'

  const start = String(form.start_date ?? '').trim()
  if (start && !/^\d{4}-\d{2}-\d{2}$/.test(start)) errors.start_date = 'Enter the Start Date as a Date.'
  else if (start && start < today) errors.start_date = 'The Start Date Cannot Be in the Past.'

  const purpose = squash(form.purpose)
  if (!purpose) errors.purpose = 'Purpose of the Loan Is Required.'
  else if (purpose.length < 3 || purpose.length > 500) errors.purpose = 'Purpose of the Loan Must Be Between 3 and 500 Characters.'

  const rows = form.collateral || []
  if (!rows.length) errors.collateral = 'Add at Least One Security You Will Pledge.'
  else if (rows.length > MAX_COLLATERAL) errors.collateral = `You can list at most ${MAX_COLLATERAL} securities.`
  const collateral = rows.map((row, index) => {
    const n = index + 1
    const name = squash(row.security_name)
    const isin = String(row.isin ?? '').trim().toUpperCase()
    const quantity = number(row.quantity)
    if (!name) errors[`collateral.${index}.security_name`] = `Security ${n}: name is required.`
    else if (name.length < 2 || name.length > 120) errors[`collateral.${index}.security_name`] = `Security ${n}: name must be between 2 and 120 characters.`
    if (isin && !ISIN.test(isin)) errors[`collateral.${index}.isin`] = `Security ${n}: the ISIN must be 12 characters, like INE002A01018.`
    if (!quantity) errors[`collateral.${index}.quantity`] = `Security ${n}: enter the quantity.`
    else if (!/^\d+(\.\d+)?$/.test(quantity) || Number(quantity) <= 0) errors[`collateral.${index}.quantity`] = `Security ${n}: the quantity must be more than 0.`
    return { security_name: name, isin: isin || null, quantity }
  })

  const remarks = squash(form.customer_remarks)
  if (remarks.length > 1000) errors.customer_remarks = 'Remarks Must Be Between 1 and 1000 Characters.'

  if (Object.keys(errors).length) return { errors, payload: null }
  return {
    errors,
    payload: {
      requested_amount: amount,
      tenure_months: tenure ? Number(tenure) : null,
      start_date: start || null,
      purpose,
      collateral,
      customer_remarks: remarks || null,
    },
  }
}
