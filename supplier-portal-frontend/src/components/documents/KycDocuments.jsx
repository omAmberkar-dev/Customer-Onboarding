import { useCallback, useEffect, useMemo, useState } from 'react'
import { Download, Eye, FilePlus2, FileText, Replace } from 'lucide-react'
import Loader from '../common/Loader'
import DocumentChangeDialog from './DocumentChangeDialog'
import { changeChip, documentRows } from './documentRows'
import {
  fetchDocumentChangeBlob, fetchLasDocumentBlob, fetchMyDocumentBlob, getMyDocumentChanges, getMyDocumentTransfers, getMyDocuments,
  getMyLasDocuments,
} from '../../api/vendorApi'
import { LAS_TO_PORTAL_TYPE } from '../../data/lasDocumentTypes'
import { formatFileSize } from '../../utils/formatters'
import { card } from '../finance/FinanceUi'

const TONES = {
  amber: 'border-amber-200 bg-amber-50 text-amber-900',
  green: 'border-emerald-200 bg-emerald-50 text-emerald-800',
  blue: 'border-[#b3c3e4] bg-[#eef2fb] text-brand-700',
  red: 'border-red-200 bg-red-50 text-red-700',
}
export function Chip({ chip }) {
  return <span className={`inline-block shrink-0 rounded-full border px-2 py-0.5 text-[10.5px] font-bold ${TONES[chip.tone]}`}>{chip.label}</span>
}

export const LAS_UNAVAILABLE = 'The documents our loan system holds can’t be shown right now. Please try again later.'
const btn = 'grid size-9 shrink-0 place-items-center rounded-lg text-brand-700 transition hover:bg-[#eef2fb] disabled:opacity-50'

// Opens a file in a new tab (view) or saves it under its name (download).
function openBlob(blob, name, download) {
  const url = URL.createObjectURL(blob)
  if (download) {
    const link = document.createElement('a')
    link.href = url
    link.download = name || 'document'
    document.body.appendChild(link)
    link.click()
    link.remove()
    setTimeout(() => URL.revokeObjectURL(url), 1000)
  } else {
    window.open(url, '_blank', 'noopener')
    setTimeout(() => URL.revokeObjectURL(url), 60000)
  }
}

const fileOf = (row, download) => (row.source === 'las'
  ? fetchLasDocumentBlob(row.id, download ? 'attachment' : 'inline')
  : row.source === 'request' ? fetchDocumentChangeBlob(row.id) : fetchMyDocumentBlob(row.id))

function FileActions({ row }) {
  const [busy, setBusy] = useState('')
  const [error, setError] = useState('')
  const run = async (download) => {
    setBusy(download ? 'download' : 'view')
    setError('')
    try { openBlob(await fileOf(row, download), row.name, download) } catch (err) { setError(err.message || 'Unable to load the document.') } finally { setBusy('') }
  }
  return (
    <>
      {row.previewable && <button type="button" className={btn} disabled={!!busy} onClick={() => run(false)} aria-label={`View ${row.typeLabel} ${row.name}`} title="View">{busy === 'view' ? <Loader /> : <Eye size={16} />}</button>}
      <button type="button" className={btn} disabled={!!busy} onClick={() => run(true)} aria-label={`Download ${row.typeLabel} ${row.name}`} title="Download">{busy === 'download' ? <Loader /> : <Download size={16} />}</button>
      {error && <p role="alert" className="basis-full text-[11.5px] font-semibold text-red-700">{error}</p>}
    </>
  )
}

// The customer's KYC documents on the Documents page: the files our loan system (LAS) holds in SAP, the ones uploaded with
// the application that LAS has not taken in yet, and the customer's document change requests, each with its status. An
// active customer can ask to add or replace a document (Request document change); our team reviews it first.
export default function KycDocuments() {
  const [state, setState] = useState({ loading: true })
  const [dialog, setDialog] = useState(null) // { docType, replaces } while the request form is open

  const load = useCallback(() => {
    const settle = (promise) => promise.then((value) => ({ value }), (error) => ({ error }))
    Promise.all([getMyDocuments(), getMyLasDocuments(), getMyDocumentTransfers(), getMyDocumentChanges()].map(settle)).then(([uploaded, las, transfers, changes]) => {
      setState({
        loading: false,
        uploaded: uploaded.value || {},
        uploadedError: Boolean(uploaded.error),
        las: las.error ? null : las.value?.documents || [],
        transfers: transfers.value?.transfers || {},
        requests: changes.value?.requests || [],
        allowed: Boolean(changes.value?.allowed),
        reason: changes.error ? 'Document requests can’t be made right now. Please try again later.' : changes.value?.reason || '',
      })
    })
  }, [])
  useEffect(() => { load() }, [load])

  const rows = useMemo(() => (state.loading ? [] : documentRows(state)), [state])
  const lasRows = rows.filter((r) => r.source === 'las')

  if (state.loading) return <section className={`${card} px-5 py-6`}><p role="status" className="flex items-center gap-2 text-sm font-semibold text-slate-600"><Loader /> Loading your KYC documents…</p></section>

  return (
    <section className={`${card} px-3 py-3`} aria-labelledby="kyc-docs">
      <div className="mb-2 flex flex-wrap items-center justify-between gap-2 px-1">
        <h2 id="kyc-docs" className="text-sm font-extrabold text-navy-950">Your KYC documents <span className="ml-1 rounded-full bg-[#eef2fb] px-2 py-0.5 text-[11px] font-bold text-brand-700">{rows.length}</span></h2>
        <button type="button" onClick={() => setDialog({})} disabled={!state.allowed} title={state.allowed ? undefined : state.reason}
          className="inline-flex min-h-9 items-center gap-1.5 rounded-lg border border-[#c2cdda] bg-white px-3 text-[12.5px] font-semibold text-navy-900 transition hover:border-brand-600 hover:bg-[#eef2fb] disabled:opacity-50">
          <FilePlus2 size={14} /> Request document change
        </button>
      </div>
      {!state.allowed && state.reason && <p className="mb-2 px-1 text-xs text-slate-600">{state.reason}</p>}
      {state.las === null && <p role="status" className="mb-2 rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-xs text-amber-900">{LAS_UNAVAILABLE}</p>}
      {state.uploadedError && <p role="status" className="mb-2 rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-xs text-amber-900">The documents you uploaded can’t be shown right now.</p>}
      {rows.length ? (
        <ul className="grid gap-1.5" aria-label="KYC documents">
          {rows.map((row) => (
            <li key={row.key} className="flex flex-wrap items-center gap-2 rounded-lg border border-[#e5eaf1] bg-white px-3 py-2">
              <FileText size={17} className="shrink-0 text-brand-700" aria-hidden="true" />
              <span className="min-w-0 flex-1">
                <b className="block truncate text-[13px] font-bold text-navy-950">{row.typeLabel}</b>
                <span className="block truncate text-[11.5px] text-slate-500">{[row.name, row.size ? formatFileSize(row.size) : ''].filter(Boolean).join(' · ')}</span>
              </span>
              <Chip chip={row.chip} />
              <FileActions row={row} />
              {row.source === 'las' && state.allowed && row.chip.label === 'In LAS' && (
                <button type="button" className={btn} onClick={() => setDialog({ docType: LAS_TO_PORTAL_TYPE[row.docType] || '', replaces: row.id })} aria-label={`Replace ${row.typeLabel} ${row.name}`} title="Replace"><Replace size={16} /></button>
              )}
            </li>
          ))}
        </ul>
      ) : <p className="rounded-lg bg-[#f7f9fc] px-3 py-6 text-center text-xs text-slate-500">No KYC documents yet.</p>}

      {state.requests.length > 0 && (
        <>
          <h3 className="mb-1.5 mt-4 px-1 text-[13px] font-extrabold text-navy-950">Your document requests</h3>
          <ul className="grid gap-1.5" aria-label="Document requests">
            {state.requests.map((r) => (
              <li key={r.id} className="flex flex-wrap items-center gap-2 rounded-lg border border-[#e5eaf1] bg-white px-3 py-2">
                <span className="min-w-0 flex-1">
                  <b className="block truncate text-[13px] font-bold text-navy-950">{r.kind === 'replace' ? 'Replace' : 'Add'} {r.type_label}</b>
                  <span className="block truncate text-[11.5px] text-slate-500">{[r.original_name, r.requested_at].filter(Boolean).join(' · ')}</span>
                  {r.remark && <span className="block text-[11.5px] text-slate-700">Our team: {r.remark}</span>}
                </span>
                <Chip chip={changeChip(r)} />
                <FileActions row={{ source: 'request', id: r.id, name: r.original_name, typeLabel: r.type_label, previewable: true }} />
              </li>
            ))}
          </ul>
        </>
      )}

      {dialog && (
        <DocumentChangeDialog initial={dialog} lasDocuments={lasRows} onClose={() => setDialog(null)} onSent={() => { setDialog(null); load() }} />
      )}
    </section>
  )
}
