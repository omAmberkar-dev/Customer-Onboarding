import { useEffect, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import { AlertCircle, CheckCircle2, Columns2, FileText, LoaderCircle, Trash2, Upload, UploadCloud, X } from 'lucide-react'
import { getInvoiceReturnReasons, replaceInvoice } from '../../api/vendorApi'
import { CompareOverlay } from './InvoiceCompare'
import { loadInvoicePdfUrl } from './invoicePdf'
import useDialogFocus from '../../hooks/useDialogFocus'

// The global `button { font: inherit }` rule beats Tailwind's font utilities (they are layered), so button text sizes are set inline.
const BTN_XS_BOLD = { fontSize: '0.75rem', lineHeight: '1rem', fontWeight: 600 }
const BTN_11_SEMI = { fontSize: '0.6875rem', lineHeight: '1rem', fontWeight: 600 }

const ACCEPTED = ['.pdf', '.png', '.jpg', '.jpeg']
const MAX_SIZE = 10 * 1024 * 1024

const formatSize = (bytes) => (bytes >= 1024 * 1024 ? `${(bytes / (1024 * 1024)).toFixed(1)} MB` : `${Math.max(1, Math.round(bytes / 1024))} KB`)

// Shown to the vendor for an invoice that was sent back: what needs correcting, and the upload of the corrected file.
// The same invoice is overwritten from the new file and goes back for approval. `onReplaced` may return a promise
// (the list refreshing): the dialog stays open, with a spinner, until it settles.
export default function ReplaceInvoiceModal({ invoice, onClose, onReplaced, onFinished }) {
  const [reasons, setReasons] = useState(null)
  const [loading, setLoading] = useState(true)
  const [file, setFile] = useState(null)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const [done, setDone] = useState(false)
  const [dragging, setDragging] = useState(false)
  // The invoice being replaced, loaded only when the user asks to compare it with the new file.
  const [compare, setCompare] = useState(null)
  const input = useRef(null)
  const dialogRef = useRef(null)
  useDialogFocus({ open: true, dialogRef, onClose, busy })

  useEffect(() => {
    let ignore = false
    getInvoiceReturnReasons(invoice.id)
      .then((data) => { if (!ignore) setReasons(data) })
      .catch((e) => { if (!ignore) setError(e.message) })
      .finally(() => { if (!ignore) setLoading(false) })
    return () => { ignore = true }
  }, [invoice.id])

  const openCompare = async () => {
    setCompare({ loading: true, url: '' })
    try {
      setCompare({ loading: false, url: await loadInvoicePdfUrl(invoice) })
    } catch {
      setCompare({ loading: false, url: '' })
    }
  }
  const closeCompare = () => {
    if (compare?.url?.startsWith('blob:')) URL.revokeObjectURL(compare.url)
    setCompare(null)
  }

  const choose = (chosen) => {
    if (!chosen) return
    if (!ACCEPTED.some((ext) => chosen.name.toLowerCase().endsWith(ext))) { setError('Please Choose a PDF, PNG or JPG File.'); return }
    if (chosen.size > MAX_SIZE) { setError('The File Is Larger Than 10 MB.'); return }
    setError('')
    setFile(chosen)
  }

  const submit = async () => {
    if (!file) return
    setBusy(true)
    setError('')
    try {
      await replaceInvoice(invoice.id, file)
      await onReplaced()
      setDone(true)
    } catch (e) {
      setError(e.message || 'Unable to Replace the Invoice.')
    } finally {
      setBusy(false)
    }
  }

  const items = (reasons?.items ?? []).filter((item) => !item.fixed)
  return createPortal(
    <div className="fixed inset-0 z-[1000] flex items-center justify-center bg-slate-950/50 p-4" role="presentation">
      <section ref={dialogRef} tabIndex={-1} className="relative flex max-h-[90dvh] w-full max-w-lg flex-col overflow-hidden rounded-xl bg-white shadow-2xl outline-none" role="dialog" aria-modal="true" aria-labelledby="replace-invoice-title">
        <header className="flex items-start justify-between gap-3 border-b-2 border-[#3f8fe0] bg-[#e8f1fc] px-5 py-3.5">
          <div className="flex min-w-0 items-center gap-3">
            <span className="grid size-10 shrink-0 place-items-center rounded-lg bg-[#d3e7fa] text-[#5b708c]"><FileText size={18} /></span>
            <div className="min-w-0">
              <p className="text-[9px] font-bold uppercase tracking-[0.16em] text-[#5b708c]">Invoice Needs Correction</p>
              <h2 id="replace-invoice-title" className="truncate text-[17px] font-bold text-[#243e58]">{invoice.invoice_number || invoice.name}</h2>
            </div>
          </div>
          <button type="button" onClick={done ? onFinished : onClose} disabled={busy} aria-label="Close" className="grid size-8 shrink-0 place-items-center rounded-full bg-white/80 text-[#5b708c] transition hover:bg-white hover:text-[#243e58]"><X size={18} /></button>
        </header>

        <div className="space-y-3 overflow-y-auto px-5 py-4 text-xs">
          <div>
            <p className="mb-2 text-[11px] font-bold uppercase tracking-[0.04em] text-[#3d5068]">What to Fix</p>
            {loading ? <LoaderCircle size={16} className="animate-spin text-[#1769e8]" />
              : items.length === 0 && !reasons?.overall_remark ? <p className="text-[#5b708c]">Please check the invoice and upload a corrected copy.</p>
                : (
                  <div className="space-y-1.5">
                    {items.map((item) => (
                      <div key={item.item_id ?? `${item.field_label}-${item.reason_label}`} className="rounded-lg border border-red-200 border-l-[3px] border-l-red-500 bg-red-50/50 px-3 py-2">
                        <p className="text-[#7a2a2a]"><span className="font-bold">{item.field_label}</span> · {item.reason_label}</p>
                        {item.remark && <p className="mt-0.5 text-[#5b708c]">{item.remark}</p>}
                      </div>
                    ))}
                    {reasons?.overall_remark && <p className="whitespace-pre-wrap pt-1 text-[#3d5068]">{reasons.overall_remark}</p>}
                  </div>
                )}
          </div>

          <div>
            <p className="mb-2 text-[11px] font-bold uppercase tracking-[0.04em] text-[#3d5068]">Corrected Invoice</p>
            <input ref={input} type="file" accept={ACCEPTED.join(',')} className="hidden" onChange={(event) => { choose(event.target.files?.[0]); event.target.value = '' }} />
            {file ? (
              <div className="flex items-center gap-3 rounded-md border border-[#b7d4f5] bg-[#f7fafd] px-3 py-2.5">
                <span className="grid size-9 shrink-0 place-items-center rounded-md bg-[#d3e7fa] text-[#5b708c]"><FileText size={17} /></span>
                <div className="min-w-0 flex-1">
                  <button type="button" title="Open the New File in a New Tab" onClick={() => window.open(URL.createObjectURL(file), '_blank', 'noopener')} className="block max-w-full truncate text-left text-[13px] font-semibold text-[#0f56c7] hover:underline" style={BTN_XS_BOLD}>{file.name}</button>
                  <p className="mt-0.5 text-[11px] text-[#5b708c]">{formatSize(file.size)}</p>
                </div>
<button type="button" onClick={() => input.current?.click()} disabled={busy} className="shrink-0 rounded-md border border-[#b7d4f5] bg-white px-2.5 py-1 text-[11px] font-semibold text-[#0f56c7] transition hover:bg-[#e8f1fc] disabled:opacity-50" style={BTN_11_SEMI}>Change</button>
                <button type="button" onClick={() => { setFile(null); setError('') }} disabled={busy} title="Remove File" aria-label="Remove File" className="grid size-7 shrink-0 place-items-center rounded-md border border-[#c5d5e5] bg-white text-[#c53b3b] transition hover:bg-[#e8f1fc] disabled:opacity-50"><Trash2 size={13} /></button>
              </div>
            ) : (
              <button
                type="button"
                onClick={() => input.current?.click()}
                onDragOver={(event) => { event.preventDefault(); setDragging(true) }}
                onDragLeave={() => setDragging(false)}
                onDrop={(event) => { event.preventDefault(); setDragging(false); choose(event.dataTransfer.files?.[0]) }}
                className={`flex w-full flex-col items-center gap-1.5 rounded-lg border border-dashed px-4 py-4 text-center transition ${dragging ? 'border-[#1769e8] bg-[#e8f1fc]' : 'border-[#b7d4f5] bg-[#fafcfe] hover:border-[#1769e8] hover:bg-[#e8f1fc]/50'}`}
              >
                <UploadCloud size={22} className="text-[#1769e8]" />
                <span className="text-[13px] font-bold text-[#243e58]">Click or Drag the Corrected Invoice Here</span>
                <span className="text-[11px] text-[#5b708c]">PDF, PNG or JPG — Max 10 MB</span>
              </button>
            )}
            <p className="mt-2 text-[11px] text-[#5b708c]">Your Invoice Is Read Again, Its Details Are Overwritten and It Goes Back for Approval.</p>
          </div>

          {error && <p className="flex items-start gap-1.5 font-medium text-red-600"><AlertCircle size={14} className="mt-px shrink-0" />{error}</p>}
        </div>

        <footer className="flex items-center gap-2.5 border-t border-[#dce5ef] bg-[#fafcfe] px-5 py-3">
          <button type="button" onClick={openCompare} disabled={busy || !file} title={file ? 'See the Current Invoice Next to the New File' : 'Choose a File First'} className="mr-auto inline-flex h-8 items-center gap-2 rounded-md border border-[#b7d4f5] bg-white px-3.5 text-xs font-semibold text-[#0f56c7] transition hover:bg-[#e8f1fc] disabled:opacity-50" style={BTN_XS_BOLD}><Columns2 size={14} /> Compare</button>
          <button type="button" onClick={onClose} disabled={busy} className="inline-flex h-8 items-center rounded-md border border-[#b7d4f5] bg-white px-3.5 text-xs font-semibold text-[#0f56c7] transition hover:bg-[#e8f1fc] disabled:opacity-50" style={BTN_XS_BOLD}>Cancel</button>
          <button type="button" onClick={submit} disabled={!file || busy} className="inline-flex h-8 items-center gap-2 rounded-md bg-[#0f56c7] px-3.5 text-xs font-semibold text-white transition hover:bg-[#0f56c7] disabled:opacity-50" style={BTN_XS_BOLD}>
            <Upload size={14} /> Overwrite invoice
          </button>
        </footer>

        {compare && file && <CompareOverlay invoice={invoice} currentUrl={compare.url} loading={compare.loading} file={file} invoiceNumber={invoice.invoice_number || invoice.name} onClose={closeCompare} onOverwrite={() => { closeCompare(); submit() }} />}
        {done && (
          <div className="absolute inset-0 z-10 flex flex-col items-center justify-center gap-3 bg-white px-4 text-center" role="status" aria-live="polite">
            <span className="grid size-14 place-items-center rounded-full bg-emerald-50 text-emerald-600"><CheckCircle2 size={34} /></span>
            <p className="text-base font-bold text-[#243e58]">Invoice Replaced Successfully</p>
            <p className="max-w-sm text-xs leading-5 text-[#5b708c]">We Have Read Your New File and Updated the Invoice&apos;s Details. It Has Been Sent Back for Approval, So It No Longer Needs Correction.</p>
            <button type="button" onClick={onFinished} className="mt-2 inline-flex h-8 items-center rounded-md bg-[#0f56c7] px-3.5 text-xs font-semibold text-white transition hover:bg-[#0f56c7]" style={BTN_XS_BOLD}>Done</button>
          </div>
        )}
        {busy && (
          <div className="absolute inset-0 z-10 flex flex-col items-center justify-center gap-3 bg-white/85 backdrop-blur-[1px]" role="status" aria-live="polite">
            <LoaderCircle size={32} className="animate-spin text-[#1769e8]" />
            <p className="text-sm font-bold text-[#243e58]">Replacing Your Invoice…</p>
            <p className="max-w-xs text-center text-xs text-[#5b708c]">The New File Is Being Read and the Invoice Details Are Being Updated. Please Keep This Window Open.</p>
          </div>
        )}
      </section>
    </div>,
    document.body,
  )
}
