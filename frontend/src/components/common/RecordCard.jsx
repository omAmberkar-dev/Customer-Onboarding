import { ChevronRight } from 'lucide-react'

export const CARD_EYEBROW = 'text-[10px] font-bold uppercase tracking-[0.04em] text-slate-500'
export const CARD_SHELL = 'mobile-record-card rounded-lg border border-[#dce5ef] bg-white p-3 shadow-[0_1px_2px_rgb(11_55_104/0.05)]'
// Buttons and links inside a card are at least 40px tall on a phone (Tailwind's `sm` and up keep the compact desktop sizes).
export const CARD_ACTION = 'inline-flex min-h-10 items-center justify-center gap-1.5 rounded-lg px-3 text-xs font-bold text-brand-700 transition hover:bg-brand-50'

const INTERACTIVE = 'a,button,input,select,textarea,label,summary,[role="button"]'

// One record of a table as a card on a phone: a heading with an optional status badge, labelled fields, and the record's own
// actions underneath. `fields` is [{ label, value, wide?, figure? }]; a figure (an amount) keeps tabular digits. With `onOpen` the whole
// card opens the record, by touch and by keyboard, exactly as clicking its table row does; controls inside it keep their own action.
export default function RecordCard({ eyebrow, title, badge, note, fields = [], index = 0, onOpen, openText = 'View details', id, children, ...rest }) {
  const open = onOpen && {
    tabIndex: 0,
    'data-tappable': '',
    onClick: (event) => { if (!event.target.closest(INTERACTIVE) || event.target === event.currentTarget) onOpen() },
    onKeyDown: (event) => {
      if (event.target === event.currentTarget && (event.key === 'Enter' || event.key === ' ')) { event.preventDefault(); onOpen() }
    },
  }
  return (
    <article id={id} style={{ '--card-index': index }} className={CARD_SHELL} {...open} {...rest}>
      <div className="flex items-start justify-between gap-3">
        <div className="min-w-0">
          {eyebrow && <p className={CARD_EYEBROW}>{eyebrow}</p>}
          <h3 className="break-words text-sm font-extrabold text-navy-950">{title}</h3>
        </div>
        {badge && <div className="shrink-0">{badge}</div>}
      </div>
      {note && <p className="mt-1 text-[11px] text-slate-600">{note}</p>}
      {fields.length > 0 && (
        <dl className="mt-3 grid grid-cols-2 gap-x-3 gap-y-2.5 border-t border-[#edf2f7] pt-2.5 text-xs">
          {fields.map((field) => (
            <div key={field.label} className={`min-w-0 ${field.wide ? 'col-span-2' : ''}`}>
              <dt className={CARD_EYEBROW}>{field.label}</dt>
              <dd className={`mt-0.5 break-words text-[12.5px] font-semibold text-navy-900 ${field.figure ? 'tabular-nums' : ''}`}>{field.value === undefined || field.value === null || field.value === '' ? '—' : field.value}</dd>
            </div>
          ))}
        </dl>
      )}
      {children}
      {onOpen && (
        <p aria-hidden="true" className="mt-2 flex min-h-10 items-center justify-end gap-1 border-t border-[#edf2f7] text-xs font-bold text-brand-700">{openText} <ChevronRight size={14} /></p>
      )}
    </article>
  )
}
