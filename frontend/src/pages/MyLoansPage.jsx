import { useCallback, useEffect, useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { ArrowLeft, Banknote, FileCheck2, ReceiptText, RefreshCw } from 'lucide-react'
import AppShell from '../components/layout/AppShell'
import PageContainer from '../components/layout/PageContainer'
import Button from '../components/common/Button'
import Loader from '../components/common/Loader'
import { Bone, SkeletonCard, SkeletonKpis, SkeletonRegion, SkeletonTable } from '../components/common/Skeleton'
import { Illustration } from '../components/common/Illustration'
import LoanTracker from '../components/loans/LoanTracker'
import FacilitiesPanel from '../components/loans/FacilitiesPanel'
import LoanDocumentDialog from '../components/loans/LoanDocumentDialog'
import LoanApplications from '../components/loans/LoanApplications'
import { CollateralHealth } from '../components/loans/Collateral'
import { DrawdownCard, InvoiceCard, SanctionCard } from '../components/loans/LoanCards'
import { getMyLoans } from '../api/vendorApi'
import useAuth from '../hooks/useAuth'
import useAutoRefresh from '../hooks/useAutoRefresh'
import useLiveRefresh from '../hooks/useLiveRefresh'
import useFocusTarget from '../hooks/useFocusTarget'
import { STAGES, homeForStage } from '../utils/stages'

const card = 'rounded-[10px] border border-[#dce5ef] bg-white shadow-[0_1px_3px_rgb(16_42_76/0.04)]'

// Before there is anything to show: onboarding not approved yet, or approved but not yet set up for loans.
function EmptyState({ active, stage }) {
  return (
    <section className={`${card} px-5 py-5 text-center`}>
      <Illustration name={active ? "processing" : "onboarding"} size={150} className="mx-auto" />
      <p className="mt-3 text-sm font-bold text-navy-900">{active ? 'Your Loan Account Is Being Set Up.' : 'Your Loans Will Appear Here Once Your Onboarding Is Approved.'}</p>
      <p className="mx-auto mt-1 max-w-sm text-xs leading-5 text-slate-500">
        {active
          ? 'As Soon as It Is Ready You Can Follow Your Loan Application, Sanction, Drawdowns and Invoices Here.'
          : 'We are still reviewing your application. You can follow its progress on your application status page.'}
      </p>
      {!active && (
        <Link to={homeForStage(stage)} className="mt-4 inline-flex min-h-9 items-center gap-2 rounded-lg border border-[#c5d5e5] bg-white px-4 text-[13px] font-semibold text-navy-900 transition hover:border-brand-600 hover:bg-[#e8f1fc] hover:text-brand-700">
          <ArrowLeft size={16} /> Back to my application
        </Link>
      )}
    </section>
  )
}

// A titled list of cards, or a line saying there are none yet.
function Section({ icon: Icon, title, items, empty, notice, children }) {
  return (
    <section aria-labelledby={`loans-${title}`} className="min-w-0">
      <h2 id={`loans-${title}`} className="mb-1.5 flex items-center gap-2 px-1 text-[13px] font-extrabold text-[#243e58]">
        <Icon size={16} className="text-brand-600" /> {title}
        {items.length > 0 && <span className="rounded-full bg-[#e8f1fc] px-2 py-0.5 text-[11px] font-bold text-brand-700">{items.length}</span>}
      </h2>
      {notice && <p role="status" className="mb-2 rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-xs text-amber-900">{notice}</p>}
      {/* One column that may shrink to its third of the row (grid-cols-1 is minmax(0, 1fr); a bare grid's automatic column grows to its widest
          content, the Collateral table, and the card ran over the next column). The table then scrolls sideways inside its own card. */}
      {items.length ? <div className="grid min-w-0 grid-cols-1 gap-2">{children}</div> : <p className={`${card} px-3.5 py-3 text-xs text-slate-500`}>{empty}</p>}
    </section>
  )
}

// My loans: the customer's loan journey as LAS carries it out, from onboarding to invoices, with each document to view
// or download. Built phone first: one column, cards instead of tables, 44px tap targets.
// The page's shape while LAS is read: the customer line, collateral figures, the applications and facilities tables, the
// four-phase tracker, then the Sanctions / Drawdowns / Invoices columns.
function LoansSkeleton() {
  return (
    <SkeletonRegion label="Loading your loans…" className="grid gap-5">
      <Bone className="-mb-3 h-3 w-56" />
      <SkeletonKpis />
      <SkeletonTable rows={2} cols={5} />
      <SkeletonTable rows={2} cols={6} />
      <div className="flex flex-wrap items-center gap-2" aria-hidden="true">
        {[0, 1, 2, 3].map((i) => <Bone key={i} className="h-8 w-36 rounded-full" />)}
      </div>
      <div className="grid gap-5 xl:grid-cols-3">
        {[0, 1, 2].map((i) => (
          <div key={i} className="grid gap-3">
            <Bone className="h-4 w-28" />
            <SkeletonCard lines={3} />
            <SkeletonCard lines={2} />
          </div>
        ))}
      </div>
    </SkeletonRegion>
  )
}

export default function MyLoansPage() {
  const { stage } = useAuth()
  const [journey, setJourney] = useState(null)
  const [error, setError] = useState('')
  const [loading, setLoading] = useState(true)
  const [viewing, setViewing] = useState(null)
  const closeViewer = useCallback(() => setViewing(null), [])

  const load = useCallback(() => {
    setLoading(true)
    setError('')
    getMyLoans()
      .then(setJourney)
      .catch((err) => setError(err.message || 'Unable to Load Your Loans. Please Try Again.'))
      .finally(() => setLoading(false))
  }, [])
  useEffect(() => { load() }, [load])
  // LAS's maker or checker acted for this customer (a sanction, drawdown or invoice moved): show it without a manual refresh.
  useLiveRefresh(() => { getMyLoans().then(setJourney).catch(() => {}) })
  // The security pledge moves in TPI with no message to the customer (initiated, then pledged), so the tracker asks again every 30 s while the tab is
  // in view, and straight away when the customer comes back to it, without a spinner over what is on screen.
  useAutoRefresh(() => getMyLoans().then(setJourney))

  const active = stage === STAGES.active
  // A notification opens its record: /loans?sanction=<id> rings that sanction's card, /loans?focus=collateral the collateral health.
  const [params] = useSearchParams()
  const sanction = /^[\w-]{1,60}$/.test(params.get('sanction') || '') ? params.get('sanction') : ''
  const target = params.get('focus') === 'collateral' ? 'loans-collateral' : sanction && `loans-sanction-${sanction}`
  useFocusTarget(target, Boolean(journey?.onboarded))
  return (
    <AppShell
      breadcrumb="Application & Sanction"
      actions={journey?.onboarded && <Button variant="secondary" className="min-h-8! px-3! text-[12.5px]!" onClick={load} disabled={loading}>{loading ? <Loader /> : <RefreshCw size={16} />} Refresh</Button>}
    >
      <PageContainer className="pb-4">
        <div>
          {loading && !journey ? (
            <LoansSkeleton />
          ) : error && !journey ? (
            <section className={`${card} px-5 py-10 text-center`}>
              <p role="alert" className="text-sm font-semibold text-red-700">{error}</p>
              <Button variant="secondary" className="mt-4" onClick={load}><RefreshCw size={16} /> Try again</Button>
            </section>
          ) : !journey?.onboarded ? (
            <EmptyState active={active} stage={stage} />
          ) : (
            <div className="grid gap-5">
              {journey.customerNo && <p className="-mb-3 break-words text-[12.5px] text-slate-500">{journey.customerName ? `${journey.customerName} · ` : ''}Customer No. {journey.customerNo}</p>}
              <div id="loans-collateral" className="rounded-[10px]"><CollateralHealth journey={journey} /></div>
              {/* Applications the customer starts here (loan_applications.py); the backend accepts them from active customers. */}
              {active && <LoanApplications sanctions={journey.sanctions} />}
              <FacilitiesPanel />
              <LoanTracker journey={journey} />

              <div className="grid min-w-0 gap-5 xl:grid-cols-3 xl:items-start">
                {error && <p role="alert" className="rounded-lg border border-red-200 bg-red-50 px-3 py-2 text-xs font-semibold text-red-700 xl:col-span-3">{error}</p>}
                <Section icon={FileCheck2} title="Sanctions" items={journey.sanctions} empty="No Sanctions Yet.">
                  {journey.sanctions.map((s) => <div key={s.id} id={`loans-sanction-${s.id}`} className="rounded-[10px]"><SanctionCard sanction={s} onView={setViewing} /></div>)}
                </Section>
                <Section icon={Banknote} title="Drawdowns" items={journey.drawdowns} empty="No Drawdowns Yet.">
                  {journey.drawdowns.map((d) => <DrawdownCard key={d.id} drawdown={d} onView={setViewing} />)}
                </Section>
                <Section
                  icon={ReceiptText}
                  title="Invoices"
                  items={journey.invoices}
                  empty="No Invoices Yet."
                  notice={journey.invoicesAvailable ? '' : 'Your Invoices Can’t Be Shown Right Now. Please Check Again Later.'}
                >
                  {journey.invoices.map((i) => <InvoiceCard key={i.id} invoice={i} onView={setViewing} />)}
                </Section>
              </div>
            </div>
          )}
        </div>
      </PageContainer>
      <LoanDocumentDialog document={viewing} onClose={closeViewer} />
    </AppShell>
  )
}
