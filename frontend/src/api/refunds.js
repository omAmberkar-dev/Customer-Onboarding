// Refunds the bank approved for the signed-in customer (customer_refunds.py), each with its Refund Details PDF: the very copy LAS emailed.
import { agreementCall, agreementError, authFetch, jsonRequest, savePdf } from './client'

// { refunds: [{ id, refundNo, amount, currency, refundDate, approvedAt, status, sanctionNos, drawdownNos, receipts,
//   notificationId, pdf: { fileName, size } | null }], unavailable }, newest approval first.
export const getMyRefunds = () => agreementCall('/vendors/me/refunds', undefined, 'Your refunds can’t be loaded right now. Please try again.')

// The receipts the customer may ask a refund for: { receipts: [{ receiptId, srNo, date, utrNo, sanctionNo, disbursementNo, amount, dues,
//   excess, currency, open }], asOf, unavailable }. `excess` is the most that receipt can be refunded; `open` = a request for it is in flight.
export const getRefundOptions = () => agreementCall('/vendors/me/refund-options', undefined, 'Your receipts can’t be loaded right now. Please try again.')

// { requests: [{ id, status, source, amount, currency, requestedAt, lines: [{ receiptId, srNo, amount }], remark, history }], unavailable },
// newest first. LAS is the record; status is Requested | Pending | Approving | Approved | Rejected | Declined.
export const getRefundRequests = () => agreementCall('/vendors/me/refund-requests', undefined, 'Your refund requests can’t be loaded right now. Please try again.')

// lines: [{ receiptId, amount }]; resolves { request }. LAS's own refusal words (409 / 400) are the thrown error's message.
export const submitRefundRequest = ({ lines, note }) => agreementCall('/vendors/me/refund-requests', jsonRequest('POST', { lines, note: note || '' }), 'Your refund request could not be sent right now. Please try again in a little while.')

// A returned request (Pushback to Customer): the same request corrected and sent back (PUT, 200 { request }); it goes back to Requested.
// lines: [{ receiptId, amount }] (its own receipts are offered again by getRefundOptions while it is being corrected), with the same checks as a new one.
export const resubmitRefundRequest = (id, { lines, note }) =>
  agreementCall(`/vendors/me/refund-requests/${encodeURIComponent(id)}`, jsonRequest('PUT', { lines, note: note || '' }), 'Your corrected refund request could not be sent right now. Please try again in a little while.')

async function refundPdfBlob(id, download = false) {
  let response
  try {
    response = await authFetch(`/vendors/me/refunds/${encodeURIComponent(id)}/pdf${download ? '?download=1' : ''}`)
  } catch {
    throw new Error('Unable to load the Refund Details. Please try again.')
  }
  if (!response.ok) throw await agreementError(response, 'Unable to load the Refund Details. Please try again.')
  return response.blob()
}
// A blob: URL for the PDF (the caller revokes it with URL.revokeObjectURL when done).
export async function fetchRefundPdfUrl(id) {
  return URL.createObjectURL(new Blob([await refundPdfBlob(id)], { type: 'application/pdf' }))
}
export async function downloadRefundPdf(id, fileName) {
  savePdf(await refundPdfBlob(id, true), fileName || `Refund_Details_${id}.pdf`)
}
