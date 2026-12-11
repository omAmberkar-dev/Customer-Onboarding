import { useState } from 'react'
import { Download, Eye } from 'lucide-react'
import StatusBadge from '../common/StatusBadge'
import Loader from '../common/Loader'
import { CollateralTable } from './Collateral'
import FeesCharges from './FeesCharges'
import { downloadLoanDocument } from '../../api/vendorApi'
import { sanctionProductLabel } from '../../utils/productType'
import { DOCUMENTS, formatLoanDate, formatMoney, formatRate, statusTone } from '../../utils/loans'
import { applicationNo } from '../../utils/loanApplications'

const ACTION = 'inline-flex min-h-9 flex-1 items-center justify-center gap-1.5 rounded-lg! border px-3 text-[12.5px]! sm:min-h-8 font-semibold! transition focus:outline-none focus-visible:ring-2 focus-visible:ring-brand-600/40 disabled:cursor-not-allowed disabled:opacity-50 sm:flex-none'

// The card's PDF: View opens it in the viewer, Download saves it straight away.
function DocumentActions({ doc, onView }) {
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const download = async () => {
    setBusy(true)
    setError('')
    try { await downloadLoanDocument(doc.kind, doc.id, doc.fileName) } catch (err) { setError(err.message || 'Unable to Download the Document.') } finally { setBusy(false) }
  }
  return (
    <div className="mt-2 border-t border-[#eef0f3] pt-2">
      <div className="flex flex-wrap gap-2">
        <button type="button" onClick={() => onView(doc)} className={`${ACTION} border-brand-600 bg-brand-600 text-white hover:border-brand-700 hover:bg-brand-700`}><Eye size={14} /> View<span className="sr-only"> {doc.title}</span></button>
        <button type="button" onClick={download} disabled={busy} className={`${ACTION} border-[#c5d5e5] bg-[#f2f5f9] text-navy-900 hover:border-[#9aaabd] hover:bg-[#e8edf3]`} aria-label={`Download ${doc.title}`}>{busy ? <Loader /> : <Download size={14} />} Download</button>
      </div>
      {error && <p role="alert" className="mt-2 text-xs font-semibold text-red-700">{error}</p>}
    </div>
  )
}

// One sanction, drawdown or invoice: its title and status, its facts as label / value pairs, and its PDF when issued.
function LoanCard({ eyebrow, title, status, statusLabel, facts, doc, onView, children }) {
  return (
    <article className="min-w-0 rounded-[10px] border border-[#dce5ef] bg-white px-3.5 py-3 shadow-[0_1px_3px_rgb(16_42_76/0.04)]">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div className="min-w-0">
          <p className="text-[10.5px] font-bold uppercase tracking-[0.08em] text-slate-500">{eyebrow}</p>
          <h3 className="break-words text-sm font-extrabold text-navy-950">{title}</h3>
        </div>
        {statusLabel && <StatusBadge tone={statusTone(status)}>{statusLabel}</StatusBadge>}
      </div>
      <dl className="mt-2 grid grid-cols-2 gap-x-4 gap-y-1.5">
        {facts.filter(([, value]) => value && value !== '—').map(([term, value]) => (
          <div key={term} className="min-w-0">
            <dt className="text-[10px] font-bold uppercase tracking-[0.06em] text-slate-500">{term}</dt>
            <dd className="break-words text-[12.5px] font-semibold text-navy-900">{value}</dd>
          </div>
        ))}
      </dl>
      {children}
      {doc && <DocumentActions doc={doc} onView={onView} />}
    </article>
  )
}

export function SanctionCard({ sanction: s, onView }) {
  return (
    <LoanCard
      eyebrow={sanctionProductLabel(s.product)}
      title={s.sanctionNo ? `Sanction ${s.sanctionNo}` : `Application ${applicationNo(s.requestNo)}`}
      status={s.status}
      statusLabel={s.statusLabel}
      facts={[
        [s.status === 'approved' ? 'Sanctioned limit' : 'Amount applied for', formatMoney(s.limit, s.currency)],
        ['Applied on', formatLoanDate(s.appliedOn)],
        ['Valid From', formatLoanDate(s.startDate)],
        ['Valid Until', formatLoanDate(s.endDate)],
        [s.status === 'approved' ? 'Approved on' : 'Decided on', s.status === 'under_review' ? '' : formatLoanDate(s.decidedOn)],
      ]}
      doc={s.hasDocument ? DOCUMENTS.sanction(s) : null}
      onView={onView}
    >
      <FeesCharges fees={s.fees} available={s.feesAvailable !== false} />
      <CollateralTable items={s.collateral} label="Collateral" />
    </LoanCard>
  )
}

export function DrawdownCard({ drawdown: d, onView }) {
  return (
    <LoanCard
      eyebrow={d.sanctionNo ? `Under sanction ${d.sanctionNo}` : 'Drawdown'}
      title={d.drawdownNo ? `Drawdown ${d.drawdownNo}` : `Drawdown request ${applicationNo(d.requestNo)}`}
      status={d.status}
      statusLabel={d.statusLabel}
      facts={[
        ['Amount', formatMoney(d.amount, d.currency)],
        ['Requested on', formatLoanDate(d.requestedOn)],
        ['Interest Rate', formatRate(d.rate)],
        ['Interest Paid', d.frequency || ''],
        ['From', formatLoanDate(d.startDate)],
        ['Repay by', formatLoanDate(d.endDate)],
      ]}
      doc={d.hasDocument ? DOCUMENTS.drawdown(d) : null}
      onView={onView}
    >
      <FeesCharges fees={d.fees} available={d.feesAvailable !== false} />
    </LoanCard>
  )
}

export function InvoiceCard({ invoice: i, onView }) {
  return (
    <LoanCard
      eyebrow={i.kind === 'Dues' ? 'Interest and repayment' : 'Charges'}
      title={i.title}
      facts={[
        ['Amount', formatMoney(i.amount, i.currency)],
        ['Due Date', formatLoanDate(i.dueDate)],
        ['Drawdown', i.drawdownNo],
        ['Sanction', i.sanctionNo],
      ]}
      doc={i.hasDocument ? DOCUMENTS.invoice(i) : null}
      onView={onView}
    />
  )
}
