// The customer's own invoices: list, versions, preview links, OCR upload and replacement.
import { authFetch } from './client'
import { INVOICE_PREVIEW_API_URL } from './verification'

export async function getVendorInvoices(vendorId) {
  const params = new URLSearchParams({ vendor_id: String(vendorId) })
  const response = await authFetch(`/invoices?${params}`)
  const body = await response.json().catch(() => null)

  if (!response.ok) {
    throw new Error(body?.error || body?.message || 'Unable to load uploaded invoices.')
  }

  const invoices = Array.isArray(body) ? body : body?.invoices ?? body?.data
  return Array.isArray(invoices) ? invoices : []
}

// The earlier versions of a replaced invoice: { current_version, versions: [...], earlier_versions_not_kept }.
async function invoiceVersionCall(path, fallback) {
  let response
  try {
    response = await authFetch(path)
  } catch {
    throw new Error(fallback)
  }
  const body = await response.json().catch(() => null)
  if (!response.ok) throw new Error(body?.error || fallback)
  return body
}

export const getInvoiceVersions = (invoiceId) => invoiceVersionCall(`/invoices/${invoiceId}/versions`, 'Unable to load the earlier versions.')
// One earlier version, shaped like an invoice from getVendorInvoices.
export const getInvoiceVersion = (invoiceId, versionNo) => invoiceVersionCall(`/invoices/${invoiceId}/versions/${versionNo}`, 'Unable to open this version.')
// Where that version's original file is kept ({ blob_url, ... }); open it with getInvoicePreviewUrl like the current file.
export const getInvoiceVersionFile = (invoiceId, versionNo) => invoiceVersionCall(`/invoices/${invoiceId}/versions/${versionNo}/file`, 'The original file of this version is not available.')

export async function getInvoicePreviewUrl(blobUrl) {
  if (!blobUrl) throw new Error('This invoice does not include a blob URL.')

  const params = new URLSearchParams({ blob_name: blobUrl })
  const response = await fetch(`${INVOICE_PREVIEW_API_URL}?${params}`)
  const rawBody = await response.text()
  let body = null
  try { body = rawBody ? JSON.parse(rawBody) : null } catch { body = rawBody }

  if (!response.ok) {
    throw new Error(body?.error || body?.message || 'Unable to generate the invoice preview.')
  }

  const previewUrl = typeof body === 'string'
    ? body
    : body?.preview_url || body?.previewUrl || body?.url || body?.sas_url
      || body?.data?.preview_url || body?.data?.previewUrl || body?.data?.url || body?.data?.sas_url

  if (!previewUrl) throw new Error('The preview service did not return a document URL.')
  return previewUrl
}

export async function extractInvoice(vendorId, file) {
  const formData = new FormData()
  formData.append('vendor_id', String(vendorId))
  formData.append('invoices', file)

  const response = await authFetch('/invoices/ocr', {
    method: 'POST',
    body: formData,
  })
  const body = await response.json().catch(() => null)

  if (!response.ok) {
    throw new Error(body?.error || body?.message || 'Unable to extract the invoice.')
  }

  return body
}

// Why a returned invoice needs correcting (or why a rejected one was rejected); null when there is nothing to show.
export async function getInvoiceReturnReasons(invoiceId) {
  const response = await authFetch(`/invoices/${invoiceId}/return-reasons`)
  const body = await response.json().catch(() => null)
  if (!response.ok) throw new Error(body?.error || body?.message || 'Unable to load the correction details.')
  return body
}

// Reads a new file for a returned invoice and gives back its details (nothing is saved), so they can be compared with the
// invoice being replaced before it is overwritten. Resolves to an invoice-shaped object.
export async function previewInvoiceReplacement(invoiceId, file) {
  const formData = new FormData()
  formData.append('invoices', file)
  const response = await authFetch(`/invoices/${invoiceId}/replace-preview`, { method: 'POST', body: formData })
  const body = await response.json().catch(() => null)
  if (!response.ok || !body?.invoice) throw new Error(body?.error || body?.message || 'The new file could not be read.')
  return body.invoice
}

// Uploads the corrected file for a returned invoice; the same invoice is overwritten and goes back for approval.
export async function replaceInvoice(invoiceId, file) {
  const formData = new FormData()
  formData.append('invoices', file)
  const response = await authFetch(`/invoices/${invoiceId}/replace`, { method: 'POST', body: formData })
  const body = await response.json().catch(() => null)
  if (!response.ok) throw new Error(body?.error || body?.message || 'Unable to replace the invoice.')
  return body
}

// Maps the react-hook-form field names (camelCase) to the backend's
// vendor table column names (snake_case). The email is fixed at signup, so it is not sent.
