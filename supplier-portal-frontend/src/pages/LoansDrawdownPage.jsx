import { useCallback, useEffect, useMemo, useState } from 'react'
import { AlertCircle, Banknote, CheckCircle2, MessageSquareWarning, PencilLine, Plus, RefreshCw, XCircle } from 'lucide-react'
import AppShell from '../components/layout/AppShell'
import PageContainer from '../components/layout/PageContainer'
import Button from '../components/common/Button'
import Loader from '../components/common/Loader'
import { LasForm } from '../las/LasForms'
import { PageHeader, Panel, card } from '../components/finance/FinanceUi'
import { getDrawdownOptions, getMyDrawdowns } from '../api/vendorApi'
import { DRAWDOWN_STATUS, isReturned, sourceText, stageHint, statusOf } from '../utils/drawdowns'
import { formatLoanDate, formatMoney } from '../utils/loans'
import { formatServerDate } from '../utils/serverTime'

const OPEN_ENDED = '2999-12-31'
const windowText = (s) => `${formatLoanDate(s.startDate)} – ${s.endDate && s.endDate < OPEN_ENDED ? formatLoanDate(s.endDate) : 'Open-ended'}`
const pct = (part, whole) => (Number(whole) > 0 ? Math.min(100, Math.max(0, (Number(part) / Number(whole)) * 100)) : 0)

// One approved sanction: sanctioned, drawn and available (with how much is used), its dates and Request drawdown.
function SanctionCard({ sanction: s, onRequest, disabled }) {
  const used = pct(s.drawnAmount, s.sanctionedAmount)
  const blocked = s.drawable === false
  const titleId = `sanction-${s.id}`
  return (
    <article className="min-w-0 rounded-lg border border-[#d8e0e9] bg-white px-3 py-2.5" aria-labelledby={titleId}>
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div className="min-w-0">
          <h3 id={titleId} className="text-[13px] font-extrabold text-navy-950">Sanction {s.sanctionNo || s.id}</h3>
          <p className="text-[11px] text-slate-500">{[s.productType?.label, windowText(s)].filter(Boolean).join(' · ')}</p>
        </div>
        <Button className="min-h-8! px-3! py-1! text-[12px]!" onClick={() => onRequest(s)} disabled={blocked || disabled} title={blocked ? s.blockReason || 'This sanction cannot be drawn right now.' : undefined} aria-label={`Request drawdown on sanction ${s.sanctionNo || s.id}`}>
          <Plus size={14} /> Request drawdown
        </Button>
      </div>
      <dl className="mt-1.5 grid grid-cols-3 gap-x-3 text-[12px]">
        {[['Sanctioned', s.sanctionedAmount], ['Drawn', s.drawnAmount], ['Available', s.availableAmount]].map(([term, value]) => (
          <div key={term} className="min-w-0">
            <dt className="text-[10px] font-bold uppercase tracking-[0.06em] text-slate-500">{term}</dt>
            <dd className={`truncate font-semibold tabular-nums ${term === 'Available' ? 'text-emerald-700' : 'text-navy-900'}`}>{formatMoney(value, s.currency || 'INR')}</dd>
          </div>
        ))}
      </dl>
      <div className="mt-1.5 h-1.5 overflow-hidden rounded-full bg-[#e8edf4]" role="progressbar" aria-label={`Sanction ${s.sanctionNo || s.id} drawn`} aria-valuemin={0} aria-valuemax={100} aria-valuenow={Math.round(used)}>
        <span className="block h-full rounded-full bg-brand-600" style={{ width: `${used}%` }} />
      </div>
      {blocked && s.blockReason && <p className="mt-1.5 text-[11px] font-semibold text-slate-600">{s.blockReason}</p>}
    </article>
  )
}

// One drawdown request: its figures, LAS status, where it is, and what the customer can do.
function DrawdownRow({ drawdown: d, onCorrect }) {
  const status = statusOf(d)
  const hint = stageHint(d)
  const facts = [
    ['Sanction No.', d.sanctionNo || d.sanctionId],
    ['Start', formatLoanDate(d.startDate)],
    ['End', formatLoanDate(d.endDate)],
    ['Submitted', d.submittedAt ? formatServerDate(d.submittedAt) : ''],
    ['Transaction No.', d.transactionNo || ''],
  ].filter(([, v]) => v && v !== '—')
  return (
    <li className="min-w-0 rounded-lg border border-[#d8e0e9] bg-white px-3 py-2" aria-labelledby={`dd-${d.id}`}>
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex min-w-0 flex-wrap items-center gap-x-2 gap-y-1">
          <h3 id={`dd-${d.id}`} className="text-[13px] font-extrabold text-navy-950">{formatMoney(d.amount, d.currency || 'INR')} <span className="font-semibold text-slate-500">· Request {d.id}</span></h3>
          <span data-status={status.code} className={`inline-flex whitespace-nowrap rounded-full border px-2 py-0.5 text-[10.5px] font-bold ${status.tone}`}>{status.text}</span>
          {hint && <span className="text-[11px] font-semibold text-slate-600">{hint}</span>}
          {Number(d.round) > 1 && <span className="text-[11px] text-slate-500">Resubmitted (round {d.round})</span>}
        </div>
        <span className={`inline-flex whitespace-nowrap rounded-full px-2 py-0.5 text-[10.5px] font-bold ${d.source === 'las' ? 'bg-slate-100 text-slate-600' : 'bg-[#eef2fb] text-brand-700'}`}>{sourceText(d)}</span>
      </div>
      <dl className="mt-1 flex flex-wrap gap-x-5 gap-y-0.5 text-[12px]">
        {facts.map(([term, value]) => (
          <div key={term} className="flex min-w-0 gap-1"><dt className="text-slate-500">{term}:</dt><dd className="font-semibold text-navy-900">{value}</dd></div>
        ))}
      </dl>
      {isReturned(d) && (
        <div className="mt-1.5 flex flex-wrap items-center justify-between gap-2 rounded-lg border border-orange-200 bg-orange-50 px-3 py-1.5 text-xs text-orange-900">
          <p className="flex min-w-0 items-start gap-1.5"><MessageSquareWarning size={14} className="mt-px shrink-0" aria-hidden="true" /> <span><b>Returned by the LAS maker.</b>{d.returnRemark ? ` ${d.returnRemark}` : ' Please check the details and resubmit.'}</span></p>
          <Button className="min-h-8! px-3! py-1! text-[12px]!" onClick={() => onCorrect(d)}><PencilLine size={14} /> Correct & resubmit</Button>
        </div>
      )}
      {status.code === '03' && (
        <p className="mt-1.5 flex items-start gap-1.5 rounded-lg border border-red-200 bg-red-50 px-3 py-1.5 text-xs text-red-800">
          <XCircle size={14} className="mt-px shrink-0" aria-hidden="true" /> <span><b>Rejected.</b>{d.decisionRemark ? ` Reason: ${d.decisionRemark}` : ''}</span>
        </p>
      )}
      {status.code === '02' && (
        <p className="mt-1.5 flex items-center gap-1.5 rounded-lg border border-emerald-200 bg-emerald-50 px-3 py-1.5 text-xs text-emerald-800">
          <CheckCircle2 size={14} aria-hidden="true" /> Approved by LAS{d.transactionNo ? ` · Transaction No. ${d.transactionNo}` : ''}.
        </p>
      )}
    </li>
  )
}

const FILTERS = [['', 'All'], ...Object.entries(DRAWDOWN_STATUS).map(([code, s]) => [code, s.text])]

// Loans & Drawdown: the customer's approved sanctions, drawdown requests against them (to LAS's maker, then checker), and
// every drawdown with its LAS status. A request LAS's maker returns is corrected and resubmitted as the same request.
export default function LoansDrawdownPage() {
  const [options, setOptions] = useState(null)
  const [list, setList] = useState(null)
  const [error, setError] = useState('')
  const [loading, setLoading] = useState(true)
  const [filter, setFilter] = useState('')
  const [form, setForm] = useState(null) // { sanction, drawdown }
  const [notice, setNotice] = useState('')

  const load = useCallback(() => {
    setLoading(true)
    setError('')
    return Promise.all([getDrawdownOptions(), getMyDrawdowns()])
      .then(([opts, dds]) => {
        setOptions({ sanctions: [], choices: {}, defaults: {}, fields: [], ...(opts || {}) })
        setList({ items: Array.isArray(dds?.drawdowns) ? dds.drawdowns : [], lasUnavailable: Boolean(dds?.lasUnavailable) })
      })
      .catch((err) => setError(err?.message || 'Your drawdowns can’t be loaded right now. Please try again in a little while.'))
      .finally(() => setLoading(false))
  }, [])
  useEffect(() => { load() }, [load])
  const closeForm = useCallback(() => setForm(null), [])

  const sanctions = useMemo(() => (Array.isArray(options?.sanctions) ? options.sanctions : []), [options])
  const items = useMemo(() => [...(list?.items || [])].sort((a, b) => String(b.submittedAt || '').localeCompare(String(a.submittedAt || ''))), [list])
  const shown = filter ? items.filter((d) => statusOf(d).code === filter) : items
  const count = (code) => items.filter((d) => statusOf(d).code === code).length
  const lasDown = Boolean(options?.lasUnavailable || list?.lasUnavailable)

  const saved = (drawdown, resubmitted) => {
    setForm(null)
    const id = drawdown?.id ? ` ${drawdown.id}` : ''
    setNotice(resubmitted ? `Resubmitted. Drawdown request${id} is back with the LAS maker.` : `Sent to LAS. Drawdown request${id} is Pending with the LAS maker.`)
    load()
  }
  const correct = (d) => { setNotice(''); setForm({ drawdown: d, sanction: sanctions.find((s) => s.id === d.sanctionId) || null }) }
  const request = (s) => { setNotice(''); setForm({ sanction: s, drawdown: null }) }

  return (
    <AppShell breadcrumb="Loans & Drawdown">
      <PageContainer className="grid gap-3 pb-4">
        <PageHeader title="Loans & Drawdown" subtitle="Request drawdowns against your approved sanctions; LAS’s maker verifies and its checker approves them." onRefresh={load} loading={loading} />
        {notice && <p role="status" className="rounded-lg border border-emerald-200 bg-emerald-50 px-3 py-2 text-xs font-semibold text-emerald-800">{notice}</p>}
        {lasDown && <p role="status" className="rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-xs text-amber-900">LAS can’t be reached right now, so some of your sanctions or drawdowns can’t be shown. Please try again in a little while.</p>}

        {loading && !options ? (
          <div role="status" className="flex items-center gap-2 px-1 py-6 text-sm font-semibold text-slate-600"><Loader /> Loading your sanctions and drawdowns…</div>
        ) : error && !options ? (
          <section className={`${card} flex flex-wrap items-center justify-between gap-2 px-4 py-3`}>
            <p role="alert" className="flex items-center gap-1.5 text-sm font-semibold text-red-700"><AlertCircle size={15} aria-hidden="true" /> {error}</p>
            <Button variant="secondary" className="min-h-8! px-3! py-1! text-[12px]!" onClick={load}><RefreshCw size={14} /> Try again</Button>
          </section>
        ) : (
          <>
            {error && <p role="alert" className="text-xs font-semibold text-red-700">{error}</p>}
            <Panel title="Your sanctions" id="dd-sanctions" subtitle="Draw against an approved sanction up to what it may still draw.">
              {sanctions.length ? (
                <div className="grid gap-2 md:grid-cols-2 xl:grid-cols-3">
                  {sanctions.map((s) => <SanctionCard key={s.id} sanction={s} onRequest={request} disabled={!options?.fields?.length} />)}
                </div>
              ) : (
                !options?.lasUnavailable && <p className="text-xs text-slate-500">You have no approved sanctions to draw from yet. They appear here once LAS approves your loan.</p>
              )}
            </Panel>

            <Panel title="Drawdown requests" id="dd-requests" subtitle="Every drawdown on your sanctions, whether you requested it or LAS raised it."
              action={items.length > 0 && (
                <div className="flex flex-wrap gap-1" role="group" aria-label="Filter by status">
                  {FILTERS.map(([code, text]) => (
                    <button key={code || 'all'} type="button" onClick={() => setFilter(code)} aria-pressed={filter === code}
                      className={`rounded-full border px-2.5 py-0.5 text-[11px] font-semibold transition ${filter === code ? 'border-brand-600 bg-brand-600 text-white' : 'border-[#c2cdda] bg-white text-navy-900 hover:border-brand-600'}`}>
                      {text}{code ? ` (${count(code)})` : ` (${items.length})`}
                    </button>
                  ))}
                </div>
              )}>
              {shown.length ? (
                <ul className="grid gap-2" aria-label="Drawdown requests">
                  {shown.map((d) => <DrawdownRow key={d.id} drawdown={d} onCorrect={correct} />)}
                </ul>
              ) : list?.lasUnavailable ? null : (
                <p className="flex items-center gap-1.5 text-xs text-slate-500"><Banknote size={14} aria-hidden="true" /> {items.length ? 'No drawdowns with this status.' : 'No drawdown requests yet. Choose Request drawdown on a sanction to raise one.'}</p>
              )}
            </Panel>
          </>
        )}
      </PageContainer>
      {/* LAS's own Request a drawdown form (src/las): on this sanction, or a returned request opened to be corrected. */}
      {form && <LasForm key={form.drawdown?.id || form.sanction?.id} kind="drawdown" sanctionId={form.sanction?.id || ''} drawdown={form.drawdown} onClose={closeForm} onSaved={(d) => saved(d, Boolean(form.drawdown))} />}
    </AppShell>
  )
}
