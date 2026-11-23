import { useEffect, useRef, useState } from 'react'
import { fetchMyDocumentBlob } from '../../api/vendorApi'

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
      : fetchMyDocumentBlob(current.blobName)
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
