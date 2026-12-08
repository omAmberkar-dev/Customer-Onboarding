import { Fragment, useMemo, useRef, useState } from 'react'
import { AlertCircle, Eye, FileText, Info, UploadCloud, X } from 'lucide-react'
import StatusBadge from '../common/StatusBadge'
import Loader from '../common/Loader'
import { Bone, SkeletonRegion } from '../common/Skeleton'
import FormSection from './FormSection'
import FlagNote from '../common/FlagNote'
import { useFlags } from '../../context/flags-context'
import { DOCUMENT_ACCEPT, documentProblem, documentTypes, slotKey, typeMeta } from '../../data/documentTypes'
import { documentPreviewItems, fileKey, isImageName, newDocumentId, uploadedDocumentId } from '../../utils/documentPreview'
import { usePreviewFile } from './usePreviewFile'

// `files` are this type's picked files that are not uploaded yet (uploading, or failed, see `uploadState`); `existing` are the uploaded ones.
// `required`: a mandatory type (marked *); `missing`: a mandatory type still without an uploaded file once the customer tried to
// go on, said under the slot until one is uploaded (LAS, 2026-11-11).
function DocumentSlot({ type, files, onPick, onRemovePicked, onRetry, uploadState = {}, existing = [], onDeleteExisting, onPreview, flag, onConfirm, onUnconfirm, required = false, missing = false, hideHeader = false, dock = false, headless = false, controlRef = null }) {
  const inputRef = useRef(null)
  // A returned application takes only the documents LAS asked for (its flag); the rest can be viewed, not replaced or removed.
  const { restrict, allDocuments } = useFlags()
  const locked = restrict && !flag && !allDocuments // a whole-application return opens every document
  const [dragActive, setDragActive] = useState(false)
  const [problem, setProblem] = useState('')
  const multiple = type.max > 1
  const full = multiple && existing.length + files.length >= type.max
  const busy = files.some((file) => uploadState[fileKey(type.key, file)]?.status === 'uploading')
  // An uploaded file is removed after a quick "Remove this document?" confirmation.
  const [confirming, setConfirming] = useState('')
  const [deleting, setDeleting] = useState('')
  const [rowError, setRowError] = useState({})
  const idOf = (file) => file.blob_name || file.original_name

  const removeExisting = async (file) => {
    setDeleting(idOf(file))
    setRowError({})
    try {
      await onDeleteExisting(type.key, file)
      setConfirming('')
    } catch (err) {
      setRowError({ [idOf(file)]: err.message || 'Unable to Remove the Document. Please Try Again.' })
    } finally {
      setDeleting('')
    }
  }

  const addFiles = (fileList) => {
    const incoming = Array.from(fileList || [])
    if (incoming.length === 0) return
    const bad = incoming.map(documentProblem).find(Boolean)
    if (bad) {
      // A file that cannot be uploaded (type or size) is ignored without an error where there is no slot on screen: the document stays.
      if (!headless) setProblem(bad)
      return
    }
    // A single-file slot swaps its file for the new one; a multi-file slot adds until it is full. The file is uploaded right away.
    const next = multiple ? incoming : incoming.slice(0, 1)
    if (multiple && existing.length + files.length + next.length > type.max) {
      setProblem(`You can attach up to ${type.max} files here.`)
      return
    }
    setProblem('')
    onPick(type.key, next)
  }

  const remove = (file) => {
    setProblem('')
    onRemovePicked(type.key, file)
  }

  // The preview panel beside the list drives this slot (its Change button and its drop zone) when the upload button is docked there.
  if (controlRef) controlRef.current = { pick: () => inputRef.current?.click(), addFiles }

  return (
    <div id={`doc-${type.key}`} data-missing={missing || undefined} className={`${headless ? 'hidden ' : ''}flex h-full min-w-0 flex-col ${hideHeader ? '' : 'rounded-lg border bg-white px-2.5 py-2'} ${flag?.status === 'open' || missing ? 'rounded-lg border border-red-300 bg-red-50/40 p-2' : hideHeader ? '' : 'border-slate-200'}`}>
      {!headless && !hideHeader && (
        <div className="mb-1.5">
          <p className="text-xs font-bold text-navy-900">
            {type.label}
            {required && <span className="ml-1 text-red-600" aria-label="Mandatory">*</span>}
          </p>
        </div>
      )}
      {!headless && hideHeader && type.hint && <p className="mb-2 text-[12px] leading-4 text-slate-500">{type.hint}</p>}

      <input
        ref={inputRef}
        type="file"
        accept={DOCUMENT_ACCEPT}
        multiple={type.max > 1}
        className="hidden"
        tabIndex={-1}
        onChange={(event) => { addFiles(event.target.files); event.target.value = '' }}
      />

      {!headless && existing.length > 0 && (
        <ul className="mb-2 flex min-w-0 flex-col gap-1.5">
          {existing.map((file) => {
            const id = idOf(file)
            const busy = deleting === id
            return (
              <li key={id} className="min-w-0 overflow-hidden rounded-lg border border-slate-200 bg-slate-50 px-2.5 py-1.5">
                <div className="flex items-center gap-2">
                  <FileText size={16} className="shrink-0 text-slate-500" aria-hidden="true" />
                  <span className="min-w-0 flex-1 basis-0 overflow-hidden">
                    {onPreview && file.blob_name
                      ? <button type="button" onClick={() => onPreview(uploadedDocumentId(file))} className="block max-w-full truncate text-left font-bold text-navy-900 hover:text-brand-700 hover:underline" style={FILE_NAME_STYLE} title={file.original_name}>{file.original_name}</button>
                      : <span className="block truncate font-bold text-navy-900" style={FILE_NAME_STYLE} title={file.original_name}>{file.original_name}</span>}
                  </span>
                  <StatusBadge tone="success" size="xs">Uploaded</StatusBadge>
                  {onPreview && file.blob_name && (
                    <button type="button" onClick={() => onPreview(uploadedDocumentId(file))} aria-label={`Preview ${file.original_name}`} title="Preview" className="grid size-6 shrink-0 place-items-center rounded-md text-slate-500 transition hover:bg-slate-200 hover:text-brand-700">
                      <Eye size={14} />
                    </button>
                  )}
                  {onDeleteExisting && file.blob_name && !locked && (
                    <button
                      type="button"
                      onClick={() => { setRowError({}); setConfirming(confirming === id ? '' : id) }}
                      disabled={busy}
                      aria-label={`Remove ${file.original_name}`}
                      title="Remove"
                      className="grid size-6 shrink-0 place-items-center rounded-md text-red-500 transition hover:bg-red-50 disabled:opacity-50"
                    >
                      {busy ? <Loader /> : <X size={14} />}
                    </button>
                  )}
                </div>
                {confirming === id && (
                  <div className="mt-1.5 flex flex-wrap items-center justify-between gap-2 border-t border-slate-200 pt-1.5" role="group" aria-label="Confirm Removal">
                    <p className="text-[11px] font-semibold text-slate-700">Remove This Document?</p>
                    <div className="flex gap-1.5">
                      <button type="button" onClick={() => removeExisting(file)} disabled={busy} className="inline-flex h-7 items-center gap-1.5 rounded-md border border-red-200 bg-white px-2.5 text-red-700 transition hover:bg-red-50 disabled:opacity-50" style={{ fontSize: '0.75rem', fontWeight: 700 }}>
                        {busy ? <Loader /> : null} Remove
                      </button>
                      <button type="button" onClick={() => setConfirming('')} disabled={busy} className="inline-flex h-7 items-center rounded-md border border-slate-300 bg-white px-2.5 text-slate-700 transition hover:bg-slate-50 disabled:opacity-50" style={{ fontSize: '0.75rem', fontWeight: 700 }}>
                        Keep
                      </button>
                    </div>
                  </div>
                )}
                {rowError[id] && <p role="alert" className="mt-1 text-[11px] font-medium leading-4 text-red-600">{rowError[id]}</p>}
              </li>
            )
          })}
        </ul>
      )}

      {!headless && files.length > 0 && (
        <ul className="mb-2 flex min-w-0 flex-col gap-1.5">
          {files.map((file, index) => {
            const state = uploadState[fileKey(type.key, file)] || { status: 'uploading' }
            const failed = state.status === 'failed'
            return (
            <li key={fileKey(type.key, file)} className={`min-w-0 overflow-hidden rounded-lg border px-2.5 py-1.5 ${failed ? 'border-red-200 bg-red-50/60' : 'border-emerald-200 bg-emerald-50/60'}`}>
             <div className="flex items-center gap-2">
              <FileText size={16} className={`shrink-0 ${failed ? 'text-red-600' : 'text-emerald-700'}`} aria-hidden="true" />
              <span className="min-w-0 flex-1 basis-0 overflow-hidden">
                {onPreview
                  ? <button type="button" onClick={() => onPreview(newDocumentId(type.key, index))} className="block max-w-full truncate text-left font-bold text-navy-900 hover:text-brand-700 hover:underline" style={FILE_NAME_STYLE} title={file.name}>{file.name}</button>
                  : <span className="block truncate font-bold text-navy-900" style={FILE_NAME_STYLE} title={file.name}>{file.name}</span>}
              </span>
              {failed
                ? <span className="shrink-0 rounded-full bg-red-100 px-2 py-0.5 text-[10px] font-bold text-red-700">Not Uploaded</span>
                : <span className="inline-flex shrink-0 items-center gap-1 text-[11px] font-semibold text-slate-600" role="status"><Loader /> Uploading…</span>}
              {onPreview && (
                <button type="button" onClick={() => onPreview(newDocumentId(type.key, index))} aria-label={`Preview ${file.name}`} title="Preview" className="grid size-6 shrink-0 place-items-center rounded-md text-slate-500 transition hover:bg-emerald-100 hover:text-brand-700">
                  <Eye size={14} />
                </button>
              )}
              {!failed && state.status === 'uploading' ? null : (
              <button
                type="button"
                onClick={() => remove(file)}
                aria-label={`Remove ${file.name}`}
                title="Remove"
                className="grid size-6 shrink-0 place-items-center rounded-md text-red-500 transition hover:bg-red-50"
              >
                <X size={14} />
              </button>
              )}
             </div>
             {failed && (
              <div className="mt-1 flex flex-wrap items-start justify-between gap-2">
                <p role="alert" className="min-w-0 flex-1 text-[11px] font-medium leading-4 text-red-700">{state.error}</p>
                <button type="button" onClick={() => onRetry(type.key, file)} className="inline-flex h-7 shrink-0 items-center rounded-md border border-red-200 bg-white px-2.5 text-red-700 transition hover:bg-red-50" style={{ fontSize: '0.75rem', fontWeight: 700 }}>Retry</button>
              </div>
             )}
            </li>
            )
          })}
        </ul>
      )}

      {(!full || type.max === 1) && !locked && !dock && (
        <button
          type="button"
          disabled={busy}
          onClick={() => inputRef.current?.click()}
          onDragOver={(event) => { event.preventDefault(); setDragActive(true) }}
          onDragLeave={() => setDragActive(false)}
          onDrop={(event) => { event.preventDefault(); setDragActive(false); addFiles(event.dataTransfer.files) }}
          aria-label={`${files.length === 0 && existing.length === 0 ? 'Upload' : multiple ? 'Add Another File to' : 'Replace'} ${type.label}`}
          className={`mt-auto flex min-h-8 w-full items-center justify-center gap-2 rounded-md border border-dashed px-3 text-xs font-bold transition ${dragActive ? 'border-brand-500 bg-[#e8f1fc] text-brand-700' : 'border-[#c5d5e5] bg-[#fafcfe] text-brand-600 hover:border-[#b7d4f5] hover:bg-[#e8f1fc]/40'}`}
        >
          <UploadCloud size={16} aria-hidden="true" />
          {files.length === 0 && existing.length === 0 ? 'Click or Drag a File' : multiple ? 'Add Another File' : 'Replace File'}
        </button>
      )}

      {!headless && problem && (
        <p role="alert" className="mt-1.5 flex items-start gap-1.5 text-[11px] font-medium leading-4 text-red-600">
          <AlertCircle size={13} className="mt-px shrink-0" aria-hidden="true" /> {problem}
        </p>
      )}
      {!headless && missing && !problem && (
        <p role="alert" className="mt-1.5 flex items-start gap-1.5 text-[11px] font-medium leading-4 text-red-600">
          <AlertCircle size={13} className="mt-px shrink-0" aria-hidden="true" /> The {type.label} is mandatory. Attach it to continue.
        </p>
      )}
      {!headless && <FlagNote flag={flag} onConfirm={onConfirm} onUnconfirm={onUnconfirm} />}
    </div>
  )
}

// Supporting documents for the onboarding request: PAN, Aadhaar, GST certificate, bank proof, CIN, and others, laid out as a
// list of the document types with the upload panel under it and the chosen document's preview beside it. `required` are the
// mandatory types' keys (an Individual's Aadhaar card, an Organization's PAN card: mandatoryDocumentKeys), the rest optional;
// `missing` those still without an uploaded file once the customer tried to go on.
// `documents` is { [typeKey]: File[] } and lives in the page, so it survives moving between steps. `existing` is what is
// already uploaded ({ [typeKey]: [{ original_name, blob_name }] }); a new file replaces it, and `onDeleteExisting(type, file)` removes one. `flags` are the documents a returned
// application was flagged for, each with its status.
// Buttons take the page's inherited font size (a global rule beats the Tailwind size class), so the file name's size is set here.
const FILE_NAME_STYLE = { fontSize: '0.75rem', lineHeight: '1rem' }

function typeStatus({ picked, uploaded, uploadState, key, required, missing }) {
  const failed = picked.some((file) => uploadState[fileKey(key, file)]?.status === 'failed')
  if (failed) return { label: 'Failed', tone: 'failed' }
  if (picked.length > 0) return { label: 'Uploading', tone: 'progress' }
  if (uploaded.length > 0) return { label: 'Uploaded', tone: 'success' }
  if (missing) return { label: 'Needed', tone: 'failed' }
  return required ? { label: 'Needed', tone: 'pending' } : { label: 'Optional', tone: 'neutral' }
}

function InlinePreview({ item }) {
  const [attempt, setAttempt] = useState(0)
  const { url, error, loading } = usePreviewFile(item, attempt)
  if (!item) {
    return (
      <div className="grid min-h-72 flex-1 place-items-center rounded-lg border border-dashed border-[#c5d5e5] bg-[#fafcfe] p-6 text-center">
        <div>
          <FileText size={28} className="mx-auto text-slate-400" aria-hidden="true" />
          <p className="mt-2 text-[13px] font-semibold text-navy-900">No Document to Preview</p>
          <p className="text-[12px] text-slate-500">Pick a Document Type and Upload a File to See It Here.</p>
        </div>
      </div>
    )
  }
  return (
    <div className="relative min-h-72 flex-1 overflow-hidden rounded-lg border border-slate-200 bg-slate-50">
      {loading && <div className="absolute inset-0 grid place-items-center"><Loader /></div>}
      {error && (
        <div className="absolute inset-0 grid place-items-center p-6 text-center">
          <div>
            <AlertCircle size={22} className="mx-auto text-red-600" aria-hidden="true" />
            <p role="alert" className="mt-2 text-[13px] font-semibold text-red-700">{error}</p>
            <button type="button" onClick={() => setAttempt((count) => count + 1)} className="mt-2 rounded-md border border-slate-300 bg-white px-3 py-1 text-[12px] font-semibold text-slate-700">Try Again</button>
          </div>
        </div>
      )}
      {url && (isImageName(item.name)
        ? <img src={url} alt={item.name} className="absolute inset-0 size-full object-contain" />
        : <iframe src={url} title={item.name} className="absolute inset-0 size-full border-0" />)}
    </div>
  )
}

// The sections the list is laid out in. Without a checklist (an Individual, or no legal entity type chosen yet) it is the one flat list of
// the six types. With one, a section per group (the entity's own documents, the authorised signatory's KYC, banking and tax, ...), each
// row a slot: the document type for that group's holder. `required` marks what the group needs; the bank's own field investigation
// report is never the customer's to give.
// Each group is one holder: the company, each director or partner (named, with their PAN), and banking. Without a checklist the holder of
// a file is not known yet (the legal entity type decides the groups), so the types stay one flat list, with a note saying why.
function buildSections(checklist, required, people = []) {
  if (!checklist?.groups?.length) {
    return [{ id: 'all', title: 'Choose the legal entity type on the first step to see each document under its company or person', note: '', rows: documentTypes.map((type) => ({ key: type.key, type, required: required.includes(type.key) })) }]
  }
  return checklist.groups.map((group) => {
    const slot = (type, label, isRequired, hint = '') => ({ key: slotKey(type, group.holder), type: { ...typeMeta(type), key: slotKey(type, group.holder), label: label || typeMeta(type).label, hint: hint || typeMeta(type).hint }, required: isRequired })
    let rows
    // A coverage group (a key individual's KYC): the PAN card, and for each of the ID proof, address proof and signature one document
    // of those listed. The rows that could still cover one of them show as needed (any one of them will do), not as optional.
    const openAttributes = group.mode === 'coverage' ? (group.attributes || []).filter((attribute) => !attribute.satisfiedBy) : []
    if (group.mode === 'coverage') rows = group.types.map((type) => slot(type, '', type === group.mandatory || openAttributes.some((attribute) => attribute.options.includes(type))))
    else rows = (group.items || []).map((item) => slot(item.type, item.label, group.mode === 'all' && group.kind !== 'fieldInvestigation', item.hint))
    const coverageNote = 'PAN card, plus an ID proof, an address proof and a signature (one document can cover more than one)'
    const note = group.mode === 'anyOf' ? group.note || `Any ${group.need} of these`
      : group.mode === 'coverage' ? (openAttributes.length ? `${coverageNote}. Still needed: ${openAttributes.map((attribute) => attribute.label).join(', ')}: upload any one of the documents marked Needed.` : coverageNote)
        : group.note || ''
    // A key individual's group names the person and their PAN, so two PAN cards never look alike.
    const pan = group.holder?.startsWith('ki:') ? group.holder.slice(3) : ''
    const person = pan ? people.find((item) => String(item.pan || '').trim().toUpperCase() === pan) : null
    const title = person ? `${group.title}: ${person.name || 'name not entered yet'} · PAN ${pan}` : group.title
    return { id: group.id, title, note, satisfied: group.satisfied, rows }
  })
}

// The table's shape while the document list is being read: a heading row, a group row and a few document rows.
function DocumentTableSkeleton() {
  return (
    <SkeletonRegion label="Loading the documents to collect…" className="vr-doctable">
      <div className="vr-doctable-head" aria-hidden="true">
        <Bone className="h-3 w-10" /><Bone className="h-3 w-8" /><Bone className="h-3 w-12" />
      </div>
      {[0, 1, 2, 3, 4, 5].map((row) => (
        <div key={row} className={row === 0 || row === 4 ? 'vr-docgroup' : 'vr-docrow'} aria-hidden="true">
          {row === 0 || row === 4
            ? <Bone className="h-3 w-40" />
            : (
              <>
                <Bone className={`h-3 ${['w-4/5', 'w-3/5', 'w-2/3', 'w-3/4'][row % 4]}`} />
                <Bone className="h-3 w-1/2" />
                <Bone className="h-5 w-16 rounded-full" />
              </>
            )}
        </div>
      ))}
    </SkeletonRegion>
  )
}

export default function SupportingDocuments({ documents, onPick, onRemovePicked, onRetry, uploadState = {}, uploading = false, existing = {}, onDeleteExisting, flags = {}, onConfirm, onUnconfirm, required = [], missing = [], checklist = null, people = [], loading = false }) {
  const sections = useMemo(() => buildSections(checklist, required, people), [checklist, required, people])
  const allRows = sections.flatMap((section) => section.rows)
  const [activeKey, setActiveKey] = useState(documentTypes[0].key)
  const [previewId, setPreviewId] = useState(null)
  const items = useMemo(() => documentPreviewItems(documents, existing), [documents, existing])
  const active = (allRows.find((row) => row.key === activeKey) || allRows[0]).type
  const activeItems = items.filter((item) => item.type === active.key)
  const shown = activeItems.find((item) => item.id === previewId) || activeItems[0] || null
  // The upload lives in the preview panel: a click or a drop there adds the file, and Change (or Add Another File) sits on top of it.
  const slotRef = useRef(null)
  const { restrict, allDocuments } = useFlags()
  const activeFull = active.max > 1 && (existing[active.key] || []).length + (documents[active.key] || []).length >= active.max
  const canAdd = !(restrict && !flags[active.key] && !allDocuments) && !activeFull
  const rowOf = ({ type, required: isRequired }) => {
    const picked = documents[type.key] || []
    const uploaded = existing[type.key] || []
    const first = items.find((item) => item.type === type.key)
    return { type, first, required: isRequired, status: typeStatus({ picked, uploaded, uploadState, key: type.key, required: isRequired, missing: missing.includes(type.key) }) }
  }
  const choose = (key) => { setActiveKey(key); setPreviewId(null) }

  return (
    <FormSection id="supporting-documents" title="Upload Supporting Documents">
      {uploading && <p className="mb-3 flex items-center gap-2 text-xs font-semibold text-slate-600" role="status"><Loader /> Uploading Documents…</p>}
      <div className="vr-docs-split">
        <div className="vr-docs-left">
          {loading ? <DocumentTableSkeleton /> : (
          <div className="vr-doctable" role="table" aria-label="Documents to Collect">
            <div className="vr-doctable-head" role="row">
              <span role="columnheader">Type</span><span role="columnheader">File</span><span role="columnheader">Status</span>
            </div>
            {sections.map((section) => (
              <Fragment key={section.id}>
                {section.title && (
                  <div className="vr-docgroup" role="row">
                    <span role="cell" className="vr-docgroup-title">{section.title}</span>
                    {section.note && <span role="cell" className="vr-docgroup-note">{section.note}</span>}
                  </div>
                )}
                {section.rows.map(rowOf).map(({ type, first, status, required: isRequired }) => (
                  <div
                    key={`${section.id}:${type.key}`}
                    role="row"
                    tabIndex={0}
                    aria-selected={type.key === active.key}
                    data-flagged={flags[type.key]?.status === 'open' || missing.includes(type.key) || undefined}
                    className={`vr-docrow ${type.key === active.key ? 'active' : ''}`}
                    onClick={() => choose(type.key)}
                    onKeyDown={(event) => { if (event.key === 'Enter' || event.key === ' ') { event.preventDefault(); choose(type.key) } }}
                  >
                    <span role="cell" className="vr-docrow-type" title={type.hint || type.label}>
                      {type.label}{isRequired && <b aria-label="Mandatory"> *</b>}
                      {type.hint && <Info size={13} className="vr-docrow-info" aria-label={type.hint} role="img"><title>{type.hint}</title></Info>}
                    </span>
                    <span role="cell" className="vr-docrow-file" title={first?.name}>{first?.name || '—'}</span>
                    <span role="cell"><StatusBadge tone={status.tone}>{status.label}</StatusBadge></span>
                  </div>
                ))}
              </Fragment>
            ))}
          </div>
          )}

          {/* The file input the preview's Change button and drop zone drive: it has nothing of its own on screen. */}
          <DocumentSlot
            key={active.key}
            headless
            dock
            controlRef={slotRef}
            type={active}
            files={documents[active.key] || []}
            onPick={onPick}
            onRemovePicked={onRemovePicked}
            onRetry={onRetry}
            uploadState={uploadState}
            existing={existing[active.key] || []}
            onDeleteExisting={onDeleteExisting}
            onPreview={setPreviewId}
            flag={flags[active.key]}
            required={Boolean(allRows.find((row) => row.key === active.key)?.required)}
            missing={missing.includes(active.key)}
          />
        </div>

        <div className="vr-docs-right">
          <div className="vr-docview-head">
            <span className="vr-section-icon" aria-hidden="true"><FileText size={18} /></span>
            <div className="min-w-0">
              <p className="truncate text-[14px] font-bold text-navy-900">{active.label}</p>
              <p className="truncate text-[12px] text-slate-500" title={shown?.name}>{shown?.name || 'No File Yet'}</p>
            </div>
          </div>
          {/* A returned application's flag on this document, with its confirm / undo (it used to sit in the slot beside the list). */}
          <FlagNote flag={flags[active.key]} onConfirm={() => onConfirm?.(active.key)} onUnconfirm={() => onUnconfirm?.(active.key)} />
          {activeItems.length > 1 && (
            <div className="flex flex-wrap gap-1.5" role="tablist" aria-label="Files of This Type">
              {activeItems.map((item) => (
                <button key={item.id} type="button" role="tab" aria-selected={item.id === shown?.id} onClick={() => setPreviewId(item.id)} className={`max-w-48 truncate rounded-full border px-3 py-1 text-[12px] font-semibold ${item.id === shown?.id ? 'border-brand-600 bg-brand-50 text-brand-700' : 'border-slate-200 bg-white text-slate-600'}`}>{item.name}</button>
              ))}
            </div>
          )}
          <div
            className="relative flex min-h-72 flex-1 flex-col"
            onDragOver={(event) => { if (canAdd) event.preventDefault() }}
            onDrop={(event) => { if (canAdd) { event.preventDefault(); slotRef.current?.addFiles(event.dataTransfer.files) } }}
          >
            {shown ? <InlinePreview item={shown} /> : (
              <button
                type="button"
                disabled={!canAdd}
                onClick={() => slotRef.current?.pick()}
                className="grid min-h-72 flex-1 place-items-center rounded-lg border border-dashed border-[#c5d5e5] bg-[#fafcfe] p-6 text-center transition hover:border-[#b7d4f5] hover:bg-[#e8f1fc]/40 disabled:cursor-not-allowed"
              >
                <span>
                  <UploadCloud size={28} className="mx-auto text-brand-600" aria-hidden="true" />
                  <span className="mt-2 block text-[13px] font-bold text-brand-700">Click or Drag a File</span>
                  <span className="block text-[12px] text-slate-500">PDF, JPG or PNG, up to 5 MB</span>
                </span>
              </button>
            )}
            {shown && canAdd && (
              <button
                type="button"
                onClick={() => slotRef.current?.pick()}
                className="absolute right-3 top-3 z-10 inline-flex items-center gap-1.5 rounded-md border border-brand-600 bg-white px-3 py-1.5 text-[12px] font-bold text-brand-700 shadow-sm transition hover:bg-brand-50"
              >
                <UploadCloud size={14} aria-hidden="true" /> {active.max > 1 ? 'Add Another File' : 'Change'}
              </button>
            )}
          </div>
        </div>
      </div>
    </FormSection>
  )
}
