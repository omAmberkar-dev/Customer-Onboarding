// My loans: how the journey LAS sends (GET /vendors/me/loans) reads on the page.

export const formatMoney = (value, currency = 'INR') => {
  const amount = Number(value)
  if (value === null || value === undefined || value === '' || Number.isNaN(amount)) return '—'
  if (amount === 0) return '' // a zero amount is left blank, never "0" (human, 2026-12-10)
  // No rupee sign (human, 2026-12-10): a rupee amount is the plain figure, Indian grouping, paise only when present. Another currency keeps its code.
  const figure = amount.toLocaleString('en-IN', { maximumFractionDigits: 2 })
  return !currency || currency === 'INR' ? figure : `${currency} ${figure}`
}

export const formatLoanDate = (value) => {
  const date = /^\d{4}-\d{2}-\d{2}/.test(value || '') ? new Date(`${value.slice(0, 10)}T00:00:00`) : null
  return date && !Number.isNaN(date.getTime()) ? date.toLocaleDateString('en-IN', { day: 'numeric', month: 'short', year: 'numeric' }) : '—'
}

export const formatRate = (value) => (value === null || value === undefined || value === '' ? '—' : `${Number(value)}% p.a.`)

// The status badge's tone (components/common/StatusBadge.jsx) for a sanction / drawdown / invoice status.
const TONES = { approved: 'success', disbursed: 'success', settled: 'expired', under_review: 'review', requested: 'submitted', not_approved: 'failed' }
export const statusTone = (status) => TONES[status] || TONES.under_review

// The PDF behind a card: what the viewer and the download need.
const safe = (text) => String(text || '').replace(/[^\w.-]+/g, '_')
export const DOCUMENTS = {
  sanction: (s) => ({ kind: 'sanction', id: s.id, title: 'Sanction Memo', subtitle: s.sanctionNo ? `Sanction No. ${s.sanctionNo}` : '', fileName: `Sanction_Memo_${safe(s.sanctionNo || s.requestNo)}.pdf` }),
  drawdown: (d) => ({ kind: 'drawdown', id: d.id, title: 'Drawdown Memo', subtitle: d.drawdownNo ? `Drawdown No. ${d.drawdownNo}` : '', fileName: `Drawdown_Memo_${safe(d.drawdownNo || d.requestNo)}.pdf` }),
  invoice: (i) => ({ kind: 'invoice', id: i.id, title: 'Invoice', subtitle: i.title, fileName: i.invoiceNo ? `Invoice_${safe(i.invoiceNo)}.pdf` : `Invoice_${safe(i.month)}_${safe(i.kind)}_${safe(i.drawdownNo)}.pdf` }),
}
