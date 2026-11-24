// One list of notifications (2026-11-19). The portal has two sources, both kept as they were:
//   * the Notification Center's messages (notification_center.py): what LAS pushes the moment something happens (memos, invoices,
//     receipts, allocations, drawdowns, sanctions, collateral shortfalls and the actions taken on them, emails) and agreement events;
//   * the bell's items (notifications_feed.py), worked out from the records each time: the application's own stages, change
//     requests, agreements, and what needs the customer (a payment due or overdue, corrections asked for).
// The screens show them as ONE list, newest first. Where LAS now pushes a notification for something, the bell's own item for the same
// event is left out so it is not told twice; what LAS does not push (the application, change requests, a drawdown disbursed or settled,
// repayments due) stays. Nothing is copied or stored: this only merges what the two endpoints answer.

import { parseServerTime } from './serverTime'

// A bell item's workflow, from the page it opens when the backend did not say (an item from before workflows were sent).
export const WORKFLOWS = [
  ['onboarding', 'Application'], ['agreement', 'Agreement'], ['loans', 'Loans'], ['drawdowns', 'Drawdowns'], ['invoices', 'Invoices'],
  ['payments', 'Payments'], ['repayments', 'Repayments'], ['change_requests', 'Change Requests'], ['other', 'Other'],
]
const WORKFLOW_BY_PAGE = {
  '/application-status': 'onboarding', '/request-vendor': 'onboarding', '/agreement': 'agreement', '/agreements': 'agreement', '/loans': 'loans',
  '/drawdowns': 'drawdowns', '/cashflow': 'drawdowns', '/invoices': 'invoices', '/payments': 'payments', '/repayments': 'repayments',
  '/update-requests': 'change_requests',
}
export const workflowOf = (item) => (WORKFLOWS.some(([key]) => key === item.workflow) ? item.workflow : WORKFLOW_BY_PAGE[String(item.to || '').split('?')[0]] || 'other')
export const workflowLabel = (key) => WORKFLOWS.find(([k]) => k === key)?.[1] || 'Other'

// The bell's (workflow, stage) pairs LAS now pushes a notification for, so the bell's own item for them is left out:
//   loans / drawdowns   raised, with the checker, approved (the memo), not approved, returned: all pushed
//   payments            recorded (verifying), confirmed, not accepted, and each allocation: pushed
//   invoices            issued by LAS (pushed with the invoice); the customer's own uploaded invoices are no longer shown
const COVERED = {
  loans: ['maker', 'checker', 'approved', 'rejected'],
  drawdowns: ['maker', 'checker', 'approved', 'rejected'],
  payments: ['verifying', 'confirmed', 'rejected', 'allocated'],
}
export function keepDerived(item) {
  if (item.kind === 'action') return true
  const workflow = workflowOf(item)
  if (workflow === 'invoices') return false
  return !(COVERED[workflow] || []).includes(item.stage)
}

// Both sources in one shape: { id, source, title, text, when, read, link, type, tone, kind, workflow, stage, raw }.
export const fromCenter = (item) => ({
  id: item.id, source: 'center', kind: 'update', type: item.type, category: item.category || '', title: item.subject, text: item.summary || '', when: item.at || '', read: Boolean(item.read),
  link: item.link || '', tone: '', workflow: '', stage: '', raw: item,
})
// A bell item knows only the DAY it is about (its stage's date, a payment's value date, a due date), never the time. So that the one list
// stays strictly newest first (2026-11-23): it counts from the START of that day, below anything that day with a real time (a message LAS
// pushed at 13:03 is newer than a stage dated that day), and a day still to come (a due date, a value date) counts as today, since a
// notification cannot be from the future. The date shown for it is that day.
const localDay = (now = new Date()) => `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, '0')}-${String(now.getDate()).padStart(2, '0')}`
export const bellWhen = (on, today = localDay()) => (on ? `${on > today ? today : on}T00:00:00` : '')
export const fromBell = (item) => ({
  id: item.id, source: 'bell', kind: item.kind === 'action' ? 'action' : 'update', type: '', title: item.title, text: (item.detail || []).filter(Boolean).join(' · '),
  when: bellWhen(item.on), read: Boolean(item.read), link: item.to || '', tone: item.tone || 'pending', workflow: workflowOf(item), stage: item.stage || '', raw: item,
})

// The one list: the Notification Center's messages and the bell's items that LAS does not push, newest first (the same id once;
// agreement events are in both). `needsYou` are the bell's actions, which also stay pinned at the top of the bell.
export function mergeNotifications(center, bell) {
  const seen = new Set()
  const merged = [...(center || []).map(fromCenter), ...(bell || []).filter(keepDerived).map(fromBell)].filter((n) => (seen.has(n.id) ? false : (seen.add(n.id), true)))
  // Newest first by the real moment, never by the text of the timestamp: the two sources write times differently (a space or
  // a T, with or without a zone), which text order would get wrong. An item with no readable time goes last.
  const moment = (n) => parseServerTime(n.when)?.getTime() ?? -Infinity
  const key = new Map(merged.map((n) => [n.id, moment(n)]))
  merged.sort((a, b) => (key.get(b.id) === key.get(a.id) ? a.id.localeCompare(b.id) : key.get(b.id) > key.get(a.id) ? 1 : -1))
  return merged
}
export const unreadOf = (list) => list.filter((n) => !n.read).length

// Marks items read on whichever side holds them: the Notification Center's messages and the bell's items keep their read marks
// separately (customer_notification_read holds both, under different ids). Resolves when both saved.
export function markUnifiedRead(list, ids, api) {
  const wanted = ids === 'all' ? list : list.filter((n) => ids.includes(n.id))
  const center = wanted.filter((n) => n.source === 'center').map((n) => n.id)
  const bell = wanted.filter((n) => n.source === 'bell').map((n) => n.id)
  const calls = []
  if (ids === 'all') calls.push(api.markNotificationCenterRead('all'), api.markNotificationsRead('all'))
  else {
    if (center.length) calls.push(api.markNotificationCenterRead(center))
    if (bell.length) calls.push(api.markNotificationsRead(bell))
  }
  return Promise.all(calls)
}

// The Notification Center's nine subsections (2026-11-23), in order, after "All". The backend works out each message's `category` from what LAS
// sent (notification_center.py _category); a message of another kind (a plain email) has none and shows only under All.
export const SUBSECTIONS = [
  ['sanction', 'Sanction Memo'], ['disbursement', 'Disbursement Memo'], ['agreement', 'Agreement'], ['invoice', 'Invoice'], ['receipt', 'Receipt'],
  ['refund', 'Refund'], ['limit', 'Limit Monitoring'], ['prepayment', 'Prepayment'], ['closure', 'Loan Closure'],
]
export const subsectionLabel = (key) => SUBSECTIONS.find(([k]) => k === key)?.[1] || ''

// What belongs in the Notification Center page: a document. A memo, invoice or receipt, or any message that came with a PDF (kept
// files, a document LAS can rebuild, or an attachment name). Everything else is a message for the bell only.
// A message in one of the six subsections belongs too, with or without a document: every LAS event is listed (a prepayment initiated or a collateral
// shortfall has no PDF and shows without an attachment section).
export const isDocument = (item) => Boolean(item.category) || ['memo', 'invoice', 'receipt'].includes(item.type) || (item.files?.length || 0) > 0 || Boolean(item.document) || Boolean(item.attachment)
