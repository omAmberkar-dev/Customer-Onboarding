// The customer Dashboard's overview, after the LAS Overview: a typed headline sentence, a moving KPI strip, and bar-row and
// column graphs. Every figure is the customer's own LAS data (the finance read), never sample data.
import { useEffect, useMemo, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import { Panel } from '../finance/FinanceUi'
import { formatLoanDate, formatMoney } from '../../utils/loans'
import { formatCompactMoney, instalmentsOf } from '../../utils/finance'
import '../../styles/home-overview.css'

const reducedMotion = () => typeof window !== 'undefined' && window.matchMedia?.('(prefers-reduced-motion: reduce)').matches
const count = (n) => Number(n || 0).toLocaleString('en-IN')
const money = (n) => formatCompactMoney(n)
const TONE = { primary: '#1769e8', second: '#0b2b52', ok: '#1baf7a', warn: '#f79009', bad: '#d92d20', muted: '#8a94a6' }

/* The day as YYYY-MM-DD in the customer's local time (LAS and the portal both compare due dates on this day). */
const todayIso = () => {
  const d = new Date()
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`
}

/* Days past due for an instalment's due date (0 when not yet due). */
function daysPastDue(dueDate, today = todayIso()) {
  if (!dueDate || String(dueDate).slice(0, 10) >= today) return 0
  const ms = new Date(today) - new Date(String(dueDate).slice(0, 10))
  return Math.round(ms / 86400000)
}

/* Typed out once the first time the dashboard opens; a refresh of the figures never types it again. */
function useTyped(total, perChar = 16) {
  const [n, setN] = useState(0)
  const done = useRef(false)
  useEffect(() => {
    if (done.current || reducedMotion()) {
      done.current = true
      setN(total)
      return undefined
    }
    if (!total) return undefined
    const id = setInterval(() => {
      setN((x) => {
        if (x + 1 >= total) {
          clearInterval(id)
          done.current = true
          return total
        }
        return x + 1
      })
    }, perChar)
    return () => clearInterval(id)
  }, [total, perChar])
  return Math.min(n, total)
}

/* `parts`: [{ t, b }] — the bold ones are the figures. Untyped letters stay in the line (hidden), so the sentence keeps its size. */
export function OverviewHeadline({ parts }) {
  const total = parts.reduce((s, p) => s + p.t.length, 0)
  const shown = useTyped(total)
  let left = shown
  let caretPlaced = false
  return (
    <p className="ho-headline" aria-label={parts.map((p) => p.t).join('')}>
      <span aria-hidden="true">
        {parts.map((p, i) => {
          const typed = p.t.slice(0, Math.max(0, left))
          const rest = p.t.slice(typed.length)
          left -= p.t.length
          const caret = !caretPlaced && rest && shown < total
          if (caret) caretPlaced = true
          const inner = (
            <>
              {typed}
              {caret && <i className="ho-caret" />}
              {rest && <span className="ho-untyped">{rest}</span>}
            </>
          )
          return p.b ? <b key={i}>{inner}</b> : <span key={i}>{inner}</span>
        })}
      </span>
    </p>
  )
}

/* One KPI card. Each one is a link to the screen its figure comes from. */
function Kpi({ label, value, to, tone = '' }) {
  return (
    <Link to={to} className="ho-kpi" data-tone={tone || undefined} title={`${label}: ${value}`}>
      <span className="ho-kpi-l">{label}</span>
      <strong>{value}</strong>
    </Link>
  )
}

/* The KPI row, as LAS's overview: it drifts left on its own in one unbroken loop, pauses under the pointer or the keyboard, and can be
   dragged (mouse or finger) to any card. The row is a scrollable box with its scrollbar hidden (home-overview.css). The copy is hidden
   from keyboard and screen readers. With reduced motion it does not drift; it is scrolled by hand. */
const DRIFT_MS = 46000 // one pass through the row, in milliseconds
export function KpiMarquee({ items }) {
  const box = useRef(null)
  const motion = useRef({ paused: false, drag: null, moved: false })
  const [dragging, setDragging] = useState(false)

  useEffect(() => {
    const el = box.current
    if (!el || reducedMotion()) return undefined
    let frame
    let last = performance.now()
    const step = (now) => {
      const dt = now - last
      last = now
      const m = motion.current
      if (!m.paused && !m.drag) {
        const half = el.scrollWidth / 2 // the row is twice the set, so one pass is half of it
        el.scrollLeft += (half / DRIFT_MS) * dt
        if (half && el.scrollLeft >= half) el.scrollLeft -= half
      }
      frame = requestAnimationFrame(step)
    }
    frame = requestAnimationFrame(step)
    return () => cancelAnimationFrame(frame)
  }, [])

  const startDrag = (e) => {
    if (e.button !== 0) return
    motion.current.drag = { x: e.clientX, left: box.current.scrollLeft }
    motion.current.moved = false
    setDragging(true)
  }
  const moveDrag = (e) => {
    const d = motion.current.drag
    if (!d) return
    const dx = e.clientX - d.x
    if (Math.abs(dx) > 4) motion.current.moved = true
    const el = box.current
    const half = el.scrollWidth / 2
    let at = d.left - dx
    if (half) at = ((at % half) + half) % half // keep the loop going in both directions
    el.scrollLeft = at
    motion.current.drag = { x: e.clientX, left: at }
  }
  const endDrag = () => {
    if (!motion.current.drag) return
    motion.current.drag = null
    setDragging(false)
  }
  // A drag that moved the row does not also count as a click on a card.
  const swallowClick = (e) => {
    if (motion.current.moved) {
      e.preventDefault()
      e.stopPropagation()
      motion.current.moved = false
    }
  }
  const pause = (on) => () => { motion.current.paused = on }

  return (
    <div
      ref={box}
      className={`ho-carousel${dragging ? ' dragging' : ''}`}
      onPointerDown={startDrag}
      onPointerMove={moveDrag}
      onPointerUp={endDrag}
      onPointerCancel={endDrag}
      onPointerLeave={endDrag}
      onClickCapture={swallowClick}
      onMouseEnter={pause(true)}
      onMouseLeave={pause(false)}
      onFocus={pause(true)}
      onBlur={pause(false)}
    >
      <div className="ho-kpis">
        <div className="ho-kpi-set">
          {items.map((k) => <Kpi key={k.label} {...k} />)}
        </div>
        <div className="ho-kpi-set" aria-hidden="true" inert>
          {items.map((k) => <Kpi key={`copy-${k.label}`} {...k} />)}
        </div>
      </div>
    </div>
  )
}

/* Horizontal bars: label, a bar of segments on a shared scale, and the figure at the end. */
function BarRows({ rows, max, aria }) {
  const top = max || 1
  return (
    <ol className="ho-rows" aria-label={aria}>
      {rows.map((r) => (
        <li key={r.key} className="ho-row" title={r.tip}>
          <span className="ho-label">{r.label}</span>
          <span className="ho-track">
            {r.segs.map((s, j) => (s.v > 0 ? <i key={j} style={{ width: `${(s.v / top) * 100}%`, background: s.color }} /> : null))}
          </span>
          <b className="ho-value">{r.right}</b>
        </li>
      ))}
    </ol>
  )
}

/* Utilisation by facility: utilised and available against the sanctioned limit. */
export function FacilityBars({ facilities }) {
  const rows = facilities.map((f) => ({
    key: f.id || f.sanctionNo,
    label: f.sanctionNo || '—',
    segs: [{ v: f.utilised || 0, color: TONE.primary }, { v: f.available || 0, color: TONE.ok }],
    right: f.utilised ? money(f.utilised) : '0',
    tip: `Sanction ${f.sanctionNo}: limit ${formatMoney(f.sanctionedAmount)}, utilised ${formatMoney(f.utilised)}, available ${formatMoney(f.available)}`,
  }))
  const max = Math.max(...facilities.map((f) => f.sanctionedAmount || 0), 0)
  return (
    <>
      <BarRows rows={rows} max={max} aria="Utilised and available limit by facility" />
      <p className="ho-legend" style={{ marginTop: 10 }}>
        <span><i style={{ background: TONE.primary }} />Utilised</span>
        <span><i style={{ background: TONE.ok }} />Available</span>
      </p>
    </>
  )
}

// Only the past-due buckets: the same overdue amount the headline and the Overdue Amount card count.
const AGEING = [
  { key: 'd30', label: '1–30 days', test: (d) => d >= 1 && d <= 30, color: TONE.warn },
  { key: 'd60', label: '31–60 days', test: (d) => d >= 31 && d <= 60, color: TONE.bad },
  { key: 'd90', label: '61–90 days', test: (d) => d >= 61 && d <= 90, color: TONE.bad },
  { key: 'over90', label: 'Over 90 days', test: (d) => d > 90, color: TONE.bad },
]

/* Open instalments by how long they are past due (principal, interest and charges still outstanding). */
export function OverdueAgeing({ schedule, today }) {
  const open = useMemo(() => instalmentsOf(schedule).filter((r) => r.outstanding > 0), [schedule])
  const buckets = AGEING.map((b) => {
    const items = open.filter((r) => b.test(daysPastDue(r.dueDate, today)))
    return { ...b, count: items.length, amount: items.reduce((s, r) => s + r.outstanding, 0) }
  })
  const max = Math.max(...buckets.map((b) => b.amount), 0)
  if (!max) return <p className="muted text-xs">No instalment is overdue.</p>
  const rows = buckets.map((b) => ({
    key: b.key,
    label: b.label,
    segs: [{ v: b.amount, color: b.color }],
    right: (<>{money(b.amount)}<small>({count(b.count)})</small></>),
    tip: `${b.label}: ${b.count} instalment${b.count === 1 ? '' : 's'}, ${formatMoney(b.amount)}`,
  }))
  // The overdue instalments themselves, the most late first, with the sanction and the drawdown each belongs to.
  const late = open
    .map((r) => ({ ...r, days: daysPastDue(r.dueDate, today) }))
    .filter((r) => r.days > 0)
    .sort((a, b) => b.days - a.days)
  return (
    <>
      <BarRows rows={rows} max={max} aria="Outstanding instalments by days past due" />
      <ul aria-label="Overdue instalments by sanction and drawdown" className="mt-3 grid gap-1.5 text-xs">
        {late.map((r) => (
          <li key={r.id} className="flex flex-wrap items-center justify-between gap-x-3 gap-y-0.5 border-t border-[#edf2f7] pt-1.5">
            <span className="font-semibold text-navy-950">Sanction {r.sanctionNo || '—'} · Drawdown {r.disbursementNo || '—'}</span>
            <span className="tabular-nums text-slate-600">Due {formatLoanDate(r.dueDate)} · {r.days} day{r.days === 1 ? '' : 's'} late</span>
            <span className="font-semibold tabular-nums text-navy-950">{formatMoney(r.outstanding, r.currency)}</span>
          </li>
        ))}
      </ul>
    </>
  )
}

const MONTH_SHORT = (ym) => new Date(`${ym}-01T00:00:00`).toLocaleString('en-IN', { month: 'short' })

/* Outstanding instalments by due month, the overdue ones in red. SVG columns, scaled to the largest month. */
export function RepaymentByMonth({ schedule, today }) {
  const months = useMemo(() => {
    const map = new Map()
    for (const r of instalmentsOf(schedule)) {
      if (r.outstanding <= 0 || !r.dueDate) continue
      const ym = String(r.dueDate).slice(0, 7)
      const m = map.get(ym) || { ym, amount: 0, overdue: 0 }
      m.amount += r.outstanding
      if (String(r.dueDate).slice(0, 10) < today) m.overdue += r.outstanding
      map.set(ym, m)
    }
    return [...map.values()].sort((a, b) => a.ym.localeCompare(b.ym)).slice(0, 12)
  }, [schedule, today])
  if (!months.length) return <p className="muted text-xs">No instalment is left to pay.</p>
  const W = 420
  const H = 170
  const pad = { t: 10, r: 6, b: 26, l: 8 }
  const top = Math.max(...months.map((m) => m.amount), 1)
  const band = (W - pad.l - pad.r) / months.length
  const bw = Math.min(28, band * 0.6)
  const y = (v) => H - pad.b - (v / top) * (H - pad.b - pad.t)
  return (
    <>
      {/* A fixed height: the box is the column's width by 170 px, so the chart cannot grow taller than its neighbours with the width. */}
      <svg viewBox={`0 0 ${W} ${H}`} role="img" aria-label="Scheduled repayments left by due month" width="100%" height={H} preserveAspectRatio="xMidYMid meet" style={{ display: 'block', maxHeight: H }}>
        <line x1={pad.l} x2={W - pad.r} y1={H - pad.b} y2={H - pad.b} className="ho-gridline" />
        {months.map((m, i) => {
          const x = pad.l + band * i + (band - bw) / 2
          const isOver = m.overdue > 0
          return (
            <g key={m.ym}>
              <rect x={x} y={y(m.amount)} width={bw} height={Math.max(H - pad.b - y(m.amount), 0)} rx="2" fill={isOver ? TONE.bad : TONE.primary} className="ho-cols">
                <title>{`${MONTH_SHORT(m.ym)}: ${formatMoney(m.amount)}${isOver ? `, overdue ${formatMoney(m.overdue)}` : ''}`}</title>
              </rect>
              <text x={x + bw / 2} y={H - pad.b + 14} textAnchor="middle" className="ho-axis">{MONTH_SHORT(m.ym)}</text>
            </g>
          )
        })}
      </svg>
      <p className="ho-legend" style={{ marginTop: 6 }}>
        <span><i style={{ background: TONE.primary }} />Due</span>
        <span><i style={{ background: TONE.bad }} />Overdue</span>
      </p>
    </>
  )
}

/* The headline's sentence, from the customer's own figures. */
function headlineParts(finance, today = todayIso()) {
  const s = finance.summary
  const open = instalmentsOf(finance.schedule || []).filter((r) => r.outstanding > 0)
  const overdue = open.filter((r) => daysPastDue(r.dueDate, today) > 0).length
  const facilities = (finance.facilities || []).filter((f) => f.status === 'active').length
  return [
    { t: 'Your outstanding is ' },
    { t: money(s.outstanding), b: true },
    { t: ' across ' },
    { t: `${count(facilities)} ${facilities === 1 ? 'facility' : 'facilities'}`, b: true },
    { t: '. ' },
    overdue
      ? { t: `${count(overdue)} ${overdue === 1 ? 'instalment is' : 'instalments are'} overdue`, b: true }
      : { t: 'No instalment is overdue' },
    { t: '.' },
  ]
}

/* The KPI items for the strip, all from the finance read. `drawdownTotal` is the caller's (it already knows the currency). */
function kpiItems(finance, drawn) {
  const s = finance.summary
  const sanctioned = (finance.facilities || []).reduce((t, f) => t + (f.sanctionedAmount || 0), 0)
  const utilisation = sanctioned ? Math.round(((s.utilised || 0) / sanctioned) * 1000) / 10 : null
  const active = (finance.facilities || []).filter((f) => f.status === 'active').length
  return [
    { label: 'Total Sanctioned', value: money(s.sanctioned), to: '/loans' },
    { label: 'Total Drawdown', value: drawn === null || drawn === undefined ? '—' : money(drawn), to: '/drawdowns' },
    { label: 'Outstanding', value: money(s.outstanding), to: '/repayments', tone: 'amber' },
    { label: 'Available Limit', value: money(s.available), to: '/loans', tone: 'green' },
    { label: 'Utilisation', value: utilisation === null ? '—' : `${utilisation}%`, to: '/loans' },
    { label: 'Active Facilities', value: count(active), to: '/loans' },
    { label: 'Upcoming Payment', value: s.nextDue ? formatMoney(s.nextDue.total) : '—', to: '/repayments' },
    { label: 'Overdue Amount', value: s.overdue ? formatMoney(s.overdue) : '0', to: '/repayments', tone: s.overdue ? 'red' : 'green' },
  ]
}

/* The two pieces the dashboard places: the typed sentence and the KPI strip, both from the finance read. */
export function HeadlineSentence({ finance }) {
  return <OverviewHeadline parts={headlineParts(finance)} />
}

export function FinanceStrip({ finance, drawn }) {
  return <KpiMarquee items={kpiItems(finance, drawn)} />
}

export function OverviewPanels({ finance }) {
  const today = todayIso()
  return (
    <div className="grid min-w-0 gap-3 xl:grid-cols-3">
      <Panel title="Facility Utilisation" subtitle="Utilised and available limit, by facility">
        <FacilityBars facilities={finance.facilities || []} />
      </Panel>
      <Panel title="Overdue Ageing" subtitle="Overdue instalments by days past due">
        <OverdueAgeing schedule={finance.schedule || []} today={today} />
      </Panel>
      <Panel title="Repayments by Month" subtitle="Scheduled repayments left, by due month">
        <RepaymentByMonth schedule={finance.schedule || []} today={today} />
      </Panel>
    </div>
  )
}
