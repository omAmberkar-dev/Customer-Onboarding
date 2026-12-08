// Loan Closure requests (customer_loan_closure.py). LAS is the record: it applies its own Loan Closure rules, keeps the request for its maker,
// and the status comes from SAP's closure row as the maker and checker act on it.
import { agreementCall, jsonRequest } from './client'

// { facilities: [{ facilityId, sanctionNo, companyCode, amount, currency, startDate, endDate, eligible, reason, openRequestId }], unavailable }
// The customer's active loans. `eligible` is LAS's own test (no dues, no principal owed, nothing ahead, no excess); when it is false, `reason`
// says why in plain words.
export const getClosureOptions = () => agreementCall('/vendors/me/loan-closure/options', undefined, 'Your loans can’t be loaded right now. Please try again.')

// { requests: [{ id, status, stage, source, facilityId, sanctionNo, amount, currency, requestedAt, note, remark, approvedOn, closedOn, history,
//   documents: [{ index, fileName, size, notificationId }] }], unavailable }, newest first. status is one of
//   Pending with Maker | Pending with Checker | Approved | Rejected; `remark` is the reason when Rejected; `documents` (Loan Closure Letter and
//   No Dues Certificate, as emailed) come once the closure is done.
export const getClosureRequests = () => agreementCall('/vendors/me/loan-closure/requests', undefined, 'Your loan closure requests can’t be loaded right now. Please try again.')

// resolves { request }. LAS's own refusal words (409 / 400) are the thrown error's message.
export const submitClosureRequest = ({ facilityId, note }) =>
  agreementCall('/vendors/me/loan-closure/requests', jsonRequest('POST', { facilityId, note: note || '' }), 'Your loan closure request could not be sent right now. Please try again in a little while.')

// A returned request (Pushback to Customer): the same request corrected and sent back (PUT, 200 { request }); it goes back to Requested. Only the note can change.
// 409 when the request has no open return round. LAS's own refusal words are the thrown error's message.
export const resubmitClosureRequest = (id, { note }) =>
  agreementCall(`/vendors/me/loan-closure/requests/${encodeURIComponent(id)}`, jsonRequest('PUT', { note: note || '' }), 'Your corrected loan closure request could not be sent right now. Please try again in a little while.')
