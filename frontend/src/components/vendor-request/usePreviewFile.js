import { useEffect, useRef, useState } from 'react'
import { fetchMyDocumentBlob } from '../../api/vendorApi'

// Documents already fetched for a preview are kept in memory (this page's session only, the last few), so going back to a row does not
// download the same file again. A blob name is a stored file's identity: a replaced or removed document has a different one.
const CACHE_LIMIT = 8
const blobCache = new Map()
function cachedBlob(blobName) {
  if (blobCache.has(blobName)) {
    const hit = blobCache.get(blobName)
    blobCache.delete(blobName)
    blobCache.set(blobName, hit) // most recently used goes last
    return hit
  }
  const request = fetchMyDocumentBlob(blobName)
  blobCache.set(blobName, request)
  request.catch(() => blobCache.delete(blobName)) // a failed read is not kept: Try Again asks again
  while (blobCache.size > CACHE_LIMIT) blobCache.delete(blobCache.keys().next().value)
  return request
}

// Loads the file of the item being previewed as a blob: URL (fetched only now, revoked when it changes or closes).
export function usePreviewFile(item, attempt) {
  const [state, setState] = useState({ url: '', error: '', loading: false })
  const itemRef = useRef(item)
  itemRef.current = item
  const id = item?.id
  useEffect(() => {
    const current = itemRef.current
    if (!id || !current) return undefined
    let ignore = false
    let created = ''
    setState({ url: '', error: '', loading: true })
    const load = current.file
      ? Promise.resolve(current.file)
      : cachedBlob(current.blobName)
    load
      .then((blob) => {
        if (ignore) return
        created = URL.createObjectURL(blob)
        setState({ url: created, error: '', loading: false })
      })
      .catch((err) => { if (!ignore) setState({ url: '', error: err.message || 'Preview Unavailable', loading: false }) })
    return () => {
      ignore = true
      if (created) URL.revokeObjectURL(created)
    }
  }, [id, attempt])
  return state
}
