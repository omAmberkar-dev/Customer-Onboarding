// Loan applications the customer sends to LAS from the portal (2026-11-16). The portal keeps none: the backend passes
// each one to LAS, which creates it in SAP as 01 Pending (LAS's maker stage), and reads them back from LAS
// (GET /vendors/me/loan-applications -> { applications, lasUnavailable }). Here: how each one reads on the Loans &
// Sanctions page, and the form's checks (the same rules as the backend's loan_applications.validate, so most mistakes are
// caught before sending; the backend's / LAS's own message is still shown for anything else).

// LAS's statuses, in the customer's words. 04 is LAS's "Reversed": back with LAS's own maker, who corrects it.
export const LAS_STATUS = {
  '01': { text: 'Pending', tone: 'pending' },
  '02': { text: 'Approved', tone: 'success' },
  '03': { text: 'Rejected', tone: 'failed' },
  '04': { text: 'Correction Required', tone: 'returned' },
}
// Pushback to Customer: LAS's maker or checker returned the application to the customer (SAP's status stays 01); LAS sends `pushback`
// { status, round, returnedAt, remarks, items: [{ field_key, label, remark }] } with the application.
// The application number as the customer sees it: SAP's id is "<company code>-<number>" ("9990-10000298"); only the number is shown. The id
// itself stays as it is for links and requests.
export const applicationNo = (id) => String(id ?? '').replace(/^\d{4}[-/]/, '')
export const PUSHBACK_RETURNED ='Returned to Customer'
export const PUSHBACK_RESUBMITTED = 'Resubmitted by Customer'
export const pushbackOf = (app) => (app?.pushback && typeof app.pushback === 'object' ? app.pushback : null)
export const isReturnedToCustomer = (app) => pushbackOf(app)?.status === PUSHBACK_RETURNED

export const statusOf = (app) => (isReturnedToCustomer(app) ? { text: 'Returned for Correction', tone: 'returned' }
  : pushbackOf(app)?.status === PUSHBACK_RESUBMITTED ? { text: 'Resubmitted to LAS', tone: 'pending' } : statusOfLas(app))
// The status tabs LAS's Applications & Sanctions screen has (its STATUS_TABS, then Agreement & Pledging). Each application is in exactly one
// of Approved, Pending, Reversed, Rejected or Agreement & Pledging; All lists every one.
//   Rejected (03), Approved (02);
//   Reversed: LAS's status 04 (back with LAS's maker), and an application LAS returned to the customer to correct (status stays 01);
//   Agreement & Pledging: checker-approved but not yet a facility, the agreement offered (SancStage 10) or signed (20) and the security pledge to follow;
//   Pending: everything else still with LAS's maker or checker (including one the customer has resubmitted).
export const APPLICATION_TABS = [
  ['all', 'All'], ['approved', 'Approved'], ['pending', 'Pending'], ['reversed', 'Reversed'], ['rejected', 'Rejected'], ['agreement', 'Agreement & Pledging'],
]
export const AGREEMENT_STAGES = ['10', '20']
export function tabOf(app) {
  const status = String(app?.status ?? '').trim()
  if (status === '03') return 'rejected'
  if (status === '04' || isReturnedToCustomer(app)) return 'reversed'
  if (status === '02') return 'approved'
  if (AGREEMENT_STAGES.includes(String(app?.stage ?? '').trim())) return 'agreement'
  return 'pending'
}
export const inTab = (app, tab) => tab === 'all' || tabOf(app) === tab
export const tabCounts = (apps) => Object.fromEntries(APPLICATION_TABS.map(([key]) => [key, apps.filter((a) => inTab(a, key)).length]))

const statusOfLas = (app) => LAS_STATUS[app?.status] || { text: app?.statusText || app?.statusLabel || 'Pending', tone: LAS_STATUS['01'].tone }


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
