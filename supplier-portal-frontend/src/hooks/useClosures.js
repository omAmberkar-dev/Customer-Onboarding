import { useCallback, useEffect, useState } from 'react'
import { getClosureOptions, getMyClosures } from '../api/vendorApi'

// The customer's closure requests and which sanctions may be closed, read from LAS. Best effort: when LAS cannot answer,
// nothing about closing is offered (the sanction cards stay as they were) and `unavailable` says so.
export default function useClosures(enabled = true) {
  const [state, setState] = useState({ options: null, closures: [], unavailable: false })

  const load = useCallback(() => {
    if (!enabled) return Promise.resolve()
    return Promise.all([getClosureOptions(), getMyClosures()])
      .then(([options, closures]) => setState({
        options: options?.lasUnavailable ? null : (Array.isArray(options?.sanctions) ? options.sanctions : []),
        closures: Array.isArray(closures?.closures) ? closures.closures : [],
        unavailable: Boolean(options?.lasUnavailable || closures?.lasUnavailable),
      }))
      .catch(() => setState((s) => ({ ...s, options: null, unavailable: true })))
  }, [enabled])

  useEffect(() => { load() }, [load])
  return { ...state, reload: load }
}
