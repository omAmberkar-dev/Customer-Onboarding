import { useEffect, useRef, useState } from 'react'
import { Document, Page, pdfjs } from 'react-pdf'
import 'react-pdf/dist/Page/AnnotationLayer.css'
import 'react-pdf/dist/Page/TextLayer.css'
import { ChevronLeft, ChevronRight } from 'lucide-react'
import { SkeletonDocument, SkeletonRegion } from '../common/Skeleton'

// pdf.js renders in a worker bundled by Vite (no CDN). This module is loaded lazily by AgreementPdfViewer.
pdfjs.GlobalWorkerOptions.workerSrc = new URL('pdfjs-dist/build/pdf.worker.min.mjs', import.meta.url).toString()

// One PDF (a blob: URL), a page at a time, fitted to the container's width. `onError` lets the viewer offer a download.
// The page is a little narrower than the container (room for the scrollbar), so it only ever scrolls up and down, never sideways.
export default function PdfDocument({ url, title, onError }) {
  const boxRef = useRef(null)
  const [width, setWidth] = useState(0)
  const [pages, setPages] = useState(0)
  const [page, setPage] = useState(1)

  useEffect(() => {
    const box = boxRef.current
    if (!box) return undefined
    const measure = () => setWidth(Math.max(0, Math.floor(box.clientWidth) - 4))
    measure()
    if (typeof ResizeObserver === 'undefined') return undefined
    const observer = new ResizeObserver(measure)
    observer.observe(box)
    return () => observer.disconnect()
  }, [])

  const loading = <SkeletonRegion label="Loading the document…" className="p-4"><SkeletonDocument className="shadow-none!" /></SkeletonRegion>
  return (
    <div className="flex min-h-0 flex-1 flex-col">
      <div ref={boxRef} className="min-h-0 flex-1 overflow-y-auto overflow-x-hidden" aria-label={title}>
        <Document
          key={url}
          file={url}
          loading={loading}
          error={<span />}
          onLoadSuccess={({ numPages }) => { setPages(numPages); setPage(1) }}
          onLoadError={(error) => onError?.(error)}
        >
          {width > 0 && <Page pageNumber={page} width={width} loading={loading} />}
        </Document>
      </div>
      {pages > 0 && (
        <nav className="flex shrink-0 items-center justify-center gap-3 border-t border-[#dce5ef] bg-white px-3 py-1.5" aria-label="Pages">
          <button type="button" className="interactive-icon" onClick={() => setPage((value) => Math.max(1, value - 1))} disabled={page <= 1} aria-label="Previous Page"><ChevronLeft size={18} /></button>
          <span className="text-xs font-semibold text-slate-600" aria-live="polite">Page {page} of {pages}</span>
          <button type="button" className="interactive-icon" onClick={() => setPage((value) => Math.min(pages, value + 1))} disabled={page >= pages} aria-label="Next Page"><ChevronRight size={18} /></button>
        </nav>
      )}
    </div>
  )
}
