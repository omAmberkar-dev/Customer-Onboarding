import { PUSHBACK_RETURNED, pushbackOf } from './loanApplications'

// Pushback to Customer, Stage 1, for loan applications, drawdowns, loan closure and refund requests. Each list row carries `pushback`
// (null or absent when no round is open): { status, round, entityRound, remarks, returnedAt, returnedBy: 'maker' | 'checker' | null,
// whole, etag, items: [{ item_no, field_key, label, remark, fixed }] }. `whole` (no items) means the whole record may be corrected.
// Branch on the pushback, never on a status text. (Onboarding has its own shape, `rejection`, handled in utils/rejectionFields.js.)

export const isReturnedRow = (row) => pushbackOf(row)?.status === PUSHBACK_RETURNED

// Whole record returned: the server says so (`whole`), or the round has no items.
export const isWholePushback = (pushback) => Boolean(pushback) && (pushback.whole ?? !(pushback.items || []).length)

// Who sent it back, as the customer reads it.
export const returnedByText = (pushback) => (pushback?.returnedBy === 'checker' ? 'LAS Checker' : pushback?.returnedBy === 'maker' ? 'LAS Maker' : 'LAS')
