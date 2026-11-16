import { useEffect, useMemo, useState } from 'react'
import { createPortal } from 'react-dom'
import { X } from 'lucide-react'
import Loader from '../common/Loader'
import { requestDocumentChange } from '../../api/vendorApi'
import { DOCUMENT_ACCEPT, documentProblem, documentTypes } from '../../data/documentTypes'
import { PORTAL_TO_LAS_TYPE } from '../../data/lasDocumentTypes'

const field = 'mt-1 block w-full rounded-lg border border-[#c2cdda] bg-white px-3 py-2 text-[13px] text-navy-950 focus:border-brand-600 focus:outline-none focus:ring-2 focus:ring-brand-600/20'

// Request document change: the customer picks a type, says whether it replaces one of the documents LAS holds or is a new
// one, and attaches the file. It goes to our team for review (maker, then a different checker); nothing changes until the
// checker approves. `lasDocuments` are the rows LAS holds ({ id, docType, typeLabel, name }); `initial` presets the form
// ({ docType, replaces }) when the customer chose Replace on a document. Rendered only while open, so each opening starts afresh.
export default function DocumentChangeDialog({ initial, lasDocuments = [], onClose, onSent }) {
  const [docType, setDocType] = useState(initial?.docType || '')
  const [replaces, setReplaces] = useState(initial?.replaces || '')
  const [file, setFile] = useState(null)
  const [note, setNote] = useState('')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)

  useEffect(() => {
    const onKey = (event) => { if (event.key === 'Escape' && !busy) onClose() }
    document.addEventListener('keydown', onKey)
    return () => document.removeEventListener('keydown', onKey)
  }, [busy, onClose])

  const candidates = useMemo(() => lasDocuments.filter((d) => d.docType === PORTAL_TO_LAS_TYPE[docType]), [lasDocuments, docType])

  const pick = (event) => {
    const picked = event.target.files?.[0] || null
    const problem = picked ? documentProblem(picked) : ''
    setError(problem)
    setFile(problem ? null : picked)
  }
  const submit = async (event) => {
    event.preventDefault()
    if (!docType) return setError('Choose the document type.')
    if (!file) return setError('Attach the file.')
    setBusy(true)
    setError('')
    try {
      const sent = await requestDocumentChange({ docType, file, replaces, note: note.trim() })
      onSent(sent)
    } catch (err) {
      setError(err.message || 'Unable to send the document. Please try again.')
      setBusy(false)
    }
  }

  return createPortal(
    <div className="fixed inset-0 z-50 grid place-items-center bg-navy-950/55 p-4 backdrop-blur-[2px]" role="presentation" onMouseDown={(e) => e.target === e.currentTarget && !busy && onClose()}>
      <form onSubmit={submit} noValidate className="w-full max-w-md overflow-hidden rounded-xl border border-slate-200 bg-white shadow-2xl" role="dialog" aria-modal="true" aria-labelledby="doc-change-title">
        <header className="flex items-center justify-between gap-3 border-b border-[#b3c3e4] bg-[#eef2fb] px-5 py-3">
          <h2 id="doc-change-title" className="text-sm font-extrabold text-navy-950">Request document change</h2>
          <button type="button" onClick={onClose} disabled={busy} aria-label="Close" className="grid size-8 place-items-center rounded-lg text-slate-600 hover:bg-white"><X size={16} /></button>
        </header>
        <div className="grid gap-3 px-5 py-4 text-[13px]">
          <p className="text-xs text-slate-600">Our team reviews every document before it replaces or joins the ones we hold. You can follow the request on this page.</p>
          <label className="font-semibold text-navy-900">Document type
            <select className={field} value={docType} onChange={(e) => { setDocType(e.target.value); setReplaces('') }} disabled={busy}>
              <option value="">Choose…</option>
              {documentTypes.map((t) => <option key={t.key} value={t.key}>{t.label}</option>)}
            </select>
          </label>
          {candidates.length > 0 && (
            <label className="font-semibold text-navy-900">Replaces
              <select className={field} value={replaces} onChange={(e) => setReplaces(e.target.value)} disabled={busy}>
                <option value="">Add as a new document</option>
                {candidates.map((d) => <option key={d.id} value={d.id}>{d.name}</option>)}
              </select>
            </label>
          )}
          <label className="font-semibold text-navy-900">File (PDF, JPG or PNG, up to 5 MB)
            <input type="file" accept={DOCUMENT_ACCEPT} onChange={pick} disabled={busy} className="mt-1 block w-full text-xs" />
          </label>
          <label className="font-semibold text-navy-900">Note for our team (optional)
            <textarea className={field} rows={2} maxLength={500} value={note} onChange={(e) => setNote(e.target.value)} disabled={busy} />
          </label>
          {error && <p role="alert" className="rounded-lg border border-red-200 bg-red-50 px-3 py-2 text-xs font-semibold text-red-700">{error}</p>}
        </div>
        <footer className="flex justify-end gap-2 border-t border-slate-200 px-5 py-3">
          <button type="button" onClick={onClose} disabled={busy} className="min-h-9 rounded-lg border border-[#c2cdda] bg-white px-3 text-[12.5px] font-semibold text-navy-900 hover:bg-[#eef2fb]">Cancel</button>
          <button type="submit" disabled={busy} className="inline-flex min-h-9 items-center gap-1.5 rounded-lg bg-brand-600 px-3 text-[12.5px] font-semibold text-white hover:bg-brand-700 disabled:opacity-60">{busy && <Loader />} Send for review</button>
        </footer>
      </form>
    </div>,
    document.body,
  )
}
