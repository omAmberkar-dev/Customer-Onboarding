import { useCallback, useEffect, useRef, useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { CalendarClock, Download, Eye, FileSignature, History, PenLine, RefreshCw, Send, Undo2 } from 'lucide-react'
import Badge from '../components/common/StatusBadge'
import AppShell from '../components/layout/AppShell'
import PageContainer from '../components/layout/PageContainer'
import Button from '../components/common/Button'
import Loader from '../components/common/Loader'
import AgreementViewDialog from '../components/agreement/AgreementViewDialog'
import { agreementSource } from '../components/agreement/agreementSource'
import { SIGNING_REASONS, signingMessage } from '../components/agreement/signingErrors'
import { SMALL_BUTTON, STATUS_BADGES, formatDate } from '../components/agreement/agreementUtils'
import { cancelRenewal, downloadAgreementDocument, getRenewal, listAgreements, requestRenewal } from '../api/vendorApi'
import useAuth from '../hooks/useAuth'
import { STAGES } from '../utils/stages'
import { SkeletonList, SkeletonRegion } from '../components/common/Skeleton'

const NOTE_MAX = 500
const card = 'shrink-0 overflow-hidden rounded-[10px] border border-[#dce5ef] bg-white shadow-[0_1px_3px_rgb(16_42_76/0.04)]'
const cardHeading = 'flex items-center gap-2 border-b border-[#dce5ef] bg-[#fafcfe] px-4 py-3 text-[13px] font-extrabold text-[#243e58] sm:px-5'

function StatusBadge({ status }) {
  const [text, tone] = STATUS_BADGES[status] || [status || '—', 'neutral']
  return <Badge tone={tone}>{text}</Badge>
}

const period = (item) => (item.effective_date || item.end_date ? `${formatDate(item.effective_date)} - ${formatDate(item.end_date)}` : '')

// One agreement as a row: reference, version, status, period and its documents.
function AgreementRow({ item, onView, children }) {
  const signedItem = Boolean(item.signed)
  const facts = [period(item), item.issued_at && `Issued ${formatDate(item.issued_at)}`, item.signed?.signed_at && `Signed ${formatDate(item.signed.signed_at)}`].filter(Boolean)
  return (
    <li className="flex flex-col gap-2 px-4 py-3 sm:flex-row sm:items-center sm:px-5">
      <div className="min-w-0 flex-1">
        <p className="flex flex-wrap items-center gap-2 text-[13px] font-extrabold text-navy-900">
          {item.reference}{item.version ? <span className="font-semibold text-slate-500">Version {item.version}</span> : null} <StatusBadge status={item.status} />
        </p>
        {facts.length > 0 && <p className="mt-0.5 text-xs text-slate-600">{facts.join(' · ')}</p>}
      </div>
      <div className="flex flex-wrap gap-2">
        {/* After signing, View opens the signed copy; the original unsigned PDF is not offered (the backend refuses it too). */}
        <Button variant="secondary" className={`${SMALL_BUTTON} bg-white! hover:bg-slate-50!`} onClick={() => onView(item, signedItem)}>{signedItem ? <FileSignature size={15} /> : <Eye size={15} />} View</Button>
        {children}
      </div>
    </li>
  )
}

// Renewal of the agreement in force (active customers): ask with an optional note, or withdraw an open request.
function RenewalCard({ renewal, focusNote, onChanged }) {
  const [note, setNote] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [done, setDone] = useState('')
  const noteRef = useRef(null)
  useEffect(() => { if (focusNote) noteRef.current?.focus() }, [focusNote, renewal])

  const run = async (action, message) => {
    setBusy(true)
    setError('')
    setDone('')
    try {
      await action()
      setNote('')
      setDone(message)
      onChanged()
    } catch (err) {
      setError(signingMessage(err))
    } finally {
      setBusy(false)
    }
  }

  const requested = renewal.renewal?.state === 'requested'
  return (
    <section className={card} aria-labelledby="renewal-heading">
      <h2 id="renewal-heading" className={cardHeading}><CalendarClock size={16} aria-hidden="true" /> Renewal</h2>
      <div className="px-4 py-3 sm:px-5">
        {renewal.end_date && <p className="text-xs text-slate-600">Your agreement {renewal.reference} ends on {formatDate(renewal.end_date)}.</p>}
        {requested ? (
          <div className="mt-2 flex flex-wrap items-center gap-3">
            <p className="text-[13px] font-semibold text-navy-900">Renewal requested{renewal.renewal?.requested_at ? ` on ${formatDate(renewal.renewal.requested_at)}` : ''}. Our team will respond soon.</p>
            <Button variant="secondary" className={SMALL_BUTTON} disabled={busy} onClick={() => run(cancelRenewal, 'Your Renewal Request Was Withdrawn.')}>{busy ? <Loader /> : <Undo2 size={15} />} Withdraw Request</Button>
          </div>
        ) : renewal.pending_agreement_id ? (
          <p className="mt-2 text-[13px] font-semibold text-navy-900">A New Agreement Is Ready for You to Sign Above.</p>
        ) : renewal.can_request ? (
          <form className="mt-2" onSubmit={(event) => { event.preventDefault(); run(() => requestRenewal({ note }), 'Your Renewal Request Was Sent.') }}>
            <label htmlFor="renewal-note" className="mb-1 block text-[11px] font-bold uppercase tracking-[0.04em] text-navy-900">Note (Optional)</label>
            <textarea id="renewal-note" ref={noteRef} className="app-field min-h-20 resize-y" value={note} maxLength={NOTE_MAX} disabled={busy} onChange={(event) => setNote(event.target.value)} placeholder="Anything You Want Us to Know, for Example Details That Changed" />
            <div className="mt-2 flex items-center justify-between gap-2">
              <span className="text-[11px] text-slate-500">{note.length} / {NOTE_MAX}</span>
              <Button type="submit" className={SMALL_BUTTON} disabled={busy}>{busy ? <Loader /> : <Send size={15} />} Request Renewal</Button>
            </div>
          </form>
        ) : (
          <p className="mt-2 text-xs text-slate-600">A Renewal Cannot Be Requested Right Now.</p>
        )}
        {done && <p role="status" className="mt-2 text-xs font-semibold text-emerald-700">{done}</p>}
        {error && <p role="alert" className="mt-2 text-xs font-medium text-red-600">{error}</p>}
      </div>
    </section>
  )
}

// Every agreement LAS Central holds for the customer: one waiting to be signed, the one in force, the history, and renewal.
export default function AgreementsPage() {
  const { stage } = useAuth()
  const [params] = useSearchParams()
  const active = stage === STAGES.active
  const [state, setState] = useState({ status: 'loading', items: [], error: '' })
  const [renewal, setRenewal] = useState(null)
  const [viewing, setViewing] = useState(null) // { item, signed }
  const [downloadError, setDownloadError] = useState('')

  const load = useCallback(async () => {
    setState((current) => ({ ...current, status: 'loading', error: '' }))
    try {
      const { items } = await listAgreements()
      setState({ status: 'ready', items, error: '' })
    } catch (error) {
      setState({ status: 'error', items: [], error: signingMessage(error) })
    }
    if (active) getRenewal().then(setRenewal).catch(() => setRenewal(null))
  }, [active])
  useEffect(() => { load() }, [load])

  const onView = useCallback((item, signed) => setViewing({ item, signed }), [])
  const closeView = useCallback(() => setViewing(null), [])

  const items = state.items
  const pending = items.filter((item) => item.status === 'sent')
  const current = items.find((item) => item.status === 'signed') || null
  const history = items.filter((item) => item !== current && item.status !== 'sent')

  const download = async (item) => {
    setDownloadError('')
    try { await downloadAgreementDocument(item.id, { signed: true, filename: item.signed?.filename }) } catch (err) { setDownloadError(signingMessage(err)) }
  }

  return (
    <AppShell breadcrumb="Agreements" actions={<Button variant="secondary" className={SMALL_BUTTON} onClick={load} disabled={state.status === 'loading'}><RefreshCw size={15} /> Refresh</Button>}>
      <PageContainer className="flex flex-col gap-4 pb-4">

        {state.status === 'loading' && <SkeletonRegion label="Loading your agreements…"><SkeletonList rows={3} /></SkeletonRegion>}
        {state.status === 'error' && (
          <div className={`${card} px-5 py-6 text-center`}>
            <p role="alert" className="text-sm font-semibold text-red-700">{state.error}</p>
            <Button className={`${SMALL_BUTTON} mt-3`} onClick={load}>Try Again</Button>
          </div>
        )}

        {state.status === 'ready' && (
          <>
            {pending.length > 0 && (
              <section className={card} aria-labelledby="pending-heading">
                <h2 id="pending-heading" className={cardHeading}><PenLine size={16} aria-hidden="true" /> Ready to Sign</h2>
                <ul className="divide-y divide-[#eef2f7]">
                  {pending.map((item) => (
                    <AgreementRow key={item.id} item={item} onView={onView}>
                      {item.can_sign
                        ? <Link to={`/agreements/${encodeURIComponent(item.id)}/sign`} style={{ color: '#0f56c7' }} className="inline-flex min-h-8 items-center gap-2 rounded-md border border-[#b7d4f5] bg-[#e8f1fc] px-4 text-[13px] font-semibold transition hover:bg-[#d3e7fa]"><PenLine size={15} aria-hidden="true" /> Ready to Sign</Link>
                        : <span className="max-w-xs text-xs text-amber-800">{SIGNING_REASONS[item.signing?.reason] || 'This Agreement Cannot Be Signed Online Right Now.'}</span>}
                    </AgreementRow>
                  ))}
                </ul>
              </section>
            )}

            <section className={card} aria-labelledby="current-heading">
              <h2 id="current-heading" className={cardHeading}><FileSignature size={16} aria-hidden="true" /> Current Agreement</h2>
              {current ? (
                <ul>
                  <AgreementRow item={current} onView={onView}>
                    <Button variant="secondary" className={SMALL_BUTTON} onClick={() => download(current)}><Download size={15} /> Download</Button>
                  </AgreementRow>
                </ul>
              ) : <p className="px-5 py-4 text-xs text-slate-600">You Have No Signed Agreement Yet.</p>}
              {downloadError && <p role="alert" className="px-5 pb-3 text-xs font-medium text-red-600">{downloadError}</p>}
            </section>

            {active && renewal && current && <RenewalCard renewal={renewal} focusNote={params.get('renew') === '1'} onChanged={load} />}

            {history.length > 0 && (
              <section className={card} aria-labelledby="history-heading">
                <h2 id="history-heading" className={cardHeading}><History size={16} aria-hidden="true" /> History</h2>
                <ul className="divide-y divide-[#eef2f7]">
                  {history.map((item) => <AgreementRow key={item.id} item={item} onView={onView} />)}
                </ul>
              </section>
            )}
          </>
        )}
      </PageContainer>
      <AgreementViewDialog
        open={Boolean(viewing)}
        title={viewing ? `${viewing.item.reference}${viewing.signed ? ' (Signed Copy)' : ''}` : ''}
        source={viewing ? agreementSource(viewing.item, { signed: viewing.signed }) : null}
        onClose={closeView}
      />
    </AppShell>
  )
}
