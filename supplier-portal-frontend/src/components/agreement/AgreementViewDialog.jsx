import { useEffect, useRef } from 'react'
import { createPortal } from 'react-dom'
import { X } from 'lucide-react'
import AgreementPdfViewer from './AgreementPdfViewer'

// A large in-page dialog showing one PDF: an agreement (`source`, from agreementSource) or a fetched blob: URL (`url`,
// the signed-copy preview). `footer` adds actions under it. Escape and the close button close it.
export default function AgreementViewDialog({ open, title, eyebrow = 'Customer Agreement', source = null, url = '', onDownload = null, onClose, footer = null }) {
  const closeRef = useRef(null)
  useEffect(() => {
    if (!open) return undefined
    const previous = document.activeElement
    closeRef.current?.focus()
    const onKey = (event) => { if (event.key === 'Escape') onClose() }
    document.addEventListener('keydown', onKey)
    return () => {
      document.removeEventListener('keydown', onKey)
      if (previous && typeof previous.focus === 'function') previous.focus()
    }
  }, [open, onClose])

  if (!open) return null
  return createPortal(
    <div className="fixed inset-0 z-50 grid place-items-center bg-navy-950/55 p-3 backdrop-blur-[2px] sm:p-4" role="presentation" onMouseDown={(event) => event.target === event.currentTarget && onClose()}>
      <div className="flex max-h-full w-full max-w-5xl flex-col overflow-hidden rounded-xl border border-slate-200 bg-white shadow-2xl" role="dialog" aria-modal="true" aria-labelledby="agreement-view-title">
        <header className="flex items-center justify-between gap-3 border-b border-[#b7d4f5] bg-[#e8f1fc] px-5 py-3">
          <div className="min-w-0">
            <p className="eyebrow">{eyebrow}</p>
            <h2 id="agreement-view-title" className="mt-0.5 truncate text-base font-extrabold text-navy-950">{title}</h2>
          </div>
          <button ref={closeRef} type="button" onClick={onClose} className="interactive-icon" aria-label="Close"><X size={20} /></button>
        </header>
        <div className="flex min-h-0 flex-1 flex-col overflow-y-auto p-4">
          <AgreementPdfViewer source={source} url={url} label={title} onDownload={onDownload} className="h-[72vh] min-h-[360px]" />
        </div>
        {footer && <footer className="flex flex-wrap items-center justify-end gap-2 border-t border-[#b7d4f5] bg-[#e8f1fc] px-5 py-2.5">{footer}</footer>}
      </div>
    </div>,
    document.body,
  )
}
