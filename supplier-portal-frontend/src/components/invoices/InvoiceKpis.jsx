import { useMemo } from 'react'
import { statusDetails } from '../../utils/invoiceStatus'

// The same dot colours as the status summary in the enterprise app (approved green, in-progress amber, problems red, other blue).
const DOT = { Approved: '#2e9b5b', 'Under Review': '#936716', 'Returned for Correction': '#c53b3b', Failed: '#c53b3b', Rejected: '#c53b3b', Draft: '#1265c8' }

// Total first, then what needs the vendor to act (correct, retry, submit), then what is in progress, then the outcomes,
// with Rejected last. A status that is not listed goes after these, biggest first.
const ORDER = ['Returned for Correction', 'Failed', 'Draft', 'Under Review', 'Approved', 'Rejected']
const position = (label) => (ORDER.includes(label) ? ORDER.indexOf(label) : ORDER.length)

// Total plus a count per status that actually has invoices, in that order.
export default function InvoiceKpis({ invoices }) {
  const summary = useMemo(() => {
    const counts = new Map()
    invoices.forEach((invoice) => {
      const { label } = statusDetails(invoice)
      counts.set(label, (counts.get(label) ?? 0) + 1)
    })
    return [...counts.entries()].sort((a, b) => position(a[0]) - position(b[0]) || b[1] - a[1])
  }, [invoices])

  if (!invoices.length) return null
  return (
    <div className="flex flex-wrap items-center gap-x-5 gap-y-1 text-xs text-[#637690]" aria-label="Invoice Summary">
      <span><b className="font-bold text-[#22354c]">{invoices.length}</b> Total Invoices</span>
      {summary.map(([label, count]) => (
        <span key={label} className="inline-flex items-center gap-1.5">
          <i className="size-1.5 rounded-full" style={{ backgroundColor: DOT[label] || '#1265c8' }} />
          <span><b className="font-bold text-[#22354c]">{count}</b> {label}</span>
        </span>
      ))}
    </div>
  )
}
