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

// Switches the theme. With the browser's View Transitions a slanted curtain sweeps across the page (left to right going to night, right
// to left going to day; styles/theme.css); without them (or with reduced motion asked for) it just switches.
export function toggleTheme() {
  const next = theme === 'dark' ? 'light' : 'dark'
  const reduced = window.matchMedia?.('(prefers-reduced-motion: reduce)').matches
  if (!document.startViewTransition || reduced) { set(next); return }
  document.documentElement.dataset.themeDir = next === 'dark' ? 'ltr' : 'rtl'
  document.startViewTransition(() => set(next))
}

export default function useTheme() {
  return useSyncExternalStore(subscribe, () => theme, () => 'light')
}
