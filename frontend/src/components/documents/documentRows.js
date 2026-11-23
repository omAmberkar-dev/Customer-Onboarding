import { documentTypes } from '../../data/documentTypes'
import { lasTypeLabel, PREVIEWABLE_TYPES } from '../../data/lasDocumentTypes'

// The status chips of the Documents page: where each document is, in the customer's words.
export const CHIPS = {
  pendingTransfer: { label: 'Pending transfer', tone: 'pending' },
  inLas: { label: 'In LAS', tone: 'success' },
  changePending: { label: 'Change pending', tone: 'review' },
  returned: { label: 'Returned', tone: 'returned' },
  rejected: { label: 'Rejected', tone: 'failed' },
}
const OPEN = ['update requested', 'sent for approval']
export const isOpenChange = (request) => OPEN.includes(request.status)

export function changeChip(request) {
  if (isOpenChange(request)) return CHIPS.changePending
  if (request.status === 'returned') return CHIPS.returned
  if (request.status === 'rejected') return CHIPS.rejected
  return CHIPS.inLas // approved: LAS has written it
}

const portalLabel = (key) => documentTypes.find((t) => t.key === key)?.label || key

// One list of the customer's documents: those LAS holds (In LAS, or Change pending while a request replaces one) and the
// ones uploaded with the application that LAS has not taken in yet (Pending transfer). An uploaded file LAS has taken in is
// shown once, as LAS's, unless LAS's list could not be read.
// uploaded: { [type]: [{ original_name, size, blob_name }] }; las: [{ id, docType, typeLabel, fileName, mimeType, size }] or
// null when unavailable; transfers: { [blob_name]: { status } }; requests: the change requests.
export function documentRows({ uploaded, las, transfers, requests }) {
  const replacing = new Set((requests || []).filter((r) => isOpenChange(r) && r.replaces).map((r) => String(r.replaces)))
  const rows = (las || []).map((d) => ({
    key: `las:${d.id}`, source: 'las', id: String(d.id), docType: d.docType, typeLabel: lasTypeLabel(d.docType, d.typeLabel),
    name: d.fileName, size: d.size, previewable: PREVIEWABLE_TYPES.includes(d.mimeType),
    chip: replacing.has(String(d.id)) ? CHIPS.changePending : CHIPS.inLas,
  }))
  for (const [type, files] of Object.entries(uploaded || {})) {
    for (const file of files || []) {
      if (!file.blob_name) continue
      const moved = transfers?.[file.blob_name]?.status === 'transferred'
      if (moved && las) continue
      rows.push({
        key: `up:${file.blob_name}`, source: 'portal', id: file.blob_name, docType: type, typeLabel: portalLabel(type),
        name: file.original_name, size: file.size, previewable: true, chip: moved ? CHIPS.inLas : CHIPS.pendingTransfer,
      })
    }
  }
  return rows
}
