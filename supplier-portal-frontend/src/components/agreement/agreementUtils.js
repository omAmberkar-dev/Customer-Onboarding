// Small helpers shared by the agreement screens.
export const formatDate = (value) => {
  const date = value ? new Date(value) : null
  return date && !Number.isNaN(date.getTime()) ? date.toLocaleDateString('en-IN', { day: 'numeric', month: 'short', year: 'numeric' }) : '—'
}

// An agreement's status as LAS Central reports it.
export const STATUS_BADGES = {
  sent: ['Awaiting Signature', 'border-[#b7d4f5] bg-[#eaf3ff] text-[#0e50a1]'],
  signed: ['Signed', 'border-emerald-200 bg-emerald-50 text-emerald-700'],
  superseded: ['Superseded', 'border-slate-200 bg-slate-100 text-slate-600'],
}

// Compact button sizing used across the agreement screens (Button's own size is larger; the global button font
// reset means text size must be forced with !important).
export const SMALL_BUTTON = 'min-h-8! px-4! py-1.5! text-[13px]!'
export const CHECK_ROW = 'flex cursor-pointer items-start gap-2.5 rounded-lg border border-[#e6ebf2] bg-[#f7fafd] px-3 py-2.5 transition hover:border-slate-300'
