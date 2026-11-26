import { useSyncExternalStore } from 'react'

// The portal's day / night theme, as Loans Against Securities has it: the theme is the data-theme attribute on <html>, and LAS's
// tokens (styles/las/tokens.css) carry both palettes. Nothing is saved in the browser (the portal keeps no data outside SAP): a visit
// starts in the theme the device prefers, and the choice lasts until the page is closed.
const listeners = new Set()
const prefersDark = () => typeof window !== 'undefined' && window.matchMedia?.('(prefers-color-scheme: dark)').matches
let theme = prefersDark() ? 'dark' : 'light'

const apply = () => { if (typeof document !== 'undefined') document.documentElement.dataset.theme = theme }
apply()

const subscribe = (listener) => { listeners.add(listener); return () => listeners.delete(listener) }
const set = (next) => {
  theme = next
  apply()
  listeners.forEach((listener) => listener())
}

// Switches the theme. With the browser's View Transitions the new theme spreads from `origin` ({ x, y }, the button) as a circle
// over the old one; without them (or with reduced motion asked for) it just switches.
export function toggleTheme(origin) {
  const next = theme === 'dark' ? 'light' : 'dark'
  const reduced = window.matchMedia?.('(prefers-reduced-motion: reduce)').matches
  if (!document.startViewTransition || reduced) { set(next); return }
  const x = origin?.x ?? window.innerWidth / 2
  const y = origin?.y ?? 0
  const root = document.documentElement
  root.style.setProperty('--theme-x', `${x}px`)
  root.style.setProperty('--theme-y', `${y}px`)
  root.style.setProperty('--theme-r', `${Math.hypot(Math.max(x, window.innerWidth - x), Math.max(y, window.innerHeight - y))}px`)
  document.startViewTransition(() => set(next))
}

export default function useTheme() {
  return useSyncExternalStore(subscribe, () => theme, () => 'light')
}
