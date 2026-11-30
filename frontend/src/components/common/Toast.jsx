import { useSyncExternalStore } from 'react'
import { AlertCircle, CheckCircle2, Info, X } from 'lucide-react'

// Toast notifications: a short message that appears in the corner and clears itself. They live in memory only (nothing is
// stored in the browser), so a refresh clears them. Call toast('Sent to LAS.') from anywhere; ToastRegion (mounted once in
// App.jsx) shows them. Styles: the `.toast` classes in styles/las/components.css.
const DURATION_MS = 5000
const listeners = new Set()
let toasts = []
let nextId = 1

const emit = () => listeners.forEach((listener) => listener())
const subscribe = (listener) => { listeners.add(listener); return () => listeners.delete(listener) }
const snapshot = () => toasts

export function dismissToast(id) {
  toasts = toasts.filter((item) => item.id !== id)
  emit()
}

// tone: 'success' (default), 'warning' or 'info'.
export function toast(message, tone = 'success') {
  const id = nextId++
  toasts = [...toasts, { id, message, tone }].slice(-4)
  emit()
  setTimeout(() => dismissToast(id), DURATION_MS)
  return id
}

const ICONS = { success: CheckCircle2, warning: AlertCircle, info: Info }

export default function ToastRegion() {
  const items = useSyncExternalStore(subscribe, snapshot, snapshot)
  if (!items.length) return null
  return (
    <div className="pointer-events-none fixed bottom-4 right-4 z-[150] flex flex-col items-end gap-2" aria-live="polite">
      {items.map((item) => {
        const Icon = ICONS[item.tone] || CheckCircle2
        return (
          <div key={item.id} role="status" className={`toast pointer-events-auto ${item.tone === 'success' ? '' : item.tone}`}>
            <span className="toast-icon"><Icon size={16} aria-hidden="true" /></span>
            <span className="min-w-0 flex-1">{item.message}</span>
            <button type="button" className="toast-close" aria-label="Dismiss notification" onClick={() => dismissToast(item.id)}><X size={14} aria-hidden="true" /></button>
          </div>
        )
      })}
    </div>
  )
}
