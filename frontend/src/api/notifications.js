// The header bell and the Notification Center.
import { agreementCall, agreementError, authFetch, jsonRequest, savePdf } from './client'

export const getMyNotifications = () => agreementCall('/vendors/me/notifications', undefined, 'Unable to load your notifications.')
// Marks bell items read: ids, or every current item when ids is 'all'.
export const markNotificationsRead = (ids) =>
  agreementCall('/vendors/me/notifications/read', jsonRequest('POST', ids === 'all' ? { all: true } : { ids }), 'Unable to update your notifications.')

// ---- Notification Center (notification_center.py) ----------------------------------------------------------------------
// Every communication sent to the customer (LAS's memos, invoices, receipts, drawdowns, collateral notices and emails, and agreement events),
// newest first: { items, unread, counts, readState, unavailable }. Options: unread, limit (the latest N); type is kept for callers but the
// screens show one list. Each item's `link` is the screen and record it is about.
// Fired after read marks change so the header icon's count follows.
export const NOTIFICATION_CENTER_CHANGED_EVENT = 'notification-center-changed'
// Fired by the header icon when a new unread message has arrived, so an open Notification Center shows it at once.
export { NOTIFICATION_CENTER_ARRIVED_EVENT } from '../utils/liveEvents'
export const getNotificationCenter = ({ type, unread, limit } = {}) => {
  const query = new URLSearchParams()
  if (type) query.set('type', type)
  if (unread) query.set('unread', '1')
  if (limit) query.set('limit', String(limit)) // the latest N, newest first (the header's Notifications panel asks for 10)
  const suffix = query.toString() ? `?${query}` : ''
  return agreementCall(`/vendors/me/notification-center${suffix}`, undefined, 'Your notifications can’t be loaded right now. Please try again.')
}
// One of the customer's own communications with its content: { ...item, body, bodyFormat: 'document' | 'html' | 'text' | null }. The
// backend has sanitised an HTML fragment (allowlist; the page still renders it through SafeHtml); a whole HTML page ('document') is
// kept as sent and shown in a sandboxed frame (components/common/EmailFrame.jsx).
export const getNotificationCenterItem = (id) =>
  agreementCall(`/vendors/me/notification-center/${encodeURIComponent(id)}`, undefined, 'This message can’t be loaded right now. Please try again.')
// One PDF LAS emailed with a communication, the very copy the customer was sent (item.files[n].index).
async function notificationFileBlob(id, index, download = false) {
  let response
  try {
    response = await authFetch(`/vendors/me/notification-center/${encodeURIComponent(id)}/files/${encodeURIComponent(index)}${download ? '?download=1' : ''}`)
  } catch {
    throw new Error('Unable to load the document. Please try again.')
  }
  if (!response.ok) throw await agreementError(response, 'Unable to load the document. Please try again.')
  return response.blob()
}
// A blob: URL for it (the caller revokes it with URL.revokeObjectURL when done).
export async function fetchNotificationFileUrl(id, index) {
  const blob = await notificationFileBlob(id, index)
  return URL.createObjectURL(new Blob([blob], { type: 'application/pdf' }))
}
export async function downloadNotificationFile(id, index, fileName) {
  savePdf(await notificationFileBlob(id, index, true), fileName)
}

// Marks Notification Center items read: ids, or every item when ids is 'all'.
export const markNotificationCenterRead = async (ids) => {
  const body = await agreementCall('/vendors/me/notification-center/read', jsonRequest('POST', ids === 'all' ? { all: true } : { ids }), 'Your notifications can’t be marked as read right now.')
  window.dispatchEvent(new Event(NOTIFICATION_CENTER_CHANGED_EVENT))
  return body
}
