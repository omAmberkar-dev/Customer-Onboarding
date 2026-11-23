import { getInvoicePreviewUrl } from '../../api/vendorApi'

// Hide the built-in thumbnail sidebar and fit the page to the viewer width; toolbar zoom then works from that baseline.
export const pdfSrc = (url) => (url ? `${url.split('#')[0]}#navpanes=0&pagemode=none&view=FitH` : url)

// The invoice's stored file as something an iframe can show: fetched here and re-served as an in-memory PDF, because the storage
// link's "attachment" headers would otherwise make the browser download it. Returns a blob: URL (the caller revokes it) or the
// storage link itself when it cannot be read from here. Throws a readable Error.
export async function loadInvoicePdfUrl(invoice) {
  if (invoice.source === 'local' && invoice.url) return invoice.url
  const sourceUrl = await getInvoicePreviewUrl(invoice.blobUrl || invoice.blob_url)
  let response
  try {
    response = await fetch(sourceUrl)
  } catch {
    // Storage blocks cross-origin reads (CORS): retry through the same-origin proxy.
    try {
      response = await fetch(`/blob-proxy?u=${encodeURIComponent(sourceUrl)}`)
    } catch {
      response = null
    }
  }
  if (!response) return sourceUrl
  if (!response.ok) throw new Error('The Invoice File Could Not Be Found. It May Not Have Been Uploaded Properly.')
  const buffer = await response.arrayBuffer()
  const isPdf = new TextDecoder().decode(buffer.slice(0, 1024)).includes('%PDF-')
  if (!buffer.byteLength || !isPdf) throw new Error('This Invoice File Is Empty or Is Not a Valid PDF, So It Cannot Be Previewed.')
  return URL.createObjectURL(new Blob([buffer], { type: 'application/pdf' }))
}
