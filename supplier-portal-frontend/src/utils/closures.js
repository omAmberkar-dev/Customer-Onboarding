import { sameSanction } from './loanTracker'

// Sanction closure: LAS's statuses for a closure request, and the status badge tone of each
// (components/common/StatusBadge.jsx). A request is only a request: LAS's maker and checker close the sanction.
export const CLOSURE_STATUS = {
  '01': { text: 'Closure Pending Approval', tone: 'pending' },
  '02': { text: 'Closure In Progress', tone: 'progress' },
  '03': { text: 'Closure Not Approved', tone: 'failed' },
  // LAS's checker pushed it back to LAS's own maker, who corrects and re-sends it: still with LAS, nothing for the customer to do.
  '04': { text: 'Closure Under Review', tone: 'review' },
  '05': { text: 'Closed', tone: 'success' },
}
// The codes are LAS's own (its closure statuses in SAP). Statuses that still await LAS: no second request until it is
// decided (a rejected one may be raised again).
const OPEN = new Set(['01', '02', '04'])
const COMPLETED = '05'

const code = (status) => {
  const s = String(status ?? '').trim()
  return /^\d+$/.test(s) ? s.padStart(2, '0') : s
}
export const closureStatus = (c) => {
  const look = CLOSURE_STATUS[code(c?.status)]
  return { code: code(c?.status), text: look?.text || c?.statusText || 'Unknown', tone: look?.tone || 'neutral' }
}
export const isOpen = (c) => OPEN.has(code(c?.status))

// An option names its sanction by `id`, a closure request by `sanctionId`; either also by Sanction No.
const forSanction = (sanction) => (item) => {
  const id = item?.sanctionId ?? item?.id
  return (id && id === sanction.id) || sameSanction(sanction.sanctionNo, item?.sanctionNo)
}

// What a sanction's card shows about closing it: { canClose, reason, request } where `request` is the newest closure the
// customer has for it (open or decided). Without LAS's answer (`options` null) nothing is offered.
export function closureOf(sanction, { options = null, closures = [] } = {}) {
  const mine = forSanction(sanction)
  const request = [...closures].filter(mine).sort((a, b) => String(b.requestedOn || '').localeCompare(String(a.requestedOn || '')))[0] || null
  const option = options?.find(mine)
  const open = request && isOpen(request)
  const closed = request && code(request.status) === COMPLETED
  return {
    request,
    canClose: Boolean(option?.canClose) && !open && !closed,
    reason: option && !option.canClose ? String(option.reason || '') : '',
  }
}
