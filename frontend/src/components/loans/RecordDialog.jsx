import { useState } from 'react'
import { Modal } from '../../las/src/components/Modal.jsx'
import { formatLoanDate } from '../../utils/loans'

// A record's pop-up in the customer record's layout: a Details tab (what was passed, in aligned sections) and a History tab (what has
// happened since, dated, from LAS's journey). Without `history` it is a plain pop-up with no tabs (a sanction still loading, say).
const TABS = [['details', 'Details'], ['history', 'History']]

// The steps as a track: a line through a dot per step, the latest in green, so the customer sees how far the record has come.
export function HistoryList({ steps }) {
  if (!steps?.length) return <p role="status" className="text-sm text-slate-600">No changes recorded yet.</p>
  return (
    <ol aria-label="History" className="relative grid">
      <span aria-hidden="true" className="absolute bottom-4 left-[5px] top-4 w-px bg-[#c5d5e5]" />
      {steps.map((step, i) => {
        const latest = i === steps.length - 1
        return (
          <li key={`${step.key || 'step'}-${i}`} className="relative grid grid-cols-1 gap-0.5 py-2.5 pl-6 text-sm sm:grid-cols-[7.5rem_minmax(0,1fr)] sm:gap-3">
            <span aria-hidden="true" className={`absolute left-0 top-[1.05rem] size-[11px] rounded-full border-2 border-white ${latest ? 'bg-emerald-500' : 'bg-[#9fb6d2]'}`} />
            <span className="font-semibold tabular-nums text-slate-600">{step.on ? formatLoanDate(step.on) : '—'}</span>
            <span className="font-semibold text-navy-950">{step.label}</span>
          </li>
        )
      })}
    </ol>
  )
}

export default function RecordDialog({ title, subtitle, initialTab = 'details', history, footer, onClose, children }) {
  const [tab, setTab] = useState(initialTab === 'history' && history !== undefined ? 'history' : 'details')
  const tabbed = history !== undefined
  return (
    <Modal title={title} subtitle={subtitle} wide="preview" onClose={onClose}>
      {tabbed && (
        <nav role="tablist" aria-label="Record sections" className="flex shrink-0 gap-5 border-b border-[#dce5ef] px-5">
          {TABS.map(([key, label]) => (
            <button key={key} type="button" role="tab" aria-selected={tab === key} onClick={() => setTab(key)}
              className={`border-b-2 py-2.5 text-[13px] font-semibold transition ${tab === key ? 'border-[#0f56c7] text-[#0f56c7]' : 'border-transparent text-slate-600 hover:text-navy-950'}`}>
              {label}
            </button>
          ))}
        </nav>
      )}
      <div className="modal-body">
        {tabbed && tab === 'history' ? <HistoryList steps={history} /> : children}
      </div>
      {footer && <footer className="modal-foot">{footer}</footer>}
    </Modal>
  )
}
