import { useEffect, useRef } from 'react'
import { NOTIFICATION_CENTER_ARRIVED_EVENT } from '../utils/liveEvents'

// Runs `refresh` when something new has arrived from LAS for this customer (see utils/liveEvents.js), so an open screen
// shows the change within seconds, without the customer pressing Refresh. `refresh` should update quietly: no spinner
// over what the customer is already reading. The latest function is always the one called.
export default function useLiveRefresh(refresh) {
  const latest = useRef(refresh)
  useEffect(() => { latest.current = refresh })
  useEffect(() => {
    const onArrived = () => latest.current?.()
    window.addEventListener(NOTIFICATION_CENTER_ARRIVED_EVENT, onArrived)
    return () => window.removeEventListener(NOTIFICATION_CENTER_ARRIVED_EVENT, onArrived)
  }, [])
}
