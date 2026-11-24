// Onboarding documents (the portal's own) and the KYC / document transfer records LAS holds.
import { authFetch, jsonRequest } from './client'
import { slotKey, splitSlot } from '../data/documentTypes'

// `documents` is { [slotKey]: File[] } (a slot key is the type, or "<type>@<holder>": data/documentTypes.js). One request per holder.
export async function uploadVendorDocuments(vendorId, documents, { append = false } = {}) {
  const byHolder = {}
  Object.entries(documents).forEach(([key, files]) => {
    const { type, holder } = splitSlot(key)
    ;((byHolder[holder] ||= {})[type] ||= []).push(...files)
  })
  let result = null
  for (const [holder, group] of Object.entries(byHolder)) {
    const formData = new FormData()
    Object.entries(group).forEach(([type, files]) => files.forEach((file) => formData.append(type, file)))
    if (holder) formData.append('holder', holder)
    const response = await authFetch(`/vendors/${vendorId}/documents${append ? '?append=1' : ''}`, { method: 'POST', body: formData })
    const body = await response.json().catch(() => null)
    if (!response.ok) throw new Error(body?.error || 'Unable to upload the supporting documents.')
    result = body
  }
  return result
}

// The uploaded documents grouped by slot: { pan: [{ original_name, size, blob_name }], 'pan@signatory': [...], ... }.
function groupDocuments(body) {
  const grouped = {}
  for (const document of body?.documents || []) {
    if (document.type) (grouped[slotKey(document.type, document.holder)] ||= []).push(document)
  }
  return grouped
}

// What has already been uploaded for the application, grouped by document type.
export async function getMyDocuments() {
  const response = await authFetch('/vendors/me/documents')
  const body = await response.json().catch(() => null)
  if (!response.ok) throw new Error(body?.error || 'Unable to load your documents.')
  return groupDocuments(body)
}

// The same list for the onboarding form, with whether document storage is configured at all: without it nothing can be
// uploaded, so the form does not hold the request back for its mandatory documents (the backend skips that check too).
export async function getMyDocumentsWithStatus(legalEntityType = '') {
  const query = legalEntityType ? `?${new URLSearchParams({ legal_entity_type: legalEntityType })}` : ''
  const response = await authFetch(`/vendors/me/documents${query}`)
  const body = await response.json().catch(() => null)
  if (!response.ok) throw new Error(body?.error || 'Unable to load your documents.')
  return { documents: groupDocuments(body), storageConfigured: body?.storage_configured !== false, checklist: body?.checklist || null }
}

// The bytes of one uploaded document for the preview. Fetched with the token and shown through a blob: URL, so no token is put in a URL.
export async function fetchMyDocumentBlob(blobName) {
  let response
  try {
    response = await authFetch(`/vendors/me/documents/content?${new URLSearchParams({ blob_name: blobName })}`)
  } catch {
    throw new Error('Unable to load the document. Please check your connection and try again.')
  }
  if (!response.ok) {
    const body = await response.json().catch(() => null)
    throw new Error(body?.error || 'Unable to load the document right now.')
  }
  return response.blob()
}

// Removes one uploaded document (`blobName` is the file's identifier from the listing); resolves to the documents that are left.
export async function deleteMyDocument(docType, blobName) {
  const response = await authFetch('/vendors/me/documents', jsonRequest('DELETE', { doc_type: splitSlot(docType).type, blob_name: blobName }))
  const body = await response.json().catch(() => null)
  if (!response.ok) throw new Error(body?.error || 'Unable to remove the document. Please try again.')
  return groupDocuments(body)
}

// The customer's KYC documents as LAS holds them in SAP DMS (read only; the backend asks LAS for the signed-in customer only):
// { onboarded, documents: [{ id, docType, typeLabel, fileName, mimeType, size, version, uploadedOn, changedOn, heldBy }] }.
export async function getMyLasDocuments() {
  const response = await authFetch('/vendors/me/las-documents')
  const body = await response.json().catch(() => null)
  if (!response.ok) throw new Error(body?.error || 'Unable to load your documents.')
  return { onboarded: Boolean(body?.onboarded), documents: Array.isArray(body?.documents) ? body.documents : [] }
}

// Which onboarding documents LAS has copied into its records: { available, transfers: { [blob_name]: { status, transferred_at } } }.
export async function getMyDocumentTransfers() {
  const response = await authFetch('/vendors/me/document-transfers')
  const body = await response.json().catch(() => null)
  if (!response.ok) throw new Error(body?.error || 'Unable to load your documents.')
  return { available: body?.available !== false, transfers: body?.transfers || {} }
}

// The customer's document change requests: { requests: [...], allowed, reason }.
export async function getMyDocumentChanges() {
  const response = await authFetch('/vendors/me/document-changes')
  const body = await response.json().catch(() => null)
  if (!response.ok) throw new Error(body?.error || 'Unable to load your document requests.')
  return { requests: Array.isArray(body?.requests) ? body.requests : [], allowed: Boolean(body?.allowed), reason: body?.reason || '' }
}

// Sends a document to our team to add or replace ({ docType, file, replaces?, note? }); resolves to the new request.
export async function requestDocumentChange({ docType, file, replaces, note }) {
  const formData = new FormData()
  formData.append('doc_type', docType)
  formData.append('file', file)
  if (replaces) formData.append('replaces', replaces)
  if (note) formData.append('note', note)
  let response
  try {
    response = await authFetch('/vendors/me/document-changes', { method: 'POST', body: formData })
  } catch {
    throw new Error('Unable to send the document. Please check your connection and try again.')
  }
  const body = await response.json().catch(() => null)
  if (!response.ok) throw new Error(body?.error || 'Unable to send the document. Please try again.')
  return body
}

// The file staged with one of the customer's document change requests, as a Blob.
export async function fetchDocumentChangeBlob(id) {
  let response
  try {
    response = await authFetch(`/vendors/me/document-changes/${encodeURIComponent(id)}/content`)
  } catch {
    throw new Error('Unable to load the document. Please check your connection and try again.')
  }
  if (!response.ok) {
    const body = await response.json().catch(() => null)
    throw new Error(body?.error || 'Unable to load the document right now.')
  }
  return response.blob()
}

// One LAS-held document's file as a Blob, fetched with the token (no token in a URL).
export async function fetchLasDocumentBlob(id, disposition = 'inline') {
  let response
  try {
    response = await authFetch(`/vendors/me/las-documents/${encodeURIComponent(id)}/content?${new URLSearchParams({ disposition })}`)
  } catch {
    throw new Error('Unable to load the document. Please check your connection and try again.')
  }
  if (!response.ok) {
    const body = await response.json().catch(() => null)
    throw new Error(body?.error || 'Unable to load the document right now.')
  }
  return response.blob()
}

// The sign-in security check, made and checked by the server (login_captcha.py): { captcha_id, image } where image is a
// PNG data URL. The code itself never reaches the browser; each id is good for one sign-in attempt and a few minutes.
