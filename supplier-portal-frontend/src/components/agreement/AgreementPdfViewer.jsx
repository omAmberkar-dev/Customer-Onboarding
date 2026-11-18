import { lazy, Suspense, useEffect, useState } from 'react'
import { Download } from 'lucide-react'
import Button from '../common/Button'
import Loader from '../common/Loader'
import { SMALL_BUTTON } from './agreementUtils'

// react-pdf and pdf.js are loaded only when a PDF is first shown.
const PdfDocument = lazy(() => import('./PdfDocument'))

// A PDF behind the customer's token. `source` is { key, label, load() -> blob: URL, download() } (agreementSource() builds
// one for an agreement); `url` shows an already-fetched blob: URL instead (the signing preview), with `onDownload`.
// `buttonClassName` sizes the toolbar's buttons (full-size tap targets on a phone).
export default function AgreementPdfViewer({ source = null, url: givenUrl = '', label: givenLabel = '', onDownload = null, className = 'min-h-[420px] flex-1', showToolbar = true, buttonClassName = SMALL_BUTTON }) {
  const label = givenLabel || source?.label || 'Document'
  const [loaded, setLoaded] = useState('')
  const [error, setError] = useState('')
  const [renderFailedFor, setRenderFailedFor] = useState('')
  const [downloading, setDownloading] = useState(false)
  const [attempt, setAttempt] = useState(0)
  const url = givenUrl || loaded
  const renderError = url && renderFailedFor === url ? 'This document cannot be shown here. Download it to read it.' : ''

  useEffect(() => {
    if (givenUrl || !source) return undefined
    let ignore = false
    let created = ''
    setLoaded('')
    setError('')
    source.load()
      .then((blobUrl) => {
        if (ignore) URL.revokeObjectURL(blobUrl)
        else { created = blobUrl; setLoaded(blobUrl) }
      })
      .catch((err) => { if (!ignore) setError(err.message || 'Unable to load the document.') })
    return () => {
      ignore = true
      if (created) URL.revokeObjectURL(created)
    }
  }, [givenUrl, source?.key, attempt]) // eslint-disable-line react-hooks/exhaustive-deps

  const download = onDownload || source?.download
  const runDownload = async () => {
    setDownloading(true)
    try { await download() } catch (err) { setError(err.message || 'Unable to download the document.') } finally { setDownloading(false) }
  }
  const downloadButton = download
    ? <Button variant="secondary" className={buttonClassName} disabled={downloading} onClick={runDownload}>{downloading ? <Loader /> : <Download size={15} />} Download</Button>
    : null

  return (
    <div className="flex min-h-0 flex-1 flex-col gap-2">
      {showToolbar && (
        <div className="flex flex-wrap items-center justify-between gap-2">
          <p className="min-w-0 break-words text-xs font-semibold text-slate-600">{label}</p>
          <div className="flex flex-wrap gap-2">{downloadButton}</div>
        </div>
      )}
      <div className={`flex flex-col rounded-lg bg-[#f4f7fb] p-4 ${className}`}>
        <div className="relative mx-auto flex min-h-0 w-full max-w-[820px] flex-1 flex-col overflow-hidden rounded-[10px] border border-[#c5d5e5] bg-white shadow-[0_1px_3px_rgba(16,42,76,0.12)]">
          {url && !renderError && (
            <Suspense fallback={<div className="flex items-center justify-center gap-2 py-16 text-sm font-semibold text-slate-600"><Loader /> Loading the viewer…</div>}>
              <PdfDocument key={url} url={url} title={label} onError={() => setRenderFailedFor(url)} />
            </Suspense>
          )}
          {!url && !error && <div className="flex flex-1 items-center justify-center gap-2 py-16 text-sm font-semibold text-slate-600" role="status"><Loader /> Loading the document…</div>}
          {(error || renderError) && (
            <div className="flex flex-1 flex-col items-center justify-center gap-3 px-4 py-12 text-center">
              <p role="alert" className="text-sm font-semibold text-red-700">{error || renderError}</p>
              <div className="flex flex-wrap justify-center gap-2">
                {error && source && <Button variant="secondary" className={buttonClassName} onClick={() => setAttempt((count) => count + 1)}>Try Again</Button>}
                {renderError && downloadButton}
              </div>
            </div>
          )}
        </div>
      </div>
    </div>
  )
}
