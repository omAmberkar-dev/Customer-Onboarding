import { useEffect, useMemo, useState } from 'react'
import { Download, ExternalLink, FileImage, FileText, FolderOpen } from 'lucide-react'
import { fetchLasDocumentBlob, fetchMyDocumentBlob, getMyDocuments, getMyLasDocuments } from '../../api/vendorApi'
import { lasTypeLabel, PREVIEWABLE_TYPES } from '../../data/lasDocumentTypes'
import { documentPreviewItems, isImageName } from '../../utils/documentPreview'
import { formatFileSize } from '../../utils/formatters'
import { SkeletonDocument, SkeletonList, SkeletonRegion } from '../common/Skeleton'

const LINK_XS_BOLD = { fontSize: '0.75rem', lineHeight: '1rem', fontWeight: 600 }
export const LAS_UNAVAILABLE = 'Documents Held by LAS Can’t Be Shown Right Now. Please Try Again Later.'

// A document LAS holds in SAP DMS, as a row of this list (read only: viewed or downloaded, never changed here).
const lasItem = (doc) => ({
  id: `las:${doc.id}`, lasId: doc.id, typeLabel: lasTypeLabel(doc.docType, doc.typeLabel), name: doc.fileName, size: doc.size,
  heldBy: 'LAS', previewable: PREVIEWABLE_TYPES.includes(doc.mimeType),
})

// The supporting documents the vendor uploaded (PAN, Aadhaar, GSTIN, bank proof, CIN, other), and the ones LAS holds for them in
// SAP (once onboarded), in the vendor record popup: a list on the left and the selected one previewed on the right. Issued
// agreements are not listed here; they have their own Agreement page. LAS being unreachable never hides the uploaded ones.
export default function VendorDocumentsTab() {
  const [documents, setDocuments] = useState(null)
  const [failed, setFailed] = useState(false)
  const [las, setLas] = useState({ documents: [], error: '', loading: true })
  const [selectedId, setSelectedId] = useState(null)

  useEffect(() => {
    let ignore = false
    getMyDocuments()
      .then((grouped) => { if (!ignore) setDocuments(grouped) })
      .catch(() => { if (!ignore) setFailed(true) })
    getMyLasDocuments()
      .then((body) => { if (!ignore) setLas({ documents: body?.documents || [], error: '', loading: false }) })
      .catch(() => { if (!ignore) setLas({ documents: [], error: LAS_UNAVAILABLE, loading: false }) })
    return () => { ignore = true }
  }, [])

  const items = useMemo(() => [
    ...documentPreviewItems({}, documents || {}).filter((item) => item.blobName),
    ...las.documents.map(lasItem),
  ], [documents, las.documents])
  const selected = items.find((item) => item.id === selectedId) ?? items[0]

  if (failed && !las.loading && las.documents.length === 0) return <Message icon={<FolderOpen size={26} />} title="Could Not Load Supporting Documents" detail="Please close this window and try again." />
  if ((documents === null && !failed) || las.loading) return <SkeletonRegion label="Loading Supporting Documents…" className="p-3"><SkeletonList rows={4} /></SkeletonRegion>
  if (items.length === 0) return <Message icon={<FolderOpen size={26} />} title="No Supporting Documents Uploaded" detail={las.error || 'No documents were attached to your application.'} />

  return (
    <div className="grid h-full gap-3.5 md:grid-cols-[260px_minmax(0,1fr)]">
      <ul className="flex max-h-40 min-h-0 flex-col gap-2 overflow-y-auto md:max-h-none" aria-label="Supporting Documents">
        {(las.error || failed) && <li role="status" className="rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-xs text-amber-900">{failed ? 'Your uploaded documents can’t be shown right now.' : las.error}</li>}
        {items.map((item) => {
          const active = item.id === selected?.id
          const Icon = isImageName(item.name) ? FileImage : FileText
          return (
            <li key={item.id}>
              <button
                type="button"
                onClick={() => setSelectedId(item.id)}
                className={`flex w-full items-start gap-2.5 rounded-lg border px-3 py-2.5 text-left transition ${active ? 'border-[#0f56c7] bg-[#f4f8fc]' : 'border-[#dce5ef] bg-white hover:bg-[#f7fafd]'}`}
              >
                <Icon size={16} className={`mt-0.5 shrink-0 ${active ? 'text-[#0f56c7]' : 'text-[#5b708c]'}`} />
                <span className="min-w-0">
                  <span className="block text-[13px] font-semibold text-[#243e58]">{item.typeLabel}</span>
                  <span className="block truncate text-xs text-[#5b708c]" title={item.name}>{item.name}</span>
                  {item.size ? <span className="block text-[11px] text-[#5b708c]">{formatFileSize(item.size)}</span> : null}
                  {item.heldBy === 'LAS' && <span className="mt-1 inline-block rounded-full bg-[#e8f1fc] px-2 py-0.5 text-[10.5px] font-bold text-[#0f56c7]">Held by LAS</span>}
                </span>
              </button>
            </li>
          )
        })}
      </ul>
      {selected && <Preview key={selected.id} item={selected} />}
    </div>
  )
}

// Saves a LAS-held file under its own name.
async function downloadLas(item) {
  const url = URL.createObjectURL(await fetchLasDocumentBlob(item.lasId, 'attachment'))
  const link = document.createElement('a')
  link.href = url
  link.download = item.name || `document-${item.lasId}`
  document.body.appendChild(link)
  link.click()
  link.remove()
  URL.revokeObjectURL(url)
}

function Preview({ item }) {
  if (item.lasId && !item.previewable) return <NoPreview item={item} />
  return <FilePreview item={item} />
}

// A LAS-held file a browser would not show safely (not a PDF or an image): offered as a download only.
function NoPreview({ item }) {
  const [error, setError] = useState('')
  const save = () => { setError(''); downloadLas(item).catch((err) => setError(err?.message || 'Unable to Download the Document.')) }
  return (
    <div className="flex min-h-[260px] flex-col items-center justify-center gap-2 rounded-lg border border-[#dce5ef] px-4 text-center text-xs text-[#5b708c]">
      <p className="text-[13px] font-semibold text-[#243e58]">{item.typeLabel} — {item.name}</p>
      <p>This File Can’t Be Previewed Here.</p>
      <button type="button" onClick={save} className="inline-flex items-center gap-1.5 font-semibold text-[#0f56c7] hover:underline"><Download size={13} /> Download</button>
      {error && <p role="alert" className="font-semibold text-red-700">{error}</p>}
    </div>
  )
}

function FilePreview({ item }) {
  const [state, setState] = useState({ url: '', error: '', loading: true })

  useEffect(() => {
    let ignore = false
    let created = ''
    ;(item.lasId ? fetchLasDocumentBlob(item.lasId) : fetchMyDocumentBlob(item.blobName))
      .then((blob) => {
        if (ignore) return
        created = URL.createObjectURL(blob)
        setState({ url: created, error: '', loading: false })
      })
      .catch((err) => { if (!ignore) setState({ url: '', error: err?.message || 'Preview Unavailable', loading: false }) })
    return () => {
      ignore = true
      if (created) URL.revokeObjectURL(created)
    }
  }, [item.blobName, item.lasId])

  return (
    <div className="flex min-h-0 flex-col overflow-hidden rounded-lg border border-[#dce5ef]">
      <div className="flex items-center justify-between gap-3 border-b border-[#dce5ef] px-3.5 py-2.5">
        <p className="min-w-0 truncate text-[13px] font-semibold text-[#243e58]">{item.typeLabel} — {item.name}</p>
        {state.url && (
          <a href={state.url} target="_blank" rel="noreferrer" style={LINK_XS_BOLD} className="inline-flex shrink-0 items-center gap-1.5 text-[#0f56c7] hover:underline">
            <ExternalLink size={13} /> Open in new tab
          </a>
        )}
      </div>
      <div className="flex min-h-[260px] flex-1 items-center justify-center bg-[#f7fafd]">
        {state.loading ? <SkeletonRegion label="Loading the document…" className="w-full p-4"><SkeletonDocument /></SkeletonRegion> : state.error ? (
          <p className="px-4 text-center text-xs text-[#5b708c]">{state.error}</p>
        ) : isImageName(item.name) ? (
          <img src={state.url} alt={item.name} className="max-h-full max-w-full object-contain" />
        ) : (
          <iframe src={state.url} title={item.name} className="size-full min-h-[340px] border-0 bg-white" />
        )}
      </div>
    </div>
  )
}

function Message({ icon, title, detail }) {
  return (
    <div className="flex h-full min-h-[260px] flex-col items-center justify-center gap-2 px-4 text-center text-[#5b708c]">
      {icon}
      <p className="text-[13px] font-semibold text-[#243e58]">{title}</p>
      {detail && <p className="max-w-xs text-xs">{detail}</p>}
    </div>
  )
}
