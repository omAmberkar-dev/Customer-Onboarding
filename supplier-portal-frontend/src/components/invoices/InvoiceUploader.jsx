import { useRef, useState } from 'react'
import { AlertCircle, Paperclip, UploadCloud, X } from 'lucide-react'
import { formatFileSize } from '../../utils/formatters'

const MAX_SIZE = 10 * 1024 * 1024

export default function InvoiceUploader({ onFiles, error, onDismissError }) {
  const inputRef = useRef(null)
  const [queue, setQueue] = useState([])
  const [dragActive, setDragActive] = useState(false)
  const [validationError, setValidationError] = useState('')

  const addToQueue = (fileList) => {
    const files = Array.from(fileList || [])
    const valid = files.filter((file) => (file.type === 'application/pdf' || file.name.toLowerCase().endsWith('.pdf')) && file.size <= MAX_SIZE)
    if (valid.length) {
      setQueue((current) => [
        ...current,
        ...valid.map((file) => ({ id: `${file.name}-${file.size}-${file.lastModified}-${Math.random()}`, file })),
      ])
    }
    setValidationError(valid.length !== files.length ? 'Some files were skipped. Only PDF files up to 10MB are accepted.' : '')
  }

  const handleUpload = () => {
    if (!queue.length) return
    onFiles(queue.map((item) => item.file))
    setQueue([])
  }

  return (
    <section className="rounded-[10px] border border-[#e6ebf2] bg-white px-4 py-3 shadow-[0_1px_2px_rgb(11_55_104/0.06),0_2px_6px_rgb(11_55_104/0.05)] sm:px-5">
      <div className="mb-2.5 flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-2">
          <span className="size-1 rounded-full bg-[#1265c8]" />
          <h1 className="text-[12px] font-extrabold uppercase tracking-[0.055em] text-[#637690]">Invoice Upload</h1>
          <span className="grid min-w-5 place-items-center rounded-full bg-[#f4f7fb] px-1.5 py-0.5 text-[11px] font-bold text-[#1265c8]">{queue.length}</span>
        </div>
        {/* index.css sets `font: inherit` on buttons, so size/weight come from this wrapper. */}
        <div className="flex items-center gap-2 text-xs font-bold">
          <button
            type="button"
            onClick={handleUpload}
            disabled={!queue.length}
            className="inline-flex h-8 items-center gap-2 rounded-lg bg-[#1265c8] px-3.5 text-xs font-bold text-white transition hover:bg-[#0e50a1] disabled:cursor-not-allowed disabled:bg-slate-200 disabled:text-slate-400"
          >
            <UploadCloud size={14} /> Upload All {queue.length}
          </button>
          <button
            type="button"
            onClick={() => inputRef.current?.click()}
            className="inline-flex h-8 items-center gap-2 rounded-lg border border-[#3f8fe0] bg-white px-3.5 text-xs font-bold text-[#1265c8] transition hover:bg-[#eaf3ff]"
          >
            <Paperclip size={14} /> Add Invoices
          </button>
        </div>
      </div>

      <input ref={inputRef} type="file" accept="application/pdf,.pdf" multiple className="hidden" onChange={(event) => { addToQueue(event.target.files); event.target.value = '' }} />

      <div
        role="button"
        tabIndex={0}
        onClick={() => inputRef.current?.click()}
        onKeyDown={(event) => { if (event.key === 'Enter' || event.key === ' ') inputRef.current?.click() }}
        onDragOver={(event) => { event.preventDefault(); setDragActive(true) }}
        onDragLeave={() => setDragActive(false)}
        onDrop={(event) => { event.preventDefault(); setDragActive(false); addToQueue(event.dataTransfer.files) }}
        className={`flex min-h-16 cursor-pointer flex-wrap items-center justify-center gap-x-3 gap-y-1 rounded-lg border border-dashed px-3 py-2 text-center transition ${dragActive ? 'border-brand-500 bg-[#eaf3ff]' : 'border-[#e6ebf2] bg-[#fafcfe] hover:border-[#b7d4f5] hover:bg-[#eaf3ff]/40'}`}
      >
        <UploadCloud size={20} className="text-[#8a94a6]" />
        <p className="text-[13px] font-bold text-[#3d5068]">Click or drag PDF files here</p>
        <p className="text-[11px] text-[#637690]">PDF only — max 10MB per file</p>
      </div>

      {queue.length > 0 && (
        <div className="mt-2 grid gap-1.5">
          {queue.map((item) => (
            <div key={item.id} className="flex items-center gap-3 rounded-lg border border-[#e6ebf2] bg-white px-3 py-1.5">
              <p className="min-w-0 flex-1 truncate text-[13px] font-bold text-[#22354c]">{item.file.name}</p>
              <span className="shrink-0 text-xs font-medium text-[#637690]">{formatFileSize(item.file.size)}</span>
              <button type="button" onClick={() => setQueue((current) => current.filter((file) => file.id !== item.id))} aria-label={`Remove ${item.file.name}`} className="grid size-6 shrink-0 place-items-center rounded-md text-red-500 transition hover:bg-red-50"><X size={14} /></button>
            </div>
          ))}
        </div>
      )}

      {(error || validationError) && (
        <div role="alert" className="mt-3 flex items-center justify-between gap-3 rounded-md border border-red-200 bg-red-50 px-3 py-2 text-xs text-red-800">
          <span className="flex items-center gap-2"><AlertCircle size={14} /> {error || validationError}</span>
          <button type="button" onClick={() => { setValidationError(''); onDismissError?.() }}><span className="font-bold">Dismiss</span></button>
        </div>
      )}
    </section>
  )
}
