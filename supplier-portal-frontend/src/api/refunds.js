// Refunds the bank approved for the signed-in customer (customer_refunds.py), each with its Refund Details PDF: the very copy LAS emailed.
import { agreementCall, agreementError, authFetch, savePdf } from './client'

// { refunds: [{ id, refundNo, amount, currency, refundDate, approvedAt, status, sanctionNos, drawdownNos, receipts,
//   notificationId, pdf: { fileName, size } | null }], unavailable }, newest approval first.
export const getMyRefunds = () => agreementCall('/vendors/me/refunds', undefined, 'Your refunds can’t be loaded right now. Please try again.')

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
