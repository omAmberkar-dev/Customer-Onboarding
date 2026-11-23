import { useState } from 'react'
import { Download, Eye } from 'lucide-react'
import Loader from '../common/Loader'
import { downloadLoanDocument } from '../../api/vendorApi'

const BTN = 'inline-grid size-10 place-items-center sm:size-8 rounded-lg border border-[#c5d5e5] bg-white text-navy-900 transition hover:border-brand-600 hover:bg-[#e8f1fc] hover:text-brand-700 focus:outline-none focus-visible:ring-2 focus-visible:ring-brand-600/40 disabled:opacity-50'

// A small View and Download pair for one PDF, to sit in a table row (Notification Center, Drawdowns): View opens it in the viewer
// (onView gets `doc`), Download saves it. `doc` is what LoanDocumentDialog takes: { kind, id, title, fileName } for a loan document
// LAS rebuilds, or with its own `load` / `download` for a PDF kept with a notification. View and download only: nothing changes it.
export default function DocumentButtons({ doc, onView }) {
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  if (!doc) return null
  const save = async () => {
    setBusy(true)
    setError('')
    try { await (doc.download ? doc.download() : downloadLoanDocument(doc.kind, doc.id, doc.fileName)) } catch (err) { setError(err?.message || 'Unable to Download the Document.') } finally { setBusy(false) }
  }
  return (
    <span className="inline-flex items-center gap-1.5 align-middle sm:gap-1">
      <button type="button" className={BTN} onClick={() => onView(doc)} title={`View ${doc.title}`} aria-label={`View ${doc.title}`}><Eye size={14} aria-hidden="true" /></button>
      <button type="button" className={BTN} onClick={save} disabled={busy} title={`Download ${doc.title}`} aria-label={`Download ${doc.title}`}>{busy ? <Loader /> : <Download size={14} aria-hidden="true" />}</button>
      {error && <span role="alert" className="sr-only">{error}</span>}
    </span>
  )
}
