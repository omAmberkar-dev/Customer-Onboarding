import { useMemo, useState } from 'react'
import { AlertTriangle, ArrowDown, ArrowUp, ArrowUpDown, CheckCircle2, Clock, Download, Plus, Search } from 'lucide-react'
import Button from '../common/Button'
import InfoTip from '../common/InfoTip'
import { card } from '../finance/FinanceUi'
import usePhoneLayout from '../../hooks/usePhoneLayout'
import { sanctionProductLabel } from '../../utils/productType'
import {
  STATUS_LABEL, STATUS_OPTIONS, availableOf, dmy, facilitiesCsv, facilityStatus, fig, filterFacilities, sanctionedOf, sortFacilities, tenorBucket, totals, utilisedPct, whole,
} from '../../utils/facilities'
import { MobileField, MobileFields, NUM, PIN_TD, PIN_TH, SMALL_BTN, Section, TD, TH } from './gridParts'

const OPEN_ENDED = '2999-12-31'
const endText = (end) => (end && end < OPEN_ENDED ? dmy(end) : 'Open-ended')
const FIELD = 'h-9 rounded-md border border-[#c5d5e5] bg-white px-2.5 text-[13px] text-navy-950 outline-none focus:border-brand-600 focus:ring-2 focus:ring-brand-600/20'

// A sanction that cannot be drawn: a short label, with the full reason on hover or focus (the info tip).
function BlockedNote({ text }) {
  return (
    <span className="inline-flex items-center gap-1 text-[11px] font-semibold text-slate-600">
      Not available <InfoTip label="Why this sanction cannot be drawn" align="end">{text || 'This Sanction Cannot Be Drawn Right Now.'}</InfoTip>
    </span>
  )
}

function Kpi({ label, value }) {
  return (
    <div className={`${card} px-4 py-3`}>
      <p className="text-[12px] text-slate-600">{label}</p>
      <p className="mt-1 text-[22px] font-bold leading-tight text-navy-950 tabular-nums">{value}</p>
    </div>
  )
}

const PILL = {
  active: 'border-emerald-300 bg-emerald-50 text-emerald-700',
  expiring: 'border-amber-300 bg-amber-50 text-amber-800',
  expired: 'border-slate-300 bg-slate-100 text-slate-600',
}
function StatusPill({ facility }) {
  const status = facilityStatus(facility)
  const Icon = status === 'active' ? CheckCircle2 : status === 'expiring' ? AlertTriangle : Clock
  return <span className={`inline-flex items-center gap-1 rounded-full border px-2 py-0.5 text-[11px] font-bold tracking-wide ${PILL[status]}`}><Icon size={12} aria-hidden="true" /> {STATUS_LABEL[status]}</span>
}

function BucketPill({ facility }) {
  const bucket = tenorBucket(facility)
  return bucket ? <span className="inline-flex rounded-md bg-[#e8f1fc] px-2 py-0.5 text-[11px] font-bold uppercase text-brand-700">{bucket}</span> : null
}

function SortTh({ column, label, sort, onSort, num = false, pinned = false }) {
  const active = sort.key === column
  const Icon = !active ? ArrowUpDown : sort.dir === 'asc' ? ArrowUp : ArrowDown
  return (
    <th scope="col" aria-sort={active ? (sort.dir === 'asc' ? 'ascending' : 'descending') : 'none'} className={`${TH} ${num ? NUM : ''} ${pinned ? PIN_TH : ''}`}>
      <button type="button" onClick={() => onSort(column)} className="inline-flex items-center gap-1 font-bold hover:text-brand-700">
        {label} <Icon size={12} className={active ? 'text-brand-700' : 'text-slate-400'} aria-hidden="true" />
      </button>
    </th>
  )
}

/**
 * Drawdown Workbench: LAS's first Loans & Drawdown tab. Four totals, then the customer's facilities (their approved
 * sanctions) as LAS's "Facility Records" grid, with its search, status and bucket filters, sortable columns, a CSV of the
 * rows on screen, and Draw on every facility that may still be drawn.
 */
export default function DrawdownWorkbench({ sanctions, onRequest, onOpen, disabled, gate, lasUnavailable = false }) {
  const phone = usePhoneLayout()
  const [query, setQuery] = useState('')
  const [facilityNo, setFacilityNo] = useState('')
  const [company, setCompany] = useState('')
  const [status, setStatus] = useState('')
  const [bucket, setBucket] = useState('')
  const [sort, setSort] = useState({ key: '', dir: 'asc' })

  // The four cards are the whole book (not the filtered rows); the line under the grid is the rows on screen, as LAS's workbench has it.
  const sum = useMemo(() => totals(sanctions), [sanctions])
  const buckets = useMemo(() => [...new Set(sanctions.map(tenorBucket).filter(Boolean))].sort((a, b) => a.localeCompare(b, undefined, { numeric: true })), [sanctions])
  const rows = useMemo(() => sortFacilities(filterFacilities(sanctions, { query, facilityNo, company, status, bucket }), sort.key, sort.dir), [sanctions, query, facilityNo, company, status, bucket, sort])
  const shown = useMemo(() => totals(rows), [rows])
  const showCode = sanctions.some((s) => s.companyCode)
  const currency = 'INR' // the sums are INR only (see totals)
  const codes = useMemo(() => [...new Set(sanctions.map((s) => s.companyCode).filter(Boolean))].sort(), [sanctions])
  const filtered = Boolean(query || facilityNo || company || status || bucket)

  const onSort = (key) => setSort((prev) => (prev.key !== key ? { key, dir: 'asc' } : prev.dir === 'asc' ? { key, dir: 'desc' } : { key: '', dir: 'asc' }))
  const reset = () => { setQuery(''); setFacilityNo(''); setCompany(''); setStatus(''); setBucket(''); setSort({ key: '', dir: 'asc' }) }
  const download = () => {
    const url = URL.createObjectURL(new Blob([facilitiesCsv(rows)], { type: 'text/csv;charset=utf-8' }))
    const link = Object.assign(document.createElement('a'), { href: url, download: 'facility-records.csv' })
    document.body.appendChild(link); link.click(); link.remove()
    setTimeout(() => URL.revokeObjectURL(url), 0)
  }
  const drawTitle = () => (gate.blocked ? gate.reason : disabled ? 'Drawdown requests are unavailable right now: LAS has not sent the drawdown form. Please refresh in a little while.' : undefined)

  const toolbar = (
    <div className="flex flex-wrap items-center gap-2 border-b border-[#dce5ef] px-3 py-3">
      <label className="relative">
        <span className="sr-only">Search Facilities</span>
        <Search size={14} className="pointer-events-none absolute left-2.5 top-1/2 -translate-y-1/2 text-brand-600" aria-hidden="true" />
        <input value={query} onChange={(e) => setQuery(e.target.value)} placeholder="Search Product / Application ID" className={`${FIELD} w-72! pl-8!`} />
      </label>
      <label>
        <span className="sr-only">Facility No</span>
        <input value={facilityNo} onChange={(e) => setFacilityNo(e.target.value)} placeholder="Facility No" className={`${FIELD} w-40!`} />
      </label>
      {codes.length > 0 && (
        <select aria-label="Filter by Company Code" value={company} onChange={(e) => setCompany(e.target.value)} className={`${FIELD} w-40!`}>
          <option value="">Co.Code: All</option>
          {codes.map((c) => <option key={c} value={c}>{c}</option>)}
        </select>
      )}
      <select aria-label="Filter by Status" value={status} onChange={(e) => setStatus(e.target.value)} className={`${FIELD} w-40!`}>
        {STATUS_OPTIONS.map(([key, text]) => <option key={key || 'all'} value={key}>{text}</option>)}
      </select>
      {buckets.length > 0 && (
        <select aria-label="Filter by Bucket" value={bucket} onChange={(e) => setBucket(e.target.value)} className={`${FIELD} w-40!`}>
          <option value="">All Buckets</option>
          {buckets.map((b) => <option key={b} value={b}>{b}</option>)}
        </select>
      )}
      <button type="button" onClick={reset} disabled={!filtered && !sort.key} className="h-9 w-auto! rounded-md border border-[#c5d5e5] bg-white px-3 text-[12px] font-bold uppercase tracking-wide text-navy-950 hover:border-brand-600 disabled:opacity-50">Reset</button>
      <span className="rounded-md bg-[#e8f1fc] px-2.5 py-1.5 text-[12px] font-bold text-brand-700" role="status">{rows.length} {rows.length === 1 ? 'Record' : 'Records'}</span>
      <button type="button" onClick={download} disabled={!rows.length} aria-label="Download Facility Records" title="Download Facility Records (CSV)" className="ml-auto grid h-9 w-9 place-items-center rounded-md text-navy-950 hover:bg-[#e8f1fc] disabled:opacity-50"><Download size={17} aria-hidden="true" /></button>
    </div>
  )

  const drawButton = (s, cls) => (
    <Button className={cls} onClick={() => onRequest(s)} disabled={disabled || gate.blocked} aria-disabled={disabled || gate.blocked || undefined} aria-describedby={gate.describedBy}
      title={drawTitle()} aria-label={`Request drawdown on sanction ${s.sanctionNo || s.id}`}>
      <Plus size={13} /> Draw
    </Button>
  )
  const openButton = (s) => (
    <button type="button" onClick={() => onOpen(s, 'details')} aria-label={`Open details of sanction ${s.sanctionNo || s.id}`} className="font-semibold text-brand-700 underline decoration-brand-600/40 underline-offset-4 hover:decoration-brand-700">{s.sanctionNo || s.id}</button>
  )

  return (
    <div className="grid gap-3">
      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        <Kpi label="Total Facilities" value={sum.facilities} />
        <Kpi label={`Total Limit (${currency})`} value={whole(sum.limit)} />
        <Kpi label={`Utilised (${currency})`} value={whole(sum.utilised)} />
        <Kpi label={`Available (${currency})`} value={whole(sum.available)} />
      </div>

      <Section title="Facility Records" id="dd-facilities">
        {toolbar}
        {!rows.length ? (
          <p className="px-4 py-8 text-center text-sm text-slate-600">
            {sanctions.length ? 'No facilities match these filters.' : lasUnavailable ? 'Your facilities can’t be shown right now.' : 'You have no approved sanctions to draw from yet. They appear here once LAS approves your loan.'}
          </p>
        ) : phone ? (
          <div role="list" className="grid gap-2 p-3">
            {rows.map((s, index) => {
              const used = utilisedPct(s)
              return (
                <article role="listitem" key={s.id} style={{ '--card-index': index }} className="mobile-record-card rounded-lg border border-[#dce5ef] bg-white p-3 shadow-[0_1px_2px_rgb(11_55_104/0.05)]">
                  <div className="flex items-start justify-between gap-3">
                    <div><p className="text-[10px] font-bold uppercase tracking-[0.04em] text-slate-500">Facility</p><h3 className="text-sm font-extrabold text-navy-950">{openButton(s)}</h3></div>
                    <StatusPill facility={s} />
                  </div>
                  <MobileFields>
                    <MobileField label="Product type">{sanctionProductLabel(s.productType?.label)}</MobileField>
                    <MobileField label="Bucket"><BucketPill facility={s} /></MobileField>
                    <MobileField label="Period">{dmy(s.startDate)} – {endText(s.endDate)}</MobileField>
                    <MobileField label="Limit">{fig(sanctionedOf(s))}</MobileField>
                    <MobileField label="Utilised">{fig(s.drawnAmount)}</MobileField>
                    <MobileField label="Available">{fig(availableOf(s))}</MobileField>
                    <MobileField label="Utilisation" wide><span className="flex items-center gap-2"><span className="block h-1.5 flex-1 overflow-hidden rounded-full bg-[#e6ecf3]"><span className="block h-full rounded-full bg-brand-600" style={{ width: `${used}%` }} /></span>{used.toFixed(1)}%</span></MobileField>
                  </MobileFields>
                  <div className="mt-3">{s.drawable === false ? <BlockedNote text={s.blockReason} /> : drawButton(s, 'w-full min-h-10!')}</div>
                </article>
              )
            })}
          </div>
        ) : (
          <div className="max-h-[560px] overflow-auto">
            <table className="w-full min-w-[1180px] border-separate border-spacing-0" aria-label="Your Sanctions">
              <thead>
                <tr>
                  {showCode && <SortTh column="companyCode" label="Co.Code" sort={sort} onSort={onSort} />}
                  <SortTh column="sanctionNo" label="Facility No" sort={sort} onSort={onSort} />
                  <SortTh column="id" label="Application ID" sort={sort} onSort={onSort} />
                  <th scope="col" className={TH}>Product Type</th>
                  <SortTh column="startDate" label="Start Date" sort={sort} onSort={onSort} />
                  <SortTh column="endDate" label="End Date" sort={sort} onSort={onSort} />
                  <SortTh column="limit" label="Limit Amount" sort={sort} onSort={onSort} num />
                  <th scope="col" className={TH}>Curr</th>
                  <SortTh column="utilised" label="Utilised" sort={sort} onSort={onSort} num />
                  <SortTh column="available" label="Available" sort={sort} onSort={onSort} num />
                  <SortTh column="utilisation" label="Utilisation %" sort={sort} onSort={onSort} num />
                  <SortTh column="bucket" label="Bucket" sort={sort} onSort={onSort} />
                  <SortTh column="status" label="Status" sort={sort} onSort={onSort} />
                  <th scope="col" className={`${TH} ${PIN_TH}`}>Action</th>
                </tr>
              </thead>
              <tbody>
                {rows.map((s) => {
                  const used = utilisedPct(s)
                  return (
                    <tr key={s.id} className="group hover:bg-[#eef5fc]">
                      {showCode && <td className={TD}>{s.companyCode || ''}</td>}
                      <td className={TD}>{openButton(s)}</td>
                      <td className={TD}>{s.id}</td>
                      <td className={TD}>{sanctionProductLabel(s.productType?.label)}</td>
                      <td className={`${TD} min-w-[7rem]`}>{dmy(s.startDate)}</td>
                      <td className={`${TD} min-w-[7rem]`}>{endText(s.endDate)}</td>
                      <td className={`${TD} ${NUM}`}>{fig(sanctionedOf(s))}</td>
                      <td className={TD}>{s.currency || 'INR'}</td>
                      <td className={`${TD} ${NUM}`}>{fig(s.drawnAmount)}</td>
                      <td className={`${TD} ${NUM} font-semibold text-emerald-700`}>{fig(availableOf(s))}</td>
                      <td className={`${TD} ${NUM}`}>
                        <span className="inline-flex items-center justify-end gap-2">
                          <span className="block h-1.5 w-16 overflow-hidden rounded-full bg-[#e6ecf3]" role="progressbar" aria-label={`Sanction ${s.sanctionNo || s.id} drawn`} aria-valuemin={0} aria-valuemax={100} aria-valuenow={Math.round(used)}>
                            <span className="block h-full rounded-full bg-brand-600" style={{ width: `${used}%` }} />
                          </span>
                          {Number(s.drawnAmount) ? `${used.toFixed(1)}%` : ''}
                        </span>
                      </td>
                      <td className={TD}><BucketPill facility={s} /></td>
                      <td className={TD}><StatusPill facility={s} /></td>
                      <td className={`${TD} ${PIN_TD}`}>{s.drawable === false ? <BlockedNote text={s.blockReason} /> : drawButton(s, SMALL_BTN)}</td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
          </div>
        )}
        <p className="border-t border-[#e6edf5] px-3 py-2 text-[12.5px] text-slate-600">
          Available total ({currency}): <b className="text-navy-950">{whole(shown.available)}</b> | Utilisation ({currency}): <b className="text-navy-950">{Math.round(shown.utilisationPct)}%</b>
        </p>
      </Section>
    </div>
  )
}
