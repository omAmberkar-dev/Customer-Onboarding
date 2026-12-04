import { useCallback, useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import {
  AlertTriangle, ArrowRight, BadgeCheck, Banknote, CalendarClock, Clock3, FileText,
  Handshake, Landmark, LifeBuoy, Replace, RefreshCw, Scale, Wallet,
} from 'lucide-react'
import AppShell from '../components/layout/AppShell'
import PageContainer from '../components/layout/PageContainer'
import { SkeletonKpis, SkeletonList, SkeletonRegion } from '../components/common/Skeleton'
import { KpiCard as FinanceKpi, Panel } from '../components/finance/FinanceUi'
import { currentPhaseOf } from '../utils/loanTracker'
import { MonthlyChart, UtilisationChart } from '../components/finance/Charts'
import { getMyActivity, getMyHome, getMyLasInvoices, getMyLoans } from '../api/vendorApi'
import useAuth from '../hooks/useAuth'
import useAutoRefresh from '../hooks/useAutoRefresh'
import useLiveRefresh from '../hooks/useLiveRefresh'
import { greetingName } from '../utils/customer'
import { formatLoanDate, formatMoney } from '../utils/loans'
import { formatCompactMoney } from '../utils/finance'
import { instalmentsOf, useFinance } from '../utils/finance'
import { daysFrom, drawdownTotal, inDays, upcomingItems } from '../utils/home'
import usePhoneLayout from '../hooks/usePhoneLayout'
import { formatServerDateTime } from '../utils/serverTime'

const card = 'rounded-[10px] border border-[#dce5ef] bg-white shadow-[0_1px_3px_rgb(16_42_76/0.04)]'

// One request's state: { data, error, loading }, with reload.
function useSection(load) {
  const [state, setState] = useState({ data: null, error: '', loading: true })
  const reload = useCallback(() => {
    setState((s) => ({ ...s, loading: true, error: '' }))
    load().then((data) => setState({ data, error: '', loading: false })).catch((err) => setState({ data: null, error: err.message || 'Unable to Load This.', loading: false }))
  }, [load])
  useEffect(() => { reload() }, [reload])
  // Fetches it quietly (the figures stay up while it loads); a failed quiet fetch leaves them as they are.
  const quiet = useCallback(() => load().then((data) => setState({ data, error: '', loading: false })).catch(() => {}), [load])
  // Something new arrived from LAS for this customer.
  useLiveRefresh(quiet)
  return { ...state, reload, quiet }
}

// A section that could not be loaded: says so (never a zero) and offers to retry.
function Unavailable({ what, onRetry }) {
  return (
    <p role="alert" className="flex flex-wrap items-center gap-2 text-xs text-slate-600">
      {what} can’t be shown right now.
      {onRetry && <button type="button" onClick={onRetry} className="inline-flex min-h-8 items-center gap-1 font-semibold text-brand-700 hover:underline"><RefreshCw size={13} /> Try again</button>}
    </p>
  )
}

const dateTime = (iso) => formatServerDateTime(iso, { day: 'numeric', month: 'short', year: 'numeric' })
// The financial overview (Dashboard = Financial Overview): LAS's own figures, each "Unavailable" when its source was
// not read, never a zero in its place.
function FinanceOverview({ finance }) {
  const { data, error, loading, reload } = finance
  if (loading && !data) return <SkeletonRegion label="Loading your loan figures…"><SkeletonKpis /></SkeletonRegion>
  if (error) return <Unavailable what="Your loan figures" onRetry={reload} />
  if (!data?.onboarded) return <p className={`${card} px-3.5 py-3 text-xs text-slate-600`}>Your Loan Account Is Being Set Up. Your Facilities and Figures Will Appear Here Once It Is Ready.</p>
  const s = data.summary
  const next = s.nextDue
  const drawdown = drawdownTotal(data.drawdowns)
  return (
    <section aria-label="Financial Overview" className="grid grid-cols-2 gap-2 sm:grid-cols-3 sm:gap-3 xl:grid-cols-6">
      <FinanceKpi valueAtBottom to="/loans" label="Total Sanctioned" value={formatCompactMoney(s.sanctioned)} valueTitle={formatMoney(s.sanctioned)} icon={Landmark} />
      <FinanceKpi valueAtBottom to="/drawdowns" label="Total Drawdown" value={formatCompactMoney(drawdown.amount, drawdown.currency)} valueTitle={formatMoney(drawdown.amount, drawdown.currency)} icon={Banknote} tone="navy" unavailable={!data.available.flows || drawdown.amount === null} />
      <FinanceKpi valueAtBottom to="/repayments" label="Total Outstanding" value={formatCompactMoney(s.outstanding)} valueTitle={formatMoney(s.outstanding)} icon={Scale} tone="amber" unavailable={s.outstanding === null} />
      <FinanceKpi valueAtBottom to="/loans" label="Available Limit" value={formatCompactMoney(s.available)} valueTitle={formatMoney(s.available)} icon={Wallet} tone="green" />
      <FinanceKpi valueAtBottom to="/repayments" label="Upcoming Payment" value={next ? formatMoney(next.total) : '—'} icon={CalendarClock} unavailable={next === null} />
      <FinanceKpi valueAtBottom to="/repayments" label="Overdue Amount" value={formatMoney(s.overdue)} icon={AlertTriangle} tone={s.overdue ? 'red' : 'green'} unavailable={s.overdue === null} />
    </section>
  )
}

// Upcoming obligations: the next instalments not yet paid, principal, interest and charges apart.
function Obligations({ finance }) {
  const schedule = finance.data?.schedule
  const today = new Date().toISOString().slice(0, 10)
  const rows = schedule ? instalmentsOf(schedule).filter((r) => r.outstanding > 0 && r.dueDate >= today).sort((a, b) => a.dueDate.localeCompare(b.dueDate)).slice(0, 4) : []
  return (
    <Panel title="Upcoming Obligations" subtitle="Your next instalments">
      {!finance.data?.onboarded ? <p className="text-xs text-slate-500">Nothing Scheduled Yet.</p>
        : schedule === null ? <p className="text-xs text-slate-500">Your schedule can’t be shown right now.</p>
          : rows.length === 0 ? <p className="rounded-lg bg-[#f7fafd] px-3 py-3 text-center text-xs text-slate-500">No upcoming instalments.</p>
            : (
              <ul className="grid gap-1.5">
                {rows.map((r) => (
                  <li key={r.id} className="rounded-lg border border-[#edf0f4] px-2.5 py-1.5">
                    <div className="flex items-center justify-between gap-2 text-[12.5px]"><b className="text-navy-900">{formatLoanDate(r.dueDate)}</b><b className="tabular-nums text-navy-950">{formatMoney(r.outstanding)}</b></div>
                    <p className="truncate text-[11px] text-slate-500">{r.disbursementNo} · principal {formatMoney(r.principal)} · interest {formatMoney(r.interest)}{r.charges ? ` · charges ${formatMoney(r.charges)}` : ''}</p>
                  </li>
                ))}
              </ul>
            )}
    </Panel>
  )
}

// What LAS records as loan activity, in the activity feed's shape: drawdowns approved, money disbursed, payments.
function financeEvents(data) {
  if (!data?.onboarded) return []
  const events = []
  for (const d of data.drawdowns || []) {
    if (d.approvedOn) events.push({ at: d.approvedOn, category: 'loan', title: 'Drawdown Approved', reference: d.applicationNo })
    if (d.disbursedOn) events.push({ at: d.disbursedOn, category: 'loan', title: `${formatMoney(d.disbursedAmount, d.currency)} disbursed`, reference: d.disbursementNo })
  }
  for (const p of data.payments || []) {
    events.push({ at: p.paymentDate, category: 'payment', title: ['confirmed', 'allocated'].includes(p.status) ? 'Payment confirmed' : p.status === 'pending' ? 'Payment received, being verified' : 'Payment not accepted', reference: p.reference || p.receiptNo })
  }
  return events
}

const CATEGORY = {
  invoice: { icon: FileText, label: 'Invoice', tone: 'bg-brand-50 text-brand-700' },
  agreement: { icon: Handshake, label: 'Agreement', tone: 'bg-emerald-50 text-emerald-700' },
  change_request: { icon: Replace, label: 'Change Request', tone: 'bg-violet-50 text-violet-700' },
  onboarding: { icon: BadgeCheck, label: 'Onboarding', tone: 'bg-amber-50 text-amber-700' },
  support: { icon: LifeBuoy, label: 'Support', tone: 'bg-sky-50 text-sky-700' },
  loan: { icon: Banknote, label: 'Loan', tone: 'bg-[#e8f1fc] text-[#0b2b52]' },
  payment: { icon: Wallet, label: 'Payment', tone: 'bg-emerald-50 text-emerald-700' },
}

function RecentActivity({ finance }) {
  const phone = usePhoneLayout()
  const [limit, setLimit] = useState(5)
  const load = useCallback(() => getMyActivity(limit), [limit])
  const { data, error, loading, reload } = useSection(load)
  const events = data ? [...data.events, ...financeEvents(finance)].sort((a, b) => String(b.at).localeCompare(String(a.at))).slice(0, limit) : []
  return (
    <section className={`${card} min-w-0 px-3.5 py-3`} aria-labelledby="home-activity">
      <div className="mb-1.5 flex items-center justify-between gap-3">
        <h2 id="home-activity" className="flex items-center gap-2 text-sm font-extrabold text-navy-950"><Clock3 size={16} className="text-brand-600" /> Recent activity</h2>
        {events.length >= 5 && limit === 5 && <button type="button" onClick={() => setLimit(50)} className="inline-flex min-h-7 items-center gap-1 text-xs font-semibold text-brand-700 hover:underline">View All <ArrowRight size={13} /></button>}
      </div>
      {loading && !data ? <SkeletonRegion label="Loading your activity…"><SkeletonList rows={4} bare /></SkeletonRegion>
        : error ? <Unavailable what="Your recent activity" onRetry={reload} />
          : events.length === 0 ? <p className="rounded-lg bg-[#f7fafd] px-4 py-4 text-center text-xs text-slate-500">No activity yet. Your uploads, agreements and requests will appear here.</p>
            : phone ? (
              <div role="list" aria-label="Recent activity" className={`grid gap-2 ${limit > 5 ? 'max-h-72 overflow-y-auto' : ''}`}>
                {events.map((e, index) => {
                  const c = CATEGORY[e.category] || CATEGORY.onboarding
                  return (
                    <article role="listitem" key={`${e.at}-${e.title}-${index}`} style={{ '--card-index': index }} className="mobile-record-card rounded-lg border border-[#edf2f7] bg-[#f8fafd] px-3 py-2">
                      <div className="flex items-start gap-2"><span className={`grid size-7 shrink-0 place-items-center rounded-md ${c.tone}`}><c.icon size={14} aria-hidden="true" /></span><div className="min-w-0 flex-1"><p className="font-bold text-navy-900">{e.title}</p><p className="mt-0.5 text-[11px] text-slate-500">{dateTime(e.at)}</p></div><span className={`shrink-0 rounded-full px-2 py-0.5 text-[10.5px] font-bold ${c.tone}`}>{c.label}</span></div>
                      {e.reference && <p className="mt-2 border-t border-[#edf2f7] pt-1.5 text-[11px] text-slate-600"><span className="font-semibold text-slate-500">Reference:</span> {e.reference}</p>}
                    </article>
                  )
                })}
              </div>
            ) : (
              <div className={`overflow-x-auto ${limit > 5 ? 'max-h-72 overflow-y-auto' : ''}`}>
                <table className="w-full min-w-[520px] text-left text-[12.5px]">
                  <thead><tr className="border-b border-[#edf2f7] text-[11px] font-semibold text-slate-500"><th className="py-1.5 pr-3 font-semibold">Date &amp; Time</th><th className="py-1.5 pr-3 font-semibold">Activity</th><th className="py-1.5 pr-3 font-semibold">Type</th><th className="py-1.5 font-semibold">Reference</th></tr></thead>
                  <tbody>
                    {events.map((e, index) => {
                      const c = CATEGORY[e.category] || CATEGORY.onboarding
                      return (
                        <tr key={`${e.at}-${e.title}-${index}`} className="border-b border-[#eef3f8] last:border-0">
                          <td className="whitespace-nowrap py-1.5 pr-3 text-slate-600"><span className="flex items-center gap-2"><span className={`grid size-6 place-items-center rounded-md ${c.tone}`}><c.icon size={13} aria-hidden="true" /></span>{dateTime(e.at)}</span></td>
                          <td className="py-1.5 pr-3 font-semibold text-navy-900">{e.title}</td>
                          <td className="py-1.5 pr-3"><span className={`inline-flex whitespace-nowrap rounded-full px-2 py-0.5 text-[10.5px] font-bold ${c.tone}`}>{c.label}</span></td>
                          <td className="py-1.5 font-medium text-slate-700">{e.reference || '—'}</td>
                        </tr>
                      )
                    })}
                  </tbody>
                </table>
              </div>
            )}
      {data?.unavailable?.length > 0 && <p className="mt-2 text-[11.5px] text-slate-500">Some Activity Can’t Be Shown Right Now.</p>}
    </section>
  )
}

const UPCOMING_ICON = { dues: Wallet, invoice: FileText, change_request: Replace }

function Upcoming({ home, loans }) {
  const items = upcomingItems(home.data, loans.data)
  return (
    <section className={`${card} px-3.5 py-3`} aria-labelledby="home-upcoming">
      <h2 id="home-upcoming" className="mb-2 flex items-center gap-2 text-sm font-extrabold text-navy-950"><CalendarClock size={16} className="text-brand-600" /> Upcoming &amp; important</h2>
      {home.loading && !home.data ? <SkeletonRegion label="Loading…"><SkeletonList rows={3} bare pill={false} /></SkeletonRegion>
        : items.length === 0 ? <p className="rounded-lg bg-[#f7fafd] px-3 py-3 text-center text-xs text-slate-500">{home.error ? 'Some details can’t be checked right now.' : 'Nothing needs your attention right now.'}</p>
          : (
            <ul className="grid gap-1.5">
              {items.map((item) => {
                const Icon = UPCOMING_ICON[item.kind]
                return (
                <li key={`${item.title}-${item.detail}`}>
                  <Link to={item.to} className="flex min-h-9 items-center gap-2.5 rounded-lg border border-[#edf0f4] px-2.5 py-1.5 transition hover:border-brand-100 hover:bg-[#f7fafd]">
                    <span className="grid size-7 shrink-0 place-items-center rounded-md bg-brand-50 text-brand-700"><Icon size={14} aria-hidden="true" /></span>
                    <span className="min-w-0 flex-1">
                      <span className="block truncate text-[12.5px] font-bold text-navy-900">{item.title}</span>
                      <span className="block truncate text-[11.5px] text-slate-500">{[item.detail, item.date && formatLoanDate(item.date)].filter(Boolean).join(' · ')}</span>
                    </span>
                    {item.date && <span className="shrink-0 rounded-full bg-amber-50 px-2 py-0.5 text-[10.5px] font-bold text-amber-800">{inDays(daysFrom(item.date))}</span>}
                  </Link>
                </li>
                )
              })}
            </ul>
          )}
    </section>
  )
}



// Home: the active customer's dashboard (the reference image), every figure from the portal or from LAS.
// Your applications at a glance: each request, its sanction, the phase it is in now, and when it was applied for.
function ApplicationsTable({ journey }) {
  const rows = journey?.onboarded ? journey.sanctions || [] : []
  if (!rows.length) return null
  return (
    <section className={`${card} px-4 py-3`} aria-labelledby="home-applications">
      <h2 id="home-applications" className="mb-2 text-sm font-extrabold text-navy-950">Your Applications</h2>
      <div className="overflow-x-auto">
        <table className="w-full min-w-[520px] text-left text-[12.5px]">
          <thead>
            <tr className="text-[10.5px] font-bold uppercase tracking-[0.04em] text-slate-500">
              <th scope="col" className="py-1.5 pr-3">Request No.</th>
              <th scope="col" className="py-1.5 pr-3">Sanction No.</th>
              <th scope="col" className="py-1.5 pr-3">Current Phase</th>
              <th scope="col" className="py-1.5 pr-3">Applied On</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((s) => (
              <tr key={s.id} className="border-t border-[#edf2f7]">
                <td className="py-2 pr-3 font-semibold text-brand-700">{s.requestNo}</td>
                <td className="py-2 pr-3">{s.sanctionNo || '—'}</td>
                <td className="py-2 pr-3"><span className="inline-flex rounded-full border border-[#b7d4f5] bg-[#e8f1fc] px-2 py-0.5 text-[11px] font-semibold text-brand-700">{currentPhaseOf(journey, s.id)?.title || '—'}</span></td>
                <td className="py-2 pr-3">{s.appliedOn ? formatLoanDate(s.appliedOn) : '—'}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  )
}

export default function HomePage() {
  // The loan journey, for the applications table at the top of the dashboard.
  const [journey, setJourney] = useState(null)
  useEffect(() => { let ignore = false; getMyLoans().then((j) => { if (!ignore) setJourney(j) }).catch(() => {}); return () => { ignore = true } }, [])
  const { profile, user } = useAuth()
  const home = useSection(getMyHome)
  const loans = useSection(getMyLoans)
  const lasInvoices = useSection(getMyLasInvoices)
  const finance = useFinance()
  // The KPIs, charts and lists stay current on their own: every 30 s while the tab is in view and when the customer returns to it,
  // besides the push-driven refresh above (some figures change with no message sent: utilisation, a due date passing, collateral).
  useAutoRefresh(() => Promise.all([home.quiet(), loans.quiet(), lasInvoices.quiet(), finance.quiet()]))

  return (
    <AppShell breadcrumb="Dashboard" heading={false}>
      <div className="mb-4 flex flex-wrap items-center justify-between gap-3 border-b border-[#dce5ef] pb-4">
        <div className="min-w-0 px-3.5  ">
          <p className="text-[11px] font-bold uppercase tracking-[0.08em] text-brand-700">Welcome back</p>
          <h1 className="mt-0.5 text-2xl font-extrabold tracking-tight text-navy-950">Hello, {greetingName(profile, user)}!</h1>
        </div>
        <div className="flex flex-wrap gap-2">
          <Link to="/loans" className="button">Apply for a loan</Link>
          <Link to="/refunds" className="button secondary">Request refund</Link>
          <Link to="/invoices" className="button secondary">View invoices</Link>
        </div>
      </div>
      <PageContainer className="grid gap-3 pb-4">
        <div className="grid gap-3 xl:grid-cols-[minmax(0,1fr)_400px]">
        </div>

        <FinanceOverview finance={finance} />

        {home.error && <Unavailable what="Your summary" onRetry={home.reload} />}

        {/* Left: loans and activity; right: what needs attention and the quick actions, so no band sits below. */}
        <div className="grid gap-3 xl:grid-cols-[minmax(0,1fr)_400px] xl:items-start">
          <div className="grid min-w-0 gap-3">
            {finance.data?.onboarded && (
              <div className="grid min-w-0 gap-3 2xl:grid-cols-2">
                <Panel title="Loan Utilisation" subtitle="Sanctioned limit, utilised and available, by facility"><UtilisationChart facilities={finance.data.facilities} /></Panel>
                <Panel title="Monthly Financial Activity" subtitle="Posted inflows and outflows">
                  <MonthlyChart monthly={finance.data.summary.monthly} height={160} />
                </Panel>
              </div>
            )}
            <RecentActivity finance={finance.data} />
          </div>
          <div className="grid min-w-0 gap-3">
            <Obligations finance={finance} />
            <Upcoming home={home} loans={loans} />
          </div>
        </div>

        {/* The applications table sits at the bottom of the Dashboard, after the figures and what needs attention. */}
        <ApplicationsTable journey={journey} />
      </PageContainer>
    </AppShell>
  )
}
