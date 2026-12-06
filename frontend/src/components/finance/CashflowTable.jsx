import { AlertTriangle, CalendarClock, RefreshCw, Wallet, Scale } from 'lucide-react'
import { formatDate, formatMoney } from '../../utils/finance'
const date = formatDate
import { KPI_GRID, KpiCard, Panel } from './FinanceUi'
import StatusBadge from '../common/StatusBadge'

// LAS's Cashflow pop-up (LAS pages/collections/FlowTable.jsx), one block per drawdown: a header with its drawdown, sanction and amount,
// then its cashflow lines by due date then priority, and a footer with the net, paid and balance of those lines.
// LAS's status tags: Invoiced is a posted flow not yet due; Pending a posted flow past its due date, unpaid; Prepayment money received.
const STATUS_TONE = { Paid: 'success', Invoiced: 'progress', Pending: 'failed', 'Partly Paid': 'pending', 'Not Invoiced': 'neutral', Prepayment: 'submitted' }
const money = (n, currency = 'INR') => (n === null || n === undefined ? '—' : formatMoney(n, currency))
const sum = (values) => {
  const known = values.filter((v) => v !== null && v !== undefined)
  return known.length ? Math.round(known.reduce((a, v) => a + v, 0) * 100) / 100 : null
}

function DrawdownBlock({ info, lines }) {
  const net = sum(lines.map((l) => l.amount))
  const paid = sum(lines.map((l) => l.paid))
  const balance = sum(lines.map((l) => l.balance))
  return (
    <section className="rounded-lg border border-[#e6ebf2] bg-white" aria-label={`Drawdown ${info.drawdown}`}>
      <header className="flex flex-wrap items-center justify-between gap-2 border-b border-[#e9eff6] bg-[#f7fafd] px-3 py-2">
        <div>
          <p className="text-[11px] font-bold uppercase tracking-[0.05em] text-slate-500">Drawdown {info.drawdown}</p>
          <p className="text-[13px] font-bold text-navy-900">{money(info.amount, info.currency)} · Sanction {info.sanctionNo || '—'}</p>
        </div>
        <p className="text-[12px] text-slate-600">Start {formatDate(info.startDate)}</p>
      </header>
      <div className="overflow-x-auto">
        <table className="w-full min-w-[960px] text-left text-[12.5px]" aria-label={`Cashflow of drawdown ${info.drawdown}`}>
          <thead>
            <tr className="border-b border-[#e9eff6] text-[11px] text-slate-500">
              {['Drawdown No', 'Due Date', 'Flow Type', 'Flow Type Description', 'Amount', 'Paid', 'Balance', 'Priority', 'SAP Posting', 'Status'].map((h) => (
                <th key={h} className={`px-3 py-2 font-semibold ${['Amount', 'Paid', 'Balance'].includes(h) ? 'text-right' : ''}`}>{h}</th>
              ))}
            </tr>
          </thead>
          <tbody>
            {lines.map((l) => (
              <tr key={`${l.flowNumber}-${l.flowType}-${l.dueDate}`} className="border-b border-[#eef3f8] last:border-0">
                <td className="px-3 py-1.5 font-semibold text-navy-900">{l.drawdown}</td>
                <td className="px-3 py-1.5">{formatDate(l.dueDate)}</td>
                <td className="px-3 py-1.5">{l.flowType}</td>
                <td className="px-3 py-1.5">{l.description}</td>
                <td className={`px-3 py-1.5 text-right font-semibold ${l.amount < 0 ? 'text-red-600' : 'text-emerald-700'}`}>{money(l.amount, l.currency)}</td>
                <td className="px-3 py-1.5 text-right">{money(l.paid, l.currency)}</td>
                <td className={`px-3 py-1.5 text-right ${l.balance > 0 ? 'font-semibold text-amber-600' : ''}`}>{money(l.balance, l.currency)}</td>
                <td className="px-3 py-1.5">{l.priority ?? ''}</td>
                <td className="px-3 py-1.5">{l.posting}</td>
                <td className="px-3 py-1.5"><StatusBadge tone={STATUS_TONE[l.status] || 'neutral'}>{l.status}</StatusBadge></td>
              </tr>
            ))}
          </tbody>
          <tfoot>
            <tr className="bg-[#eef5fc] font-bold text-navy-900">
              <td className="px-3 py-2" colSpan={4}>Net of {lines.length} line{lines.length === 1 ? '' : 's'}</td>
              <td className="px-3 py-2 text-right">{money(net)}</td>
              <td className="px-3 py-2 text-right">{money(paid)}</td>
              <td className="px-3 py-2 text-right">{money(balance)}</td>
              <td colSpan={3} />
            </tr>
          </tfoot>
        </table>
      </div>
    </section>
  )
}

export default function CashflowTable({ data, onRefresh, loading = false, readAt = '' }) {
  const lines = data?.lines || []
  const drawdowns = data?.drawdowns || []
  const byDeal = (info) => lines.filter((l) => l.companyCode === info.companyCode && l.drawdown === info.drawdown)
  const t = data?.totals || {}
  const ready = !!data && !data.error
  const shown = (v) => (ready && v !== null && v !== undefined ? money(v) : '—')
  return (
    <>
      <div className={KPI_GRID}>
        <KpiCard label="Total Paid" value={shown(t.paid)} caption="Dues paid and prepayments, all drawdowns" icon={Wallet} tone="green" unavailable={!ready} />
        <KpiCard label="Balance Due" value={shown(t.balance)} caption="Still to pay, all drawdowns" icon={Scale} tone="amber" unavailable={!ready} />
        <KpiCard label="Overdue" value={ready && t.overdueLines ? money(t.overdueAmount) : ready ? money(0) : '—'} caption={ready ? `${t.overdueLines || 0} line${t.overdueLines === 1 ? '' : 's'} past due date` : ''} icon={AlertTriangle} tone="red" unavailable={!ready} />
        <KpiCard label="Next Due" value={ready && t.next ? money(t.next.amount) : ready ? 'Nothing due' : '—'} caption={ready && t.next ? `Due ${date(t.next.dueDate)}` : 'No open line'} icon={CalendarClock} tone="blue" unavailable={!ready} />
      </div>
    <Panel title="Cashflow" subtitle="Each drawdown's cashflow as the bank holds it. Paid and balance are from your receipts." action={
      onRefresh && (
        <button type="button" onClick={onRefresh} disabled={loading} className="inline-flex items-center gap-1.5 text-xs font-semibold text-brand-700 hover:underline disabled:opacity-50">
          <RefreshCw size={13} /> {readAt ? `Read from SAP at ${readAt} · ` : ''}Refresh from SAP
        </button>
      )
    }>
      {data?.unavailable?.length > 0 && (
        <p role="alert" className="mb-2 rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-xs text-amber-900">
          Some drawdowns could not be read right now: {data.unavailable.join(', ')}.
        </p>
      )}
      {drawdowns.length === 0 ? (
        <p className="py-4 text-center text-xs text-slate-500">No cashflow yet. Each drawdown&apos;s cashflow appears here once it is made.</p>
      ) : (
        <div className="grid gap-3">
          {drawdowns.map((info) => <DrawdownBlock key={`${info.companyCode}-${info.drawdown}`} info={info} lines={byDeal(info)} />)}
        </div>
      )}
    </Panel>
    </>
  )
}
