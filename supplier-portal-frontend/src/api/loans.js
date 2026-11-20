// Loans with LAS: the journey, loan applications, drawdowns, LAS's own forms and the loan documents.
import { agreementCall, agreementError, authFetch, jsonRequest, lasRead, savePdf } from './client'

export const getMyLoans = () => lasRead('/vendors/me/loans', 'Unable to load your loans. Please try again.')

// The invoices LAS's maker and checker issued to the customer, for the Invoice screen (customer_journey.py): { onboarded,
// invoices: [{ id, invoiceNo, invoiceDate, kind, title, month, dueDate, amount, currency, status 'issued' | 'partially_paid' |
// 'paid' | 'overdue', sanctionNo, drawdownNo, hasDocument }], invoicesAvailable, statusAvailable }. Each opens its PDF through
// fetchLoanDocumentUrl('invoice', id). View and download only: the portal never changes a LAS invoice.
export const getMyLasInvoices = () => agreementCall('/vendors/me/loans/invoices', undefined, 'Your LAS invoices can’t be loaded right now. Please try again.')

// Loan applications the customer sent to LAS, read back from LAS through the backend (loan_applications.py; the portal
// keeps none): { applications: [{ id, status '01'..'04', statusText, requestedAmount, ... }], lasUnavailable }.
// lasUnavailable: LAS could not be read, so the list is empty for now.
export const getMyLoanApplications = () =>
  agreementCall('/vendors/me/loan-applications', undefined, 'Your loan applications can’t be loaded right now. Please try again in a little while.')
// Sends a new application to LAS (201 { application }). Throws the backend's / LAS's reason with `status` (400 invalid,
// 409 one already pending with LAS, 422 not set up in SAP yet, 503 LAS unreachable).
export const submitLoanApplication = (payload) =>
  agreementCall('/vendors/me/loan-applications', jsonRequest('POST', payload), 'Your application could not be sent. Please try again.')

// ---- Drawdowns -----------------------------------------------------------------------------------------------
// Drawdown requests against an approved sanction, sent to LAS's maker / checker through the backend (drawdowns.py; the
// portal keeps none). Options: { sanctions: [{ id, sanctionNo, productType, availableAmount, drawable, blockReason, ... }],
// choices, defaults, fields: [{ key, label, type, required }], lasUnavailable }.
export const getDrawdownOptions = () =>
  agreementCall('/vendors/me/drawdowns/options', undefined, 'Your sanctions can’t be loaded right now. Please try again in a little while.')
// { drawdowns: [{ id, sanctionNo, amount, status '01'..'04', statusText, stage, returnRemark, source, ... }], lasUnavailable }
export const getMyDrawdowns = () =>
  agreementCall('/vendors/me/drawdowns', undefined, 'Your drawdowns can’t be loaded right now. Please try again in a little while.')
// A new request (201 { drawdown }). Throws LAS's / the backend's reason with `status` (400 / 409 / 422, 503 LAS unreachable).
export const submitDrawdown = (payload) =>
  agreementCall('/vendors/me/drawdowns', jsonRequest('POST', payload), 'Your drawdown request could not be sent. Please try again.')
// A request LAS's maker returned for correction, corrected and sent back as the same request (200 { drawdown }; 409 when
// it is no longer returned).
export const resubmitDrawdown = (id, payload) =>
  agreementCall(`/vendors/me/drawdowns/${encodeURIComponent(id)}`, jsonRequest('PUT', payload), 'Your corrected drawdown request could not be sent. Please try again.')

// ---- Sanction closure -----------------------------------------------------------------------------------------------
// A customer asks for one of their sanctions to be closed; LAS's maker and checker decide (loan_closures.py; the portal
// keeps none). Options: { sanctions: [{ id, sanctionNo, canClose, reason }], lasUnavailable }.
export const getClosureOptions = () =>
  agreementCall('/vendors/me/closures/options', undefined, 'Your sanctions can’t be checked right now. Please try again in a little while.')
// { closures: [{ id, sanctionId, sanctionNo, status '01'..'05', statusText, requestedOn, decidedOn, remark }], lasUnavailable }
export const getMyClosures = () =>
  agreementCall('/vendors/me/closures', undefined, 'Your closure requests can’t be loaded right now. Please try again in a little while.')
// A new request ({ sanctionId, remarks }; 201 { closure }). Throws LAS's / the backend's reason with `status`
// (400 / 404 / 409 / 422, 503 LAS unreachable).
export const requestClosure = (payload) =>
  agreementCall('/vendors/me/closures', jsonRequest('POST', payload), 'Your closure request could not be sent. Please try again.')

// ---- LAS's own forms (src/las) --------------------------------------------------------------------------------------
// The New loan application and New drawdown forms are LAS's own code (src/las/src/forms); their API calls come here
// through the backend (las_forms.py), answered by LAS's own handlers for this customer: `path` is LAS's API path under
// /api/ (e.g. 'sap/company-codes', 'fsdb/rates'), `params` its query ([[key, value], ...] or an object).
export const getLasLookup = (path, params) => {
  const query = new URLSearchParams(params || [])
  const suffix = query.toString() ? `?${query}` : ''
  return agreementCall(`/vendors/me/las/${path}${suffix}`, undefined, 'This list can’t be loaded right now. Please try again in a little while.')
}
// The drawdown form's workspace: { proposals, requests, products, customers, drawingPower }, this customer's only.
export const getLasDrawdownContext = () =>
  agreementCall('/vendors/me/las-drawdown-context', undefined, 'Your sanctions can’t be loaded right now. Please try again in a little while.')
// LAS's New loan application as its form submits it (proposalCreate's body, the customer fixed by LAS): 201 { application }.
export const submitLasSanction = (body) =>
  agreementCall('/vendors/me/las-sanctions', jsonRequest('POST', { body }), 'Your loan application could not be sent. Please try again.')

async function loanDocumentBlob(kind, id, download = false) {
  let response
  try {
    response = await authFetch(`/vendors/me/loans/documents/${kind}/${encodeURIComponent(id)}${download ? '?download=1' : ''}`)
  } catch {
    throw new Error('Unable to load the document. Please try again.')
  }
  if (!response.ok) throw await agreementError(response, 'Unable to load the document. Please try again.')
  return response.blob()
}

// A blob: URL for the document (the caller revokes it with URL.revokeObjectURL when done).
export async function fetchLoanDocumentUrl(kind, id) {
  const blob = await loanDocumentBlob(kind, id)
  return URL.createObjectURL(new Blob([blob], { type: 'application/pdf' }))
}

export async function downloadLoanDocument(kind, id, fileName) {
  savePdf(await loanDocumentBlob(kind, id, true), fileName)
}

// ---- Money with LAS -------------------------------------------------------------------------------------------------
// The customer's facilities, drawdowns, dues, payments and transactions as LAS records them (the backend reads them from
// LAS's customer finance API): { onboarded, facilities, drawdowns, schedule, payments, transactions, summary, available }.
// A section LAS could not read is null and false in `available` (never zeros).
