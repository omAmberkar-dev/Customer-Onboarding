import { useCallback, useEffect, useState } from 'react'
import { getReadiness } from '../api/vendorApi'
import useAutoRefresh from './useAutoRefresh'
import useLiveRefresh from './useLiveRefresh'

// What LAS holds of the customer's Demat and Bank details (GET /vendors/me/readiness): { data, loading, refresh }. Loaded on mount, and
// again every 30 seconds while the tab is visible and when LAS pushes something for the customer, so the Apply buttons open soon after
// LAS's maker has applied the details. `data` stays null until LAS has answered, and a failed read keeps what is on screen: nothing is
// blocked on a guess (the submit still refuses what LAS lacks).
export default function useReadiness() {
  const [state, setState] = useState({ data: null, loading: true })
  const refresh = useCallback(() => Promise.resolve()
    .then(() => getReadiness())
    .then((data) => setState({ data: data && typeof data === 'object' ? data : null, loading: false }))
    .catch(() => setState((s) => ({ ...s, loading: false }))), [])
  useEffect(() => { refresh() }, [refresh])
  useAutoRefresh(refresh)
  useLiveRefresh(refresh)
  return { ...state, refresh }
}
