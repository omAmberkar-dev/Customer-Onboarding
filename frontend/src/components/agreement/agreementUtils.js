// Small helpers shared by the agreement screens.
export const formatDate = (value) => {
  const date = value ? new Date(value) : null
  return date && !Number.isNaN(date.getTime()) ? date.toLocaleDateString('en-IN', { day: 'numeric', month: 'short', year: 'numeric' }) : '—'
}

// An agreement's status as LAS Central reports it: [words, status badge tone].
export const STATUS_BADGES = {
  sent: ['Awaiting Signature', 'pending'],
  signed: ['Signed', 'success'],
  superseded: ['Superseded', 'expired'],
}

// Compact button sizing used across the agreement screens (Button's own size is larger; the global button font
// reset means text size must be forced with !important).
export const SMALL_BUTTON = 'min-h-8! px-4! py-1.5! text-[13px]!'
export const CHECK_ROW = 'flex cursor-pointer items-start gap-2.5 rounded-lg border border-[#dce5ef] bg-[#f7fafd] px-3 py-2.5 transition hover:border-slate-300'
