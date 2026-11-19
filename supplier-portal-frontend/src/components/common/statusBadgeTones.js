import { CircleCheck, CircleDashed, CircleDot, CircleX, Clock3, Send, TriangleAlert, Undo2, ZoomIn } from 'lucide-react'

// The portal's one status badge (human, 2026-11-19, from the reference sheet: Pending, Progress, Expire, Submitted,
// Failed, Success, In Review): a rounded pill with an icon and the status in its own colour. Every status pill in the
// portal goes through here, so the same state always reads the same way. Pick the tone by meaning, not by colour:
//   success    done, approved, paid, signed                   green, check
//   pending    waiting on someone / needs attention soon      amber, warning triangle
//   progress   under way, scheduled, partly done             blue, dashed circle
//   review     with a reviewer (maker / checker)              orange, magnifier
//   returned   sent back for correction                      orange, undo arrow
//   submitted  sent, not yet picked up                       violet, paper plane
//   failed     rejected, overdue, could not be done          red, cross
//   expired    expired, cancelled, superseded, released      grey, clock
//   neutral    a plain label with no state                   grey, dot
// `variant`: 'outline' (a coloured edge on a light tint; the default, for tables and cards) or 'soft' (tint only).
// The class names keep Tailwind's colour words (emerald, amber, ...): tests and print styles look for them.
export const BADGE_TONES = {
  success: { icon: CircleCheck, outline: 'border-emerald-300 bg-emerald-50/70 text-emerald-700', soft: 'border-transparent bg-emerald-50 text-emerald-700' },
  pending: { icon: TriangleAlert, outline: 'border-amber-300 bg-amber-50/70 text-amber-700', soft: 'border-transparent bg-amber-50 text-amber-700' },
  progress: { icon: CircleDashed, outline: 'border-brand-100 bg-brand-50/70 text-brand-700', soft: 'border-transparent bg-brand-50 text-brand-700' },
  review: { icon: ZoomIn, outline: 'border-orange-300 bg-orange-50/70 text-orange-700', soft: 'border-transparent bg-orange-50 text-orange-700' },
  returned: { icon: Undo2, outline: 'border-orange-300 bg-orange-50/70 text-orange-700', soft: 'border-transparent bg-orange-50 text-orange-700' },
  submitted: { icon: Send, outline: 'border-violet-300 bg-violet-50/70 text-violet-700', soft: 'border-transparent bg-violet-50 text-violet-700' },
  failed: { icon: CircleX, outline: 'border-red-300 bg-red-50/70 text-red-700', soft: 'border-transparent bg-red-50 text-red-700' },
  expired: { icon: Clock3, outline: 'border-slate-300 bg-slate-50 text-slate-700', soft: 'border-transparent bg-slate-100 text-slate-700' },
  neutral: { icon: CircleDot, outline: 'border-slate-200 bg-slate-50 text-slate-600', soft: 'border-transparent bg-slate-100 text-slate-600' },
}

export const badgeTone = (tone) => (BADGE_TONES[tone] ? tone : 'neutral')
