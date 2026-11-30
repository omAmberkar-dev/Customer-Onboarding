// Money with LAS: the finance summary and statements.
import { agreementError, authFetch, lasRead } from './client'

// The figures the pages read from `summary`, each unknown (null shows as "—", never a made-up zero).
const NO_FIGURES = {
  asOf: null, sanctioned: null, utilised: null, available: null, disbursed: null, inflows: null, outflows: null, net: null,
  pendingPayments: null, principalRepaid: null, interestPaid: null, feesPaid: null, interestCharged: null, feesCharged: null,
  outstandingPrincipal: null, outstanding: null, overdue: null, nextDue: null, monthly: [],
}

// The SAP-based /vendors/me/finance answers with the rows it has (payments, schedule, transactions) and no `summary`, `facilities`,
// `drawdowns` or `available` (LAS's old answer had them; loans are not on SAP yet). The pages read those fields directly, and a missing
// `summary` blanked the whole Dashboard (TypeError on summary.monthly), so they are filled in here: empty lists, unknown figures.
export function withFinanceDefaults(data) {
  if (!data || typeof data !== 'object' || data.onboarded === false) return data
  const list = (value) => (Array.isArray(value) ? value : [])
  return {
    ...data,
    facilities: list(data.facilities),
    drawdowns: list(data.drawdowns),
    summary: { ...NO_FIGURES, ...(data.summary || {}), monthly: list(data.summary?.monthly) },
    available: {
      flows: Array.isArray(data.transactions), schedule: Array.isArray(data.schedule),
      payments: Array.isArray(data.payments), allocations: Array.isArray(data.payments), ...(data.available || {}),
    },
  }
}

export const getMyFinance = async () => withFinanceDefaults(await lasRead('/vendors/me/finance', 'Unable to load your loan figures. Please try again.'))

// A statement of one section ('transactions', 'schedule' or 'payments') as 'pdf' or 'xlsx', with the screen's filters
// ({ from, to, disbursement, type, status }); saved under the name the backend gives it.
export async function downloadStatement(section, format, filters = {}) {
  const query = new URLSearchParams({ section, format })
  Object.entries(filters).forEach(([key, value]) => { if (value) query.set(key, value) })
  let response
  try {
    response = await authFetch(`/vendors/me/finance/statement?${query}`)
  } catch {
    throw new Error('Unable to download the statement. Please try again.')
  }
  if (!response.ok) throw await agreementError(response, 'Unable to download the statement. Please try again.')
  const name = /filename="([^"]+)"/.exec(response.headers.get('Content-Disposition') || '')?.[1] || `${section}-statement.${format}`
  const url = URL.createObjectURL(await response.blob())
  const link = document.createElement('a')
  link.href = url
  link.download = name
  document.body.appendChild(link)
  link.click()
  link.remove()
  setTimeout(() => URL.revokeObjectURL(url), 10000)
}

// The header bell: { items: [{ id, kind, tone, title, detail, on, to, read }], unread, readState, unavailable }.
