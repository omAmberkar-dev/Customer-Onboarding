import { useCallback, useEffect, useRef, useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { CalendarClock, Download, Eye, FileSignature, History, PenLine, RefreshCw, Send, Undo2 } from 'lucide-react'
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

const NOTE_MAX = 500
const card = 'shrink-0 overflow-hidden rounded-[10px] border border-[#e6ebf2] bg-white shadow-[0_1px_2px_rgb(11_55_104/0.06),0_2px_6px_rgb(11_55_104/0.05)]'
const cardHeading = 'flex items-center gap-2 border-b border-[#e6ebf2] bg-[#fafcfe] px-4 py-3 text-[13px] font-extrabold text-[#22354c] sm:px-5'

function StatusBadge({ status }) {
  const [text, style] = STATUS_BADGES[status] || [status || '—', STATUS_BADGES.superseded[1]]
  return <span className={`inline-flex whitespace-nowrap rounded-full border px-2.5 py-0.5 text-[11px] font-bold ${style}`}>{text}</span>
}

const period = (item) => (item.effective_date || item.end_date ? `${formatDate(item.effective_date)} - ${formatDate(item.end_date)}` : '')

// One agreement as a row: reference, version, status, period and its documents.
function AgreementRow({ item, onView, children }) {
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
        <Button variant="secondary" className={SMALL_BUTTON} onClick={() => onView(item, false)}><Eye size={15} /> View</Button>
        {item.signed && <Button variant="secondary" className={SMALL_BUTTON} onClick={() => onView(item, true)}><FileSignature size={15} /> Signed Copy</Button>}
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
            <Button variant="secondary" className={SMALL_BUTTON} disabled={busy} onClick={() => run(cancelRenewal, 'Your renewal request was withdrawn.')}>{busy ? <Loader /> : <Undo2 size={15} />} Withdraw Request</Button>
          </div>
        ) : renewal.pending_agreement_id ? (
          <p className="mt-2 text-[13px] font-semibold text-navy-900">A new agreement is ready for you to sign above.</p>
        ) : renewal.can_request ? (
          <form className="mt-2" onSubmit={(event) => { event.preventDefault(); run(() => requestRenewal({ note }), 'Your renewal request was sent.') }}>
            <label htmlFor="renewal-note" className="mb-1 block text-[11px] font-bold uppercase tracking-[0.04em] text-navy-900">Note (Optional)</label>
            <textarea id="renewal-note" ref={noteRef} className="app-field min-h-20 resize-y" value={note} maxLength={NOTE_MAX} disabled={busy} onChange={(event) => setNote(event.target.value)} placeholder="Anything you want us to know, for example details that changed" />
            <div className="mt-2 flex items-center justify-between gap-2">
              <span className="text-[11px] text-slate-500">{note.length} / {NOTE_MAX}</span>
              <Button type="submit" className={SMALL_BUTTON} disabled={busy}>{busy ? <Loader /> : <Send size={15} />} Request Renewal</Button>
            </div>
          </form>
        ) : (
          <p className="mt-2 text-xs text-slate-600">A renewal cannot be requested right now.</p>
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
    <AppShell breadcrumb="Agreements">
      <PageContainer className="flex max-w-4xl flex-col gap-4">
        <header className="flex flex-wrap items-end justify-between gap-2">
          <div>
            <p className="eyebrow">Customer Agreement</p>
            <h1 className="mt-1 text-2xl font-extrabold tracking-[-0.03em] text-navy-950">Agreements</h1>
          </div>
          <Button variant="secondary" className={SMALL_BUTTON} onClick={load} disabled={state.status === 'loading'}><RefreshCw size={15} /> Refresh</Button>
        </header>

        {state.status === 'loading' && <p role="status" className="flex items-center gap-2 text-sm font-semibold text-slate-600"><Loader /> Loading your agreements…</p>}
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
                        ? <Link to={`/agreements/${encodeURIComponent(item.id)}/sign`} className="inline-flex min-h-8 items-center gap-2 rounded-md border border-brand-600 bg-brand-600 px-4 text-[13px] font-semibold text-white transition hover:bg-[#105bb5]"><PenLine size={15} aria-hidden="true" /> Ready to Sign</Link>
                        : <span className="max-w-xs text-xs text-amber-800">{SIGNING_REASONS[item.signing?.reason] || 'This agreement cannot be signed online right now.'}</span>}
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
              ) : <p className="px-5 py-4 text-xs text-slate-600">You have no signed agreement yet.</p>}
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
