import { useEffect, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import { Lock, X } from 'lucide-react'
import Button from '../common/Button'
import Loader from '../common/Loader'
import StatusBadge from '../common/StatusBadge'
import { requestClosure } from '../../api/vendorApi'
import { closureStatus } from '../../utils/closures'
import { formatServerDate } from '../../utils/serverTime'

const MAX = 200 // LAS's maker reference holds 200 characters

// What a sanction's card says about closing it: the newest request's status, or the button to ask for one. Nothing at
// all when LAS has not said the sanction can be closed (it must be active, owe nothing and have no closure open).
export function ClosureStrip({ sanction, closure, onRequest }) {
  const { request, canClose } = closure
  if (!request && !canClose) return null
  const status = request ? closureStatus(request) : null
  return (
    <div className="mt-2 flex flex-wrap items-center gap-2 border-t border-[#eef0f3] pt-2" data-testid="closure-strip">
      {status && (
        <>
          <StatusBadge tone={status.tone}>{status.text}</StatusBadge>
          {request.requestedOn && <span className="text-[11.5px] text-slate-500">Requested {formatServerDate(request.requestedOn)}</span>}
          {request.remark && <span className="min-w-0 break-words text-[11.5px] text-slate-600">{request.remark}</span>}
        </>
      )}
      {canClose && (
        <Button variant="secondary" className="min-h-8! px-3! py-1! text-[12px]! sm:ml-auto" onClick={() => onRequest(sanction)}>
          <Lock size={13} aria-hidden="true" /> {request ? 'Request closure again' : 'Close sanction'}
        </Button>
      )}
    </div>
  )
}

// Asks LAS to close a sanction. It is a request: LAS's maker and checker decide, and the sanction stays in force until
// they do. The reason is required, as LAS's own closure asks for one.
export function ClosureDialog({ sanction, onClose, onDone }) {
  const [remarks, setRemarks] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const field = useRef(null)
  const name = sanction.sanctionNo ? `Sanction ${sanction.sanctionNo}` : `Application ${sanction.requestNo || sanction.id}`

  useEffect(() => {
    field.current?.focus()
    const onKey = (event) => { if (event.key === 'Escape' && !busy) onClose() }
    document.addEventListener('keydown', onKey)
    return () => document.removeEventListener('keydown', onKey)
  }, [busy, onClose])

  const submit = async (event) => {
    event.preventDefault()
    const text = remarks.trim()
    if (text.length < 3) { setError('Tell us briefly why you want to close this sanction.'); return }
    setBusy(true)
    setError('')
    try {
      const result = await requestClosure({ sanctionId: sanction.id, ...(sanction.sanctionNo ? { sanctionNo: sanction.sanctionNo } : {}), remarks: text })
      onDone(result?.closure || null)
    } catch (err) {
      setError(err?.message || 'Your closure request could not be sent. Please try again.')
      setBusy(false)
    }
  }

  return createPortal(
    <div className="fixed inset-0 z-50 grid place-items-center bg-navy-950/55 p-4 backdrop-blur-[2px]" role="presentation" onMouseDown={(e) => e.target === e.currentTarget && !busy && onClose()}>
      <form onSubmit={submit} role="dialog" aria-modal="true" aria-labelledby="closure-title" className="w-full max-w-md rounded-xl border border-slate-200 bg-white px-5 pb-5 pt-4 shadow-2xl">
        <div className="flex items-start justify-between gap-3">
          <h2 id="closure-title" className="text-lg font-bold leading-6 text-navy-900">Close {name}</h2>
          <button type="button" onClick={onClose} disabled={busy} aria-label="Close Dialog" className="interactive-icon -mr-2 -mt-1 !min-h-9 !min-w-9"><X size={18} /></button>
        </div>
        <p className="mt-2 text-[13px] leading-5 text-slate-600">
          This sends a request to close the sanction to LAS. Your sanction stays in force until LAS’s team approves it, and LAS only closes it when nothing is owed on it.
        </p>
        <label htmlFor="closure-remarks" className="mt-3 block text-[13px] font-semibold text-navy-900">Reason for closing <span className="text-red-600" aria-hidden="true">*</span></label>
        <textarea
          id="closure-remarks"
          ref={field}
          value={remarks}
          maxLength={MAX}
          onChange={(e) => setRemarks(e.target.value)}
          aria-required="true"
          aria-invalid={error ? true : undefined}
          aria-describedby={error ? 'closure-error' : undefined}
          placeholder="For example, the loan has been repaid in full"
          className="app-field mt-1.5 min-h-24 resize-y border! border-[#c5d5e5]! bg-white!"
        />
        <p className="mt-1 text-right text-[11px] text-slate-400">{remarks.length}/{MAX}</p>
        {error && <p id="closure-error" role="alert" className="mt-1 text-xs font-semibold text-red-700">{error}</p>}
        <div className="mt-4 flex flex-col-reverse gap-2.5 sm:flex-row sm:justify-end">
          <Button type="button" variant="secondary" className="min-h-8! px-4! py-2!" onClick={onClose} disabled={busy}>Cancel</Button>
          <Button type="submit" className="min-h-8! px-4! py-2!" disabled={busy} aria-busy={busy}>
            {busy ? <><Loader /> Sending</> : 'Request closure'}
          </Button>
        </div>
      </form>
    </div>,
    document.body,
  )
}
