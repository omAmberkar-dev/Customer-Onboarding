import { useCallback, useEffect, useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router-dom'
import { ArrowLeft, CheckCircle2, Download, Eye, FileClock, LifeBuoy, RefreshCw, Send } from 'lucide-react'
import AppShell from '../components/layout/AppShell'
import PageContainer from '../components/layout/PageContainer'
import Button from '../components/common/Button'
import SigningWizard from '../components/agreement/SigningWizard'
import AgreementViewDialog from '../components/agreement/AgreementViewDialog'
import { agreementSource } from '../components/agreement/agreementSource'
import { signingMessage } from '../components/agreement/signingErrors'
import { SMALL_BUTTON, formatDate } from '../components/agreement/agreementUtils'
import { downloadAgreementDocument, listAgreements } from '../api/vendorApi'
import useAuth from '../hooks/useAuth'
import { STAGES } from '../utils/stages'
import { SkeletonDocument, SkeletonLines, SkeletonRegion } from '../components/common/Skeleton'

const panel = 'rounded-xl border border-[#b7d4f5]/80 bg-white px-4 py-10 text-center shadow-[0_6px_18px_rgb(11_55_104/0.12)] sm:px-10'
const PREPARING_POLL_MS = 30000

const supportLink = (reference) => `/support?topic=general&reference=${encodeURIComponent(reference || '')}`

function Centered({ children }) {
  return (
    <AppShell breadcrumb="Customer Agreement" heading={false}>
      <PageContainer className="max-w-xl">{children}</PageContainer>
    </AppShell>
  )
}

// Stage "approved": LAS Central has not issued the agreement yet. Checks for it now and then.
function PreparingState({ refreshProfile }) {
  useEffect(() => {
    const timer = setInterval(() => { refreshProfile().catch(() => {}) }, PREPARING_POLL_MS)
    return () => clearInterval(timer)
  }, [refreshProfile])
  return (
    <Centered>
      <section className={panel}>
        <span className="mx-auto grid size-12 place-items-center rounded-full bg-[#e8f1fc] text-brand-700"><FileClock size={26} aria-hidden="true" /></span>
        <h1 className="mt-3 text-2xl font-extrabold tracking-[-0.03em] text-navy-950">Agreement Being Prepared</h1>
        <p className="mx-auto mt-2 max-w-md text-sm leading-6 text-slate-600">Your Application Is Approved. We Are Preparing Your Customer Agreement; You Will Be Notified When It Is Ready to Sign. This Page Updates on Its Own.</p>
      </section>
    </Centered>
  )
}

// Stage "agreement_signed": read-only, with the signed copy.
function SignedState({ items }) {
  const signed = items.find((item) => item.status === 'signed' && item.signed) || items.find((item) => item.signed) || null
  const [viewing, setViewing] = useState(false)
  const [error, setError] = useState('')
  const download = async () => {
    setError('')
    try { await downloadAgreementDocument(signed.id, { signed: true, filename: signed.signed?.filename }) } catch (err) { setError(signingMessage(err)) }
  }
  return (
    <Centered>
      <section className={panel}>
        <span className="mx-auto grid size-12 place-items-center rounded-full bg-emerald-50 text-emerald-700"><CheckCircle2 size={26} aria-hidden="true" /></span>
        <h1 className="mt-3 text-2xl font-extrabold tracking-[-0.03em] text-navy-950">Agreement Signed</h1>
        {signed ? (
          <>
            <p className="mx-auto mt-2 max-w-md text-sm leading-6 text-slate-600">
              You signed agreement {signed.reference}{signed.version ? ` (Version ${signed.version})` : ''} on {formatDate(signed.signed?.signed_at)}.
            </p>
            <p className="mt-3 inline-flex items-center gap-1.5 rounded-full border border-emerald-200 bg-emerald-50 px-3 py-1 text-xs font-bold text-emerald-700"><Send size={13} aria-hidden="true" /> Sent to LAS</p>
            <div className="mt-4 flex flex-wrap justify-center gap-2">
              <Button variant="secondary" className={SMALL_BUTTON} onClick={() => setViewing(true)}><Eye size={15} /> View Signed Copy</Button>
              <Button variant="secondary" className={SMALL_BUTTON} onClick={download}><Download size={15} /> Download Signed Copy</Button>
            </div>
            {error && <p role="alert" className="mt-3 text-xs font-medium text-red-600">{error}</p>}
          </>
        ) : (
          <p className="mx-auto mt-2 max-w-md text-sm leading-6 text-slate-600">Your Signed Agreement Has Been Sent to LAS. Its Copy Is Not Available Right Now.</p>
        )}
        <p className="mx-auto mt-4 max-w-md text-xs leading-5 text-slate-500">Our Team Will Be in Touch About the Next Step.</p>
      </section>
      {signed && <AgreementViewDialog open={viewing} title={`${signed.reference} (Signed Copy)`} source={agreementSource(signed, { signed: true })} onClose={() => setViewing(false)} />}
    </Centered>
  )
}

// /agreement (onboarding: preparing, sign, signed by stage) and /agreements/:id/sign (an active customer's new version or renewal).
export default function AgreementSigningPage() {
  const { profile, stage, refreshProfile } = useAuth()
  const navigate = useNavigate()
  const { id } = useParams()
  const renewal = Boolean(id)
  const [state, setState] = useState({ status: 'loading', items: [], error: '' })
  const [notice, setNotice] = useState('')

  const load = useCallback(async () => {
    setState((current) => ({ ...current, status: 'loading', error: '' }))
    try {
      const { items, stage: serverStage } = await listAgreements()
      // The backend unlocked the account (an agreement of theirs was already signed): reload the profile so the portal opens.
      if (!renewal && serverStage && serverStage !== stage) refreshProfile().catch(() => {})
      setState({ status: 'ready', items, error: '' })
    } catch (error) {
      setState({ status: 'error', items: [], error: signingMessage(error) })
    }
  }, [renewal, stage, refreshProfile])
  const needsList = renewal || stage !== STAGES.approved
  useEffect(() => { if (needsList) load() }, [load, needsList, stage])

  if (!renewal && stage === STAGES.approved) return <PreparingState refreshProfile={refreshProfile} />

  if (state.status === 'loading') {
    return <Centered><section className={panel}><SkeletonRegion label="Loading your agreement…" className="grid gap-4"><SkeletonLines lines={2} /><SkeletonDocument className="shadow-none!" /></SkeletonRegion></section></Centered>
  }
  if (state.status === 'error') {
    return (
      <Centered>
        <section className={panel}>
          <h1 className="text-xl font-extrabold text-navy-950">Your Agreement Cannot Be Shown Right Now</h1>
          <p role="alert" className="mx-auto mt-2 max-w-md text-sm leading-6 text-slate-600">{state.error}</p>
          <Button className={`${SMALL_BUTTON} mt-4`} onClick={load}><RefreshCw size={15} /> Try Again</Button>
        </section>
      </Centered>
    )
  }

  if (!renewal && stage === STAGES.agreementSigned) return <SignedState items={state.items} />

  const sent = state.items.filter((item) => item.status === 'sent')
  const agreement = renewal
    ? sent.find((item) => String(item.id) === String(id)) || null
    : sent.find((item) => String(item.id) === String(profile?.agreement?.id)) || sent[0] || null

  const onSigned = async () => {
    if (renewal) { navigate('/agreements', { replace: true }); return }
    await refreshProfile().catch(() => {})
    load()
  }
  const onStale = () => {
    setNotice('This Agreement Changed While You Were Signing. the Latest Version Is Shown Below.')
    load()
  }

  if (!agreement) {
    return (
      <Centered>
        <section className={panel}>
          <h1 className="text-xl font-extrabold text-navy-950">{renewal ? 'This Agreement Is Not Waiting for Your Signature' : 'No Agreement Is Waiting for Your Signature'}</h1>
          <p className="mx-auto mt-2 max-w-md text-sm leading-6 text-slate-600">It May Have Been Signed Already or Replaced by Our Team.</p>
          <div className="mt-4 flex flex-wrap justify-center gap-2">
            {renewal && <Button variant="secondary" className={SMALL_BUTTON} onClick={() => navigate('/agreements')}><ArrowLeft size={15} /> Back to Agreements</Button>}
            <Button className={SMALL_BUTTON} onClick={() => { refreshProfile().catch(() => {}); load() }}><RefreshCw size={15} /> Refresh</Button>
          </div>
        </section>
      </Centered>
    )
  }

  return (
    <AppShell breadcrumb="Customer Agreement" heading={false}>
      <PageContainer wide className="vendor-workspace h-full">
        <section className="vendor-workspace__card grid min-h-0 overflow-hidden rounded-xl border border-[#b7d4f5]/80 bg-white shadow-[0_12px_36px_rgba(40,83,130,0.08)] lg:grid-cols-[240px_minmax(0,1fr)] xl:grid-cols-[260px_minmax(0,1fr)]">
          <aside className="flex min-h-0 flex-col border-b border-[#d3e7fa] bg-[#e8f1fc] p-3.5 lg:border-b-0 lg:border-r xl:p-4">
            {renewal && <Link to="/agreements" className="mb-4 inline-flex items-center gap-1.5 text-xs font-bold text-slate-600 transition hover:text-navy-900"><ArrowLeft size={15} /> Back to Agreements</Link>}
            <p className="eyebrow">{renewal ? 'New Agreement' : 'Customer Agreement'}</p>
            <h1 className="mt-3 text-2xl font-extrabold leading-[1.12] tracking-[-0.035em] text-navy-950">Sign Your Agreement</h1>
            <p className="mt-3 text-xs leading-5 text-slate-600">Read the agreement, verify the signatory’s mobile number by WhatsApp, then sign.{renewal ? ' Your current agreement stays in force until this one starts.' : ''}</p>
            <dl className="mt-3 grid gap-1.5 rounded-lg border border-[#b7d4f5]/80 bg-white/75 px-3 py-2 text-[11px]">
              <div><dt className="font-bold uppercase tracking-[0.06em] text-slate-500">Reference</dt><dd className="font-bold text-navy-900">{agreement.reference}{agreement.version ? ` · Version ${agreement.version}` : ''}</dd></div>
              {agreement.issued_at && <div><dt className="font-bold uppercase tracking-[0.06em] text-slate-500">Issued</dt><dd className="font-semibold text-navy-900">{formatDate(agreement.issued_at)}</dd></div>}
              {(agreement.effective_date || agreement.end_date) && <div><dt className="font-bold uppercase tracking-[0.06em] text-slate-500">Period</dt><dd className="font-semibold text-navy-900">{formatDate(agreement.effective_date)} - {formatDate(agreement.end_date)}</dd></div>}
            </dl>
            <Link to={supportLink(agreement.reference)} className="mt-4 inline-flex items-center gap-1.5 text-xs font-bold text-brand-700 underline-offset-2 hover:underline lg:mt-auto">
              <LifeBuoy size={14} aria-hidden="true" /> Contact Support
            </Link>
          </aside>
          <div className="flex min-h-0 min-w-0 flex-col px-4 py-3 xl:px-7">
            {notice && <p role="status" className="mb-2 rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-xs font-semibold text-amber-900">{notice}</p>}
            <SigningWizard key={agreement.id} agreement={agreement} onSigned={onSigned} onStale={onStale} />
          </div>
        </section>
      </PageContainer>
    </AppShell>
  )
}
