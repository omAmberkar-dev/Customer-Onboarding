import { formatLoanDate, formatMoney } from '../../utils/loans'

const TH = 'px-2 py-1 text-left text-[9.5px] font-bold uppercase tracking-[0.06em] text-slate-500'
const TD = 'px-2 py-1 align-top text-[11.5px] font-semibold text-navy-900'

// The Fees & Charges LAS holds for one sanction or drawdown (LAS customer-fees.mjs reads them live from the maker's own fee rows), as a small table in the
// same style as the Collateral table: description, date, amount, the tax SAP has charged and the total. Nothing is worked out here. A tax SAP has not
// charged yet (the fee is still pending the checker's posting) shows "Not yet charged" and no total, so the screen never shows a total that left the tax out.
export default function FeesCharges({ fees, available = true, label = 'Fees & Charges' }) {
  const list = Array.isArray(fees) ? fees : []
  if (!list.length && available) return null
  return (
    <section className="mt-3 min-w-0 border-t border-[#eef0f3] pt-2.5" aria-label={label}>
      <p className="text-[10.5px] font-bold uppercase tracking-[0.08em] text-slate-500">{label}</p>
      {!list.length ? (
        <p className="mt-1 text-[12px] font-semibold text-slate-500">Fees and charges can’t be read right now. Please check back shortly.</p>
      ) : (
        <div className="mt-1 max-w-full overflow-x-auto sm:max-w-2xl">
          <table className="w-full min-w-[26rem] border-collapse" aria-label={label}>
            <thead>
              <tr className="border-b border-[#eef0f3] bg-[#f7fafd]">
                <th scope="col" className={TH}>Description</th>
                <th scope="col" className={TH}>Date</th>
                <th scope="col" className={`${TH} text-right`}>Amount</th>
                <th scope="col" className={`${TH} text-right`}>Tax</th>
                <th scope="col" className={`${TH} text-right`}>Total</th>
              </tr>
            </thead>
            <tbody>
              {list.map((f) => (
                <tr key={f.id} className="border-b border-[#f3f5f8] last:border-0">
                  <td className={TD}>
                    <span className="break-words">{f.description}</span>
                    {f.status === 'pending' && <span className="block text-[10px] font-normal text-amber-700">Pending posting</span>}
                  </td>
                  <td className={`${TD} whitespace-nowrap font-normal text-slate-600`}>{f.date ? formatLoanDate(f.date) : '—'}</td>
                  <td className={`${TD} whitespace-nowrap text-right tabular-nums`}>{formatMoney(f.amount, f.currency)}</td>
                  <td className={`${TD} whitespace-nowrap text-right tabular-nums ${f.tax ? '' : 'font-normal text-slate-500'}`}>{f.tax ? formatMoney(f.tax.total, f.currency) : 'Not yet charged'}</td>
                  <td className={`${TD} whitespace-nowrap text-right tabular-nums`}>{f.tax ? formatMoney(f.total, f.currency) : '—'}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  )
}
