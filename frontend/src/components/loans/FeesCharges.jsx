import { formatLoanDate, formatMoney } from '../../utils/loans'

// The Fees & Charges LAS holds for one sanction or drawdown (LAS customer-fees.mjs reads them live from the maker's own fee rows): description, amount,
// the tax SAP has charged and the total. Nothing is worked out here. A tax SAP has not charged yet (the fee is still pending the checker's posting)
// shows "Not yet charged", and a total appears only when the tax is known, so the screen never shows a total that left the tax out.
export default function FeesCharges({ fees, available = true, label = 'Fees & Charges' }) {
  const list = Array.isArray(fees) ? fees : []
  if (!list.length && available) return null
  return (
    <section className="mt-2 border-t border-[#eef0f3] pt-2" aria-label={label}>
      <h4 className="text-[10px] font-bold uppercase tracking-[0.06em] text-slate-500">{label}</h4>
      {!list.length ? (
        <p className="mt-1 text-[12px] font-semibold text-slate-500">Fees and charges can’t be read right now. Please check back shortly.</p>
      ) : (
        <ul className="mt-1 divide-y divide-[#eef0f3]">
          {list.map((f) => (
            <li key={f.id} className="py-1.5">
              <div className="flex flex-wrap items-baseline justify-between gap-x-3">
                <span className="min-w-0 break-words text-[12.5px] font-semibold text-navy-900">{f.description}</span>
                <span className="text-[12.5px] font-bold text-navy-950">{formatMoney(f.amount, f.currency)}</span>
              </div>
              <p className="text-[11.5px] text-slate-600">
                {f.tax ? `Tax ${formatMoney(f.tax.total, f.currency)} · Total ${formatMoney(f.total, f.currency)}` : 'Tax: Not yet charged'}
                {f.date ? ` · ${formatLoanDate(f.date)}` : ''}
                {f.status === 'pending' ? ' · Pending posting' : ''}
              </p>
            </li>
          ))}
        </ul>
      )}
    </section>
  )
}
