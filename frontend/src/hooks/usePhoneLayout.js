import { useSyncExternalStore } from 'react'

// Below Tailwind's `sm` breakpoint (640px) wide tables become record cards. Only one of the two layouts is rendered, so the page never
// holds the same ids, text or controls twice. Without matchMedia (tests, very old browsers) the desktop table is used.
export const PHONE_QUERY = '(max-width: 639px)'

const supported = () => typeof window !== 'undefined' && typeof window.matchMedia === 'function'

function subscribe(onChange) {
  if (!supported()) return () => {}
  const list = window.matchMedia(PHONE_QUERY)
  list.addEventListener?.('change', onChange)
  return () => list.removeEventListener?.('change', onChange)
}

const snapshot = () => (supported() ? window.matchMedia(PHONE_QUERY).matches : false)

export default function usePhoneLayout() {
  return useSyncExternalStore(subscribe, snapshot, () => false)
}
