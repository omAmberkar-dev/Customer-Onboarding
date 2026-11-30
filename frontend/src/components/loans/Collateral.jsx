import InfoTip from '../common/InfoTip'
import RecordCard from '../common/RecordCard'
import usePhoneLayout from '../../hooks/usePhoneLayout'
import { ShieldCheck } from 'lucide-react'
import StatusBadge from '../common/StatusBadge'
import { formatLoanDate, formatMoney } from '../../utils/loans'
import { formatServerDate } from '../../utils/serverTime'
import { collateralHealth, formatPct, formatQuantity, hasPledgedCollateral, healthTone, lines, pledgeTone, requestStatus } from '../../utils/collateral'

const card = 'rounded-[10px] border border-[#dce5ef] bg-white shadow-[0_1px_3px_rgb(16_42_76/0.04)]'
const TH = 'px-1.5 py-1 text-left text-[9.5px] font-bold uppercase tracking-[0.06em] text-slate-500'
const TD = 'px-1.5 py-1 align-top text-[11.5px] font-semibold text-navy-900'

// The securities behind a sanction (or set by the LAS maker on an application), as a compact table.
export function CollateralTable({ items, label = 'Collateral', note = '' }) {
  const phone = usePhoneLayout()
  const rows = lines(items)
  if (!rows.length) return null
  return (
    <div className="mt-3 min-w-0 border-t border-[#eef0f3] pt-2.5">
      <p className="flex items-center gap-1.5 text-[10.5px] font-bold uppercase tracking-[0.08em] text-slate-500">
        {label}{note && <span className="rounded-full bg-[#e8f1fc] px-1.5 py-px text-[9.5px] normal-case tracking-normal text-brand-700">{note}</span>}
      </p>
      {phone ? (
        <div role="list" aria-label={note ? `${label} (${note})` : label} className="mt-2 grid gap-2">
          {rows.map((line, index) => {
            const money = (value) => formatMoney(value, line.currency || 'INR')
            return (
              <RecordCard key={`${line.lineNo ?? ''}-${index}`} role="listitem" index={index} eyebrow="Security" title={line.security || '—'} note={line.isin}
                badge={line.pledgeStatus ? <StatusBadge size="xs" data-pledge={line.pledgeStatus} tone={pledgeTone(line.pledgeStatus)}>{line.pledgeStatus}</StatusBadge> : undefined}
                fields={[{ label: 'Qty', value: formatQuantity(line.quantity), figure: true }, { label: 'Unit value', value: money(line.unitValue), figure: true }, { label: 'Value', value: money(line.value), figure: true }, { label: 'LTV', value: formatPct(line.ltvPct), figure: true }, { label: 'Eligible', value: money(line.maxLoanAmount), figure: true }]} />
            )
          })}
        </div>
      ) : (
      <div className="mt-1 overflow-x-auto">
        <table className="w-full min-w-[34rem] border-collapse" aria-label={note ? `${label} (${note})` : label}>
          <thead>
            <tr className="border-b border-[#eef0f3]">
              <th scope="col" className={TH}>Security</th>
              <th scope="col" className={`${TH} text-right`}>Qty</th>
              <th scope="col" className={`${TH} text-right`}>Unit Value</th>
              <th scope="col" className={`${TH} text-right`}>Value</th>
              <th scope="col" className={`${TH} text-right`}>LTV</th>
              <th scope="col" className={`${TH} text-right`}>Eligible</th>
              <th scope="col" className={TH}>Pledge</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((line, index) => (
              <tr key={`${line.lineNo ?? ''}-${index}`} className="border-b border-[#f3f5f8] last:border-0">
                <td className={TD}>
                  <span className="break-words">{line.security || '—'}</span>
                  {line.isin && <span className="block text-[10px] font-normal text-slate-500">{line.isin}</span>}
                </td>
                <td className={`${TD} text-right`}>{formatQuantity(line.quantity)}</td>
                <td className={`${TD} text-right`}>{formatMoney(line.unitValue, line.currency || 'INR')}</td>
                <td className={`${TD} text-right`}>{formatMoney(line.value, line.currency || 'INR')}</td>
                <td className={`${TD} text-right`}>{formatPct(line.ltvPct)}</td>
                <td className={`${TD} text-right`}>{formatMoney(line.maxLoanAmount, line.currency || 'INR')}</td>
                <td className={TD}>{line.pledgeStatus ? <StatusBadge size="xs" data-pledge={line.pledgeStatus} tone={pledgeTone(line.pledgeStatus)}>{line.pledgeStatus}</StatusBadge> : <span className="text-slate-400">—</span>}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      )}
    </div>
  )
}

// Top-up / release requests, newest as LAS sends them.
function CollateralRequests({ items }) {
  const rows = lines(items)
  if (!rows.length) return null
  return (
    <ul aria-label="Collateral Requests" className="mt-2 grid gap-1 border-t border-[#eef0f3] pt-2">
      {rows.map((req, index) => {
        const status = requestStatus(req.status)
        const securities = lines(req.lines)
        const total = securities.reduce((sum, line) => sum + (Number(line.value) || 0), 0)
        return (
          <li key={req.id || index} className="flex flex-wrap items-center justify-between gap-2 text-[11.5px]">
            <span className="min-w-0 break-words">
              <b className="text-navy-900">{req.type || 'Request'}</b>{req.id ? ` ${req.id}` : ''}
              <span className="text-slate-500">
                {req.createdAt ? ` · ${formatServerDate(req.createdAt)}` : ''}
                {securities.length ? ` · ${securities.length} ${securities.length === 1 ? 'security' : 'securities'}${total ? `, ${formatMoney(total, securities[0].currency || 'INR')}` : ''}` : ''}
              </span>
            </span>
            <StatusBadge size="xs" data-request-status={req.status || ''} tone={status.tone}>{status.text}</StatusBadge>
          </li>
        )
      })}
    </ul>
  )
}

// Collateral health near the top of Application & Sanction: what the pledged securities are worth against the loan.
export function CollateralHealth({ journey }) {
  const summary = collateralHealth(journey)
  // Nothing pledged yet: no Collateral Health card at all, and no "can't be loaded" notice either (2026-11-30, human). The KPIs appear
  // once LAS shows a pledge; only then does a failed collateral read show the notice.
  if (!hasPledgedCollateral(journey)) {
    return journey?.collateralRequests?.length ? (
      <section aria-labelledby="collateral-health-title" className={`${card} min-w-0 px-5 py-4`}>
        <h2 id="collateral-health-title" className="sr-only">Collateral Health</h2>
        <CollateralRequests items={journey.collateralRequests} />
      </section>
    ) : null
  }
  const currency = summary?.currency || 'INR'
  const facts = summary ? [
    ['Total Value', formatMoney(summary.totalValue, currency)],
    ['Eligible Amount', formatMoney(summary.eligibleLoanAmount, currency)],
    ['Sanctioned', formatMoney(summary.sanctionedAmount, currency)],
    ['Outstanding', formatMoney(summary.outstanding, currency)],
    ['Current LTV', formatPct(summary.ltvPct)],
  ] : []
  const status = summary?.status || ''
  return (
    <section aria-labelledby="collateral-health-title" className={`${card} min-w-0 px-5 py-4`}>
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 id="collateral-health-title" className="flex items-center gap-2 text-[15px] font-extrabold text-[#243e58]">
          <ShieldCheck size={18} className="text-brand-600" aria-hidden="true" /> Collateral Health
          <InfoTip>Current LTV is your outstanding amount as a share of the value of your pledged securities. A shortfall means you need to add securities or repay.</InfoTip>
        </h2>
        {summary && (
          <div className="flex flex-wrap items-center gap-2">
            {status && (
              <StatusBadge data-health={status} tone={healthTone(status)}>
                {status}{status === 'Shortfall' && summary.shortfallAmount !== null && summary.shortfallAmount !== undefined ? ` · ${formatMoney(summary.shortfallAmount, currency)}` : ''}
              </StatusBadge>
            )}
            {summary.asOf && <span className="text-[12px] text-slate-500">as of {formatLoanDate(summary.asOf)}</span>}
          </div>
        )}
      </div>
      {summary ? (
        <dl className="mt-3 grid grid-cols-2 gap-x-6 gap-y-3 sm:grid-cols-3 lg:grid-cols-5">
          {facts.map(([term, value]) => (
            <div key={term} className="min-w-0">
              <dt className="text-[12px] font-semibold text-slate-500">{term}</dt>
              <dd className="mt-0.5 break-words text-[16px] font-bold text-navy-900">{value}</dd>
            </div>
          ))}
        </dl>
      ) : (
        <p role="status" className="mt-1 text-xs text-slate-500">Collateral details can’t be loaded right now.</p>
      )}
      <CollateralRequests items={journey?.collateralRequests} />
    </section>
  )
}
