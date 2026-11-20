import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { emailSrcDoc } from '../../utils/emailDocument'

// A whole HTML email shown as itself, in a frame of its own (see utils/emailDocument.js for how it is locked down).
// `allow-same-origin` is on only so the portal can read the frame's height and fit it (no scripts run in it: there is
// no `allow-scripts`, so the email can neither reach the portal nor run anything); links open in a new tab.
export default function EmailFrame({ html, title = 'Email', className = '' }) {
  const srcDoc = useMemo(() => emailSrcDoc(html), [html])
  const frame = useRef(null)
  const [height, setHeight] = useState(160)

  const fit = useCallback(() => {
    const doc = frame.current?.contentDocument
    if (!doc?.documentElement) return
    setHeight(Math.ceil(Math.max(doc.documentElement.scrollHeight, doc.body?.scrollHeight || 0)))
  }, [])

  // Fit once the email has loaded, and again when the width changes (the text re-wraps).
  useEffect(() => {
    const el = frame.current
    if (!el || typeof ResizeObserver === 'undefined') return undefined
    const observer = new ResizeObserver(fit)
    observer.observe(el)
    return () => observer.disconnect()
  }, [fit])

  return (
    <iframe
      ref={frame}
      title={title}
      srcDoc={srcDoc}
      sandbox="allow-same-origin allow-popups allow-popups-to-escape-sandbox"
      referrerPolicy="no-referrer"
      loading="lazy"
      onLoad={fit}
      style={{ height }}
      className={`block w-full rounded-md border border-[#dce5ef] bg-white ${className}`}
    />
  )
}
