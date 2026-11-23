// The Demat and Bank details LAS must hold before a customer applies (backend customer_readiness.py): Demat before a loan application,
// Bank before a drawdown. The words of the notice, which fields the update dialog asks for, and the checks it makes (the same rules as
// the onboarding form and the backend: utils/demat.js, schemas/vendorRequestSchema.js, api/customer_readiness.py).
import { DEMAT_RULES, DEPOSITORIES, dematText } from './demat'

export const SENT_TO_LAS = 'Sent to LAS. Waiting for Your Details to Be Updated.'

export const KIND_TEXT = {
  demat: { name: 'Demat', title: 'Add Your Demat Details to Apply for a Loan', button: 'Update Your Demat Details' },
  bank: { name: 'Bank', title: 'Add Your Bank Details to Request a Drawdown', button: 'Update Your Bank Details' },
}

// The id of the notice panel, which the Apply / Request buttons point to (aria-describedby) for why they are off.
export const noticeId = (kind) => `details-notice-${kind}`

const ACCOUNT_MESSAGE = 'Enter a valid 6–17 digit account number (digits only)'
const IFSC_MESSAGE = 'Enter a valid IFSC, e.g. HDFC0001234'
const NAME_MAX = 100
const digits = (v) => String(v ?? '').replace(/\s/g, '')
const plain = (v) => String(v ?? '').replace(/\s+/g, ' ').trim()

// The fields of each kind, by LAS's keys. `clean` is the value as it is sent; `rule` is [pattern, message] on the cleaned value.
export const DETAIL_FIELDS = {
  demat: [
    { key: 'demat_id', label: 'Demat ID', clean: dematText, rule: DEMAT_RULES.dematId, maxLength: 20 },
    { key: 'dp_id', label: 'DP ID', clean: dematText, rule: DEMAT_RULES.dpId, maxLength: 10 },
    { key: 'bo_id', label: 'BO ID', clean: dematText, rule: DEMAT_RULES.boId, maxLength: 20 },
    { key: 'depository', label: 'Depository', clean: dematText, options: DEPOSITORIES },
  ],
  // The account number first: its Verify fills in the rest (the holder, bank, branch and IFSC) from the bank's record.
  bank: [
    { key: 'bank_account_no', label: 'Account No', clean: digits, rule: [/^\d{6,17}$/, ACCOUNT_MESSAGE], maxLength: 20, numeric: true },
    { key: 'account_holder_name', label: 'Account Holder', clean: plain, maxLength: NAME_MAX },
    { key: 'bank_name', label: 'Bank', clean: plain, maxLength: NAME_MAX },
    { key: 'branch_name', label: 'Branch', clean: plain, maxLength: NAME_MAX },
    { key: 'ifsc_code', label: 'IFSC', clean: (v) => digits(v).toUpperCase(), rule: [/^[A-Z]{4}0[A-Z0-9]{6}$/, IFSC_MESSAGE], maxLength: 15 },
  ],
}

// Where the customer stands for one kind: blocked while LAS says details are missing (never on a guess: unavailable or not yet answered
// means open). `request` is LAS's latest request for the kind; only Requested (waiting) and Declined (with a reason) change what is shown.
export function gateOf(readiness, kind) {
  const part = readiness && !readiness.unavailable ? readiness[kind] : null
  const missing = Array.isArray(part?.missing) ? part.missing : []
  const blocked = Boolean(part) && (part.ready === false || missing.length > 0)
  const request = blocked ? part.request || null : null
  const pending = request?.status === 'Requested'
  const declined = request?.status === 'Declined'
  return {
    blocked, missing, request, pending, declined,
    remark: declined && typeof request.remark === 'string' ? request.remark.trim() : '',
    reason: !blocked ? '' : pending ? SENT_TO_LAS : KIND_TEXT[kind].title,
    describedBy: blocked ? noticeId(kind) : undefined,
  }
}

// The fields the dialog asks for: only the ones LAS says are missing (all of the kind's, if LAS names none we know).
export function fieldsToAsk(kind, missing) {
  const keys = new Set((missing || []).map((m) => m.key))
  const asked = DETAIL_FIELDS[kind].filter((f) => keys.has(f.key))
  return asked.length ? asked : DETAIL_FIELDS[kind]
}

// { key: message } for every field of `fields` that is empty or not well formed, and the cleaned values to send.
export function checkDetails(fields, values) {
  const errors = {}
  const clean = {}
  for (const f of fields) {
    const value = f.clean(values?.[f.key])
    if (!value) { errors[f.key] = f.options ? `Select Your ${f.label}` : `Enter Your ${f.label}`; continue }
    if (f.options && !f.options.includes(value)) errors[f.key] = `${f.label} must be ${f.options.join(' or ')}`
    else if (f.rule && !f.rule[0].test(value)) errors[f.key] = f.rule[1]
    else if (f.maxLength && !f.rule && !f.options && value.length > NAME_MAX) errors[f.key] = `${f.label} is too long`
    clean[f.key] = value
  }
  return { errors, clean }
}
