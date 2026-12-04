import { Link } from 'react-router-dom'
import InfoTip from '../common/InfoTip'
import { useEffect, useMemo, useState } from 'react'
import { ArrowDown, ArrowUp, ChevronLeft, ChevronRight, Download, FileSpreadsheet, RefreshCw, Search, X } from 'lucide-react'
import Loader from '../common/Loader'
import { SkeletonKpis, SkeletonRegion, SkeletonTable } from '../common/Skeleton'
import { EmptyState } from '../common/Illustration'
import { downloadStatement } from '../../api/vendorApi'
import StatusBadge from '../common/StatusBadge'
import RecordCard from '../common/RecordCard'
import usePhoneLayout from '../../hooks/usePhoneLayout'
import { badgeOf, label } from '../../utils/finance'

// DSA Central's surface (.panel / .stat; human, 2026-11-19): white, a 1px blue-grey line, 10px corners, a whisper of shadow.
export const card = 'rounded-[10px] border border-[#dce5ef] bg-white shadow-[0_1px_3px_rgb(16_42_76/0.04)]'
// A row of four KPI cards: two across on a phone (compact, less scrolling), four on a wide screen.
export const KPI_GRID = 'grid grid-cols-2 gap-2 sm:gap-3 xl:grid-cols-4'

// DSA Central's stat card: the label and a tinted icon tile on one line, the figure large and bold, a caption under it.
const KPI_TONE = {
  blue: 'bg-[#eaf3ff] text-[#216ec0]',
  green: 'bg-[#e9f7f1] text-[#1f7c64]',
  amber: 'bg-[#fff5e3] text-[#936716]',
  red: 'bg-[#fff0f1] text-[#bf4252]',
  navy: 'bg-[#f0edff] text-[#7259c6]',
}
export function KpiCard({ label: name, value, valueTitle, caption, icon: Icon, tone = 'blue', unavailable = false, valueAtBottom = false, to }) {
  const tile = KPI_TONE[tone] || KPI_TONE.blue
  const figure = unavailable
    ? <p className="text-[13px] font-semibold text-slate-500">Unavailable</p>
    : <p title={valueTitle} className="min-w-0 max-w-full truncate text-base font-extrabold leading-7 tracking-[-0.02em] text-[#253e5c] sm:text-[21px]">{value}</p>
  const badge = (
    <span className="flex min-w-0 items-center gap-1.5">
      <h3 className="min-w-0 truncate text-[11.5px] font-bold tracking-[0.01em] text-[#65768d]">{name}</h3>
      <span className={`grid size-7 shrink-0 place-items-center rounded-lg ${tile}`}><Icon size={15} aria-hidden="true" /></span>
    </span>
  )
  const body = valueAtBottom ? (
    <article className={`${card} flex min-w-0 flex-col px-3.5 py-3 transition duration-200 hover:-translate-y-px hover:shadow-[0_8px_20px_rgb(40_83_130/0.08)] sm:px-4`} style={{ minHeight: 79 }}>
      <div className="flex items-center gap-2">
        <span className={`grid size-7 shrink-0 place-items-center rounded-lg ${tile}`}><Icon size={15} aria-hidden="true" /></span>
        <h3 className="min-w-0 truncate text-[11.5px] font-bold tracking-[0.01em] text-[#65768d]">{name}</h3>
      </div>
      <div className="mt-auto flex justify-end pt-1 text-right">{figure}</div>
    </article>
  ) : (
    <article className={`${card} min-w-0 px-3.5 py-3 transition duration-200 hover:-translate-y-px hover:shadow-[0_8px_20px_rgb(40_83_130/0.08)] sm:px-4`}>
      <div className="mb-2 flex items-center justify-between gap-2">
        <h3 className="min-w-0 truncate text-[11.5px] font-bold tracking-[0.01em] text-[#65768d]">{name}</h3>
        <span className={`grid size-7 shrink-0 place-items-center rounded-lg ${tile}`}><Icon size={15} aria-hidden="true" /></span>
      </div>
      {figure}
      {caption && <p className="mt-1 truncate text-[11.5px] text-[#65768c]" title={caption}>{caption}</p>}
    </article>
  )
  return to ? <Link to={to} className="block rounded-[10px] no-underline hover:no-underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-600/40">{body}</Link> : body
}

export const StatusPill = ({ status, text }) => <StatusBadge tone={badgeOf(status)}>{text || label(status)}</StatusBadge>

// A record's details: a sheet from the bottom on a phone, a centred dialog from tablet up. Closes on Escape and outside.
export function Drawer({ title, titleId, status, onClose, children, wide = false }) {
  useEffect(() => {
    const onKey = (e) => { if (e.key === 'Escape') onClose() }
    document.addEventListener('keydown', onKey)
    return () => document.removeEventListener('keydown', onKey)
  }, [onClose])
  return (
    <div className="fixed inset-0 z-[90] flex items-end justify-center bg-slate-950/40 sm:items-center sm:p-4" role="presentation" onMouseDown={(e) => e.target === e.currentTarget && onClose()}>
      <div role="dialog" aria-modal="true" aria-labelledby={titleId} className={`max-h-[90svh] w-full ${wide ? 'max-w-2xl' : 'max-w-lg'} overflow-y-auto rounded-t-xl bg-white p-4 shadow-2xl sm:rounded-xl`}>
        <div className="mb-2 flex items-start justify-between gap-3">
          <div className="min-w-0">
            <h2 id={titleId} className="break-words text-sm font-extrabold text-navy-950">{title}</h2>
            {status && <div className="mt-1 flex flex-wrap gap-1">{status}</div>}
          </div>
          <button type="button" onClick={onClose} className="interactive-icon" aria-label="Close"><X size={18} /></button>
        </div>
        {children}
      </div>
    </div>
  )
}

// Label / value pairs, two across.
export const Facts = ({ rows }) => (
  <dl className="grid grid-cols-2 gap-x-4 gap-y-2 text-[12.5px]">
    {rows.map(([term, value]) => <div key={term} className="min-w-0"><dt className="text-[10.5px] font-bold uppercase tracking-[0.04em] text-slate-500">{term}</dt><dd className="break-words font-semibold text-navy-900">{value}</dd></div>)}
  </dl>
)

// A small heading inside a drawer.
export const SubHeading = ({ children }) => <h3 className="mb-1 mt-3 text-[11px] font-bold uppercase tracking-[0.05em] text-slate-500">{children}</h3>

export function Panel({ title, subtitle, tip, action, children, className = '', id }) {
  const headingId = id || `panel-${String(title).toLowerCase().replace(/\W+/g, '-')}`
  return (
    <section className={`${card} min-w-0 px-4 py-3.5 ${className}`} aria-labelledby={headingId}>
      <div className="mb-3 flex flex-wrap items-start justify-between gap-2">
        <div className="min-w-0">
          <h2 id={headingId} className="flex items-center text-sm font-bold text-navy-950">{title}<InfoTip>{tip}</InfoTip></h2>
          {subtitle && <p className="mt-1 text-[12px] leading-5 text-[#64778c]">{subtitle}</p>}
        </div>
        {action}
      </div>
      {children}
    </section>
  )
}

// A page's Refresh, for the actions of its heading (AppShell's LAS-style page heading).
export function RefreshButton({ onRefresh, loading }) {
  return (
    <button type="button" onClick={onRefresh} disabled={loading} className="inline-flex min-h-8 items-center gap-1.5 rounded-lg border border-[#c5d5e5] bg-white px-3 text-[12.5px] font-semibold text-navy-900 transition hover:border-brand-600 hover:bg-[#e8f1fc] disabled:opacity-50">
      {loading ? <Loader /> : <RefreshCw size={14} />} Refresh
    </button>
  )
}

// What a screen shows before or instead of its figures.
export function LoadState({ finance, children }) {
  const { data, error, loading, reload } = finance
  if (loading && !data) {
    return (
      <SkeletonRegion label="Loading Your Loan Figures…" className="grid gap-3">
        <SkeletonKpis className={KPI_GRID} />
        <SkeletonTable rows={6} cols={6} />
      </SkeletonRegion>
    )
  }
  if (error && !data) {
    return (
      <section className={card}>
        <EmptyState art="error" title="We Couldn’t Load This Screen">
        <p role="alert" className="text-xs font-semibold text-red-700">{error}</p>
        <button type="button" onClick={reload} className="mt-1 inline-flex min-h-8 items-center gap-1.5 rounded-lg border border-[#c5d5e5] bg-white px-3 text-xs font-semibold text-navy-900 hover:bg-[#e8f1fc]"><RefreshCw size={14} /> Try again</button>
        </EmptyState>
      </section>
    )
  }
  if (!data?.onboarded) {
    return <section className={card}><EmptyState art="onboarding" title="Your Loan Account Is Being Set Up." detail="Your facilities and transactions will appear here once it is ready." /></section>
  }
  return children(data)
}

export const Unavailable = ({ what }) => (
  <p role="status" className="rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-xs text-amber-900">{what} can’t be shown right now. Please check again later.</p>
)

// The filter row above a table: date range, the selects each screen needs, and a search box.
export function FilterBar({ filters, onChange, selects = [], search = true, dateLabel = 'Date' }) {
  const set = (key) => (e) => onChange({ ...filters, [key]: e.target.value })
  const field = 'h-9 rounded-lg border border-[#c5d5e5] bg-white px-2.5 text-xs text-navy-900 outline-none focus:border-brand-600 focus:ring-2 focus:ring-brand-600/20'
  const active = Object.values(filters).some(Boolean)
  return (
    <div className="flex flex-wrap items-end gap-2" role="group" aria-label="Filters">
      <label className="grid gap-0.5 text-[10.5px] font-semibold text-slate-500">{dateLabel} from<input type="date" value={filters.from} max={filters.to || undefined} onChange={set('from')} className={field} /></label>
      <label className="grid gap-0.5 text-[10.5px] font-semibold text-slate-500">to<input type="date" value={filters.to} min={filters.from || undefined} onChange={set('to')} className={field} /></label>
      {selects.map(({ key, label: name, options }) => (
        <label key={key} className="grid gap-0.5 text-[10.5px] font-semibold text-slate-500">{name}
          <select value={filters[key]} onChange={set(key)} className={`${field} min-w-32`}>
            <option value="">All</option>
            {options.map(([value, text]) => <option key={value} value={value}>{text}</option>)}
          </select>
        </label>
      ))}
      {search && (
        <label className="relative grid min-w-44 flex-1 gap-0.5 text-[10.5px] font-semibold text-slate-500 sm:max-w-64">Search
          <Search size={14} className="pointer-events-none absolute bottom-2.5 left-2.5 text-slate-400" aria-hidden="true" />
          <input value={filters.search} onChange={set('search')} placeholder="Reference, UTR, Description…" className={`${field} pl-8`} />
        </label>
      )}
      {active && <button type="button" onClick={() => onChange(Object.fromEntries(Object.keys(filters).map((k) => [k, ''])))} className="h-9 px-2 text-xs font-semibold text-brand-700 hover:underline">Clear</button>}
    </div>
  )
}

// PDF and Excel statements of a section, with the screen's filters (search stays on screen: it is not a statement filter).
export function StatementButtons({ section, filters, disabled }) {
  const [busy, setBusy] = useState('')
  const [error, setError] = useState('')
  const statementFilters = Object.fromEntries(Object.entries(filters).filter(([key]) => key !== 'search'))
  const get = async (format) => {
    setBusy(format)
    setError('')
    try { await downloadStatement(section, format, statementFilters) } catch (err) { setError(err.message) } finally { setBusy('') }
  }
  const btn = 'inline-flex min-h-9 items-center gap-1.5 rounded-lg border border-[#c5d5e5] bg-white px-3 text-[12.5px] font-semibold text-navy-900 transition hover:border-brand-600 hover:bg-[#e8f1fc] disabled:opacity-50'
  return (
    <div className="flex flex-wrap items-center gap-2">
      <button type="button" className={btn} disabled={disabled || !!busy} onClick={() => get('pdf')}>{busy === 'pdf' ? <Loader /> : <Download size={14} />} PDF statement</button>
      <button type="button" className={btn} disabled={disabled || !!busy} onClick={() => get('xlsx')}>{busy === 'xlsx' ? <Loader /> : <FileSpreadsheet size={14} />} Excel</button>
      {error && <p role="alert" className="w-full text-xs font-semibold text-red-700">{error}</p>}
    </div>
  )
}

// A compact, sortable, paged table. columns: [{ key, label, render?, align?, sort? (value to sort by), nowrap? }].
const PAGE = 25
export function DataTable({ columns, rows, empty, initialSort, rowKey = (r) => r.id, onRowClick, minWidth = 760, caption }) {
  const [sort, setSort] = useState(initialSort || { key: columns[0].key, dir: 'desc' })
  const [page, setPage] = useState(0)
  const phone = usePhoneLayout()
  const sorted = useMemo(() => {
    const col = columns.find((c) => c.key === sort.key) || columns[0]
    const value = col.sort || ((r) => r[col.key])
    return [...rows].sort((a, b) => {
      const x = value(a), y = value(b)
      const cmp = typeof x === 'number' && typeof y === 'number' ? x - y : String(x ?? '').localeCompare(String(y ?? ''))
      return sort.dir === 'asc' ? cmp : -cmp
    })
  }, [rows, sort, columns])
  const pages = Math.max(1, Math.ceil(sorted.length / PAGE))
  const current = Math.min(page, pages - 1)
  const shown = sorted.slice(current * PAGE, current * PAGE + PAGE)
  if (!rows.length) return <div className="rounded-lg bg-[#f7fafd]"><EmptyState compact size={96} art="empty" detail={empty} /></div>
  return (
    <div>
      {phone ? (
        <>
          <div className="mb-2 flex items-center justify-between gap-2">
            <label className="flex min-w-0 flex-1 items-center gap-2 text-xs font-semibold text-slate-600">Sort by
              <select value={sort.key} onChange={(event) => { setSort((current) => ({ ...current, key: event.target.value })); setPage(0) }} className="app-field min-h-10! min-w-0 flex-1 py-1! text-xs!">
                {columns.map((column) => <option key={column.key} value={column.key}>{column.label}</option>)}
              </select>
            </label>
            <button type="button" aria-label={`Sorted ${sort.dir === 'asc' ? 'ascending' : 'descending'}. Switch to ${sort.dir === 'asc' ? 'descending' : 'ascending'}`} onClick={() => { setSort((current) => ({ ...current, dir: current.dir === 'asc' ? 'desc' : 'asc' })); setPage(0) }} className="inline-flex min-h-10 shrink-0 items-center justify-center gap-1 rounded-md border border-[#dce5ef] bg-white px-3 text-xs font-semibold text-brand-700 transition hover:bg-[#e8f1fc]">
              {sort.dir === 'asc' ? <ArrowUp size={14} aria-hidden="true" /> : <ArrowDown size={14} aria-hidden="true" />}{sort.dir === 'asc' ? 'Ascending' : 'Descending'}
            </button>
          </div>
          <div className="grid gap-2" aria-label={caption} role={caption ? 'list' : undefined}>
            {shown.map((r, index) => {
              const [lead, ...rest] = columns
              const badgeColumn = rest.find((c) => c.badge || c.label === 'Status')
              return (
                <RecordCard key={rowKey(r)} role={caption ? 'listitem' : undefined} index={index} onOpen={onRowClick ? () => onRowClick(r) : undefined}
                  eyebrow={lead.label} title={lead.render ? lead.render(r) : (r[lead.key] ?? '—')}
                  badge={badgeColumn ? (badgeColumn.render ? badgeColumn.render(r) : r[badgeColumn.key]) : undefined}
                  fields={rest.filter((c) => c !== badgeColumn).map((c) => ({ label: c.label, value: c.render ? c.render(r) : r[c.key], wide: c.nowrap === false, figure: c.align === 'right' }))} />
              )
            })}
          </div>
        </>
      ) : (
      <div className="overflow-x-auto">
        <table className="w-full text-left text-[12.5px]" style={{ minWidth }}>
          {caption && <caption className="sr-only">{caption}</caption>}
          <thead>
            <tr className="border-b border-[#edf2f7] bg-[#f7fafd] text-[10.5px] font-bold uppercase tracking-[0.03em] text-slate-500">
              {columns.map((c) => {
                const on = sort.key === c.key
                return (
                  <th key={c.key} scope="col" aria-sort={on ? (sort.dir === 'asc' ? 'ascending' : 'descending') : undefined} className={`px-2.5 py-1.5 font-bold ${c.align === 'right' ? 'text-right' : ''}`}>
                    <button type="button" onClick={() => setSort({ key: c.key, dir: on && sort.dir === 'desc' ? 'asc' : 'desc' })} className={`inline-flex items-center gap-1 uppercase hover:text-brand-700 ${c.align === 'right' ? 'flex-row-reverse' : ''}`}>
                      {c.label}{on && (sort.dir === 'asc' ? <ArrowUp size={11} /> : <ArrowDown size={11} />)}
                    </button>
                  </th>
                )
              })}
            </tr>
          </thead>
          <tbody>
            {shown.map((r) => (
              <tr key={rowKey(r)} onClick={onRowClick ? () => onRowClick(r) : undefined} className={`border-b border-[#eef3f8] last:border-0 ${onRowClick ? 'cursor-pointer hover:bg-[#e8f1fc]/50' : ''}`}>
                {columns.map((c) => (
                  <td key={c.key} className={`px-2.5 py-1.5 align-middle ${c.align === 'right' ? 'text-right tabular-nums' : ''} ${c.nowrap !== false ? 'whitespace-nowrap' : ''}`}>{c.render ? c.render(r) : (r[c.key] ?? '—')}</td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      )}
      {pages > 1 && (
        <div className="flex items-center justify-between gap-2 border-t border-[#edf0f4] pt-2 text-xs text-slate-600">
          <span>{current * PAGE + 1}–{Math.min(sorted.length, current * PAGE + PAGE)} of {sorted.length}</span>
          <span className="flex gap-1">
            <button type="button" aria-label="Previous Page" disabled={current === 0} onClick={() => setPage(current - 1)} className="grid size-10 place-items-center rounded-md border border-[#dce5ef] disabled:opacity-40 sm:size-8"><ChevronLeft size={14} /></button>
            <button type="button" aria-label="Next Page" disabled={current >= pages - 1} onClick={() => setPage(current + 1)} className="grid size-10 place-items-center rounded-md border border-[#dce5ef] disabled:opacity-40 sm:size-8"><ChevronRight size={14} /></button>
          </span>
        </div>
      )}
    </div>
  )
}
