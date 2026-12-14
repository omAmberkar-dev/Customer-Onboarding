import { card } from '../finance/FinanceUi'

/* LAS's table (components.css): a pale blue header row of bold captions, 13px rows on a divider, amounts right aligned in
   tabular figures, the table scrolling sideways inside its frame on a narrow screen. Shared by the Drawdown Workbench and
   the List Of Drawdowns so both tabs read as one screen. */
export const TH = 'sticky top-0 z-[1] whitespace-nowrap border-b border-[#dce5ef] bg-[#eaf2fb] px-3 py-2.5 text-left align-bottom text-[12.5px] font-bold text-navy-950 first:pl-3 last:pr-3'
export const TD = 'whitespace-nowrap border-b border-[#e6edf5] px-3 py-3 align-middle text-[13px] text-navy-950 tabular-nums'
export const NUM = 'text-right'
export const SMALL_BTN = 'min-h-7! px-2.5! py-0.5! text-xs!'
// On a phone a card's own buttons are 40px tall.
export const PHONE_BTN = 'min-h-10! px-3.5! text-xs!'
// The Action column stays pinned to the table's right edge, so its button is always in sight however wide the table is.
export const PIN_TH = 'right-0 z-[2] shadow-[-6px_0_8px_-6px_rgba(15,23,42,0.18)]'
export const PIN_TD = 'sticky right-0 z-[1] bg-white shadow-[-6px_0_8px_-6px_rgba(15,23,42,0.18)] group-hover:bg-[#eef5fc]'

export function MobileFields({ children }) {
  return <dl className="mt-3 grid grid-cols-2 gap-x-3 gap-y-2 border-t border-[#edf2f7] pt-2.5 text-xs">{children}</dl>
}
export function MobileField({ label, children, wide = false }) {
  return <div className={wide ? 'col-span-2 min-w-0' : 'min-w-0'}><dt className="text-[10px] font-bold uppercase tracking-[0.04em] text-slate-500">{label}</dt><dd className="mt-0.5 break-words font-semibold text-navy-900">{children || ''}</dd></div>
}

export function Section({ title, subtitle, id, toolbar, children }) {
  return (
    <section className={`${card} min-w-0 overflow-hidden`} aria-labelledby={id}>
      <header className="flex flex-wrap items-center justify-between gap-2 border-b border-[#dce5ef] px-3 py-2">
        <div className="min-w-0">
          <h2 id={id} className="text-[13px] font-bold text-navy-950">{title}</h2>
          {subtitle && <p className="text-[11px] text-slate-600">{subtitle}</p>}
        </div>
        {toolbar}
      </header>
      {children}
    </section>
  )
}
