import { Banknote, FileCheck2, Handshake, FileSignature, FileText, ListChecks, Mail, Receipt, ShieldAlert, Undo2, Wallet } from 'lucide-react'

// What each kind of Notification Center message is: its small label, icon and colour. Shared by the Notification Center page and
// the header's Notifications panel, so a message looks the same in both. These are labels on rows of one list, not categories to filter by.
export const NOTIFICATION_TYPES = {
  email: { label: 'Email', icon: Mail, tone: 'bg-slate-100 text-slate-700' },
  memo: { label: 'Memo', icon: FileText, tone: 'bg-[#e8f1fc] text-brand-700' },
  invoice: { label: 'Invoice', icon: Receipt, tone: 'bg-violet-50 text-violet-700' },
  agreement: { label: 'Agreement', icon: FileSignature, tone: 'bg-emerald-50 text-emerald-700' },
  receipt: { label: 'Receipt', icon: Wallet, tone: 'bg-amber-50 text-amber-800' },
  allocation: { label: 'Allocation', icon: ListChecks, tone: 'bg-emerald-50 text-emerald-700' },
  drawdown: { label: 'Drawdown', icon: Banknote, tone: 'bg-[#e8f1fc] text-brand-700' },
  sanction: { label: 'Sanction', icon: FileCheck2, tone: 'bg-violet-50 text-violet-700' },
  collateral: { label: 'Collateral', icon: ShieldAlert, tone: 'bg-red-50 text-red-700' },
  // Not a kind LAS sends: the Limit Monitoring subsection's own label (a shortfall notice and the limit alert email both wear it).
  limit: { label: 'Limit Monitoring', icon: ShieldAlert, tone: 'bg-red-50 text-red-700' },
  refund: { label: 'Refund', icon: Undo2, tone: 'bg-emerald-50 text-emerald-700' },
  closure: { label: 'Loan Closure', icon: Handshake, tone: 'bg-violet-50 text-violet-700' },
}
// Which chip a Notification Center message wears: its kind, except that the Limit Monitoring notices have their own, and a repayment by
// prepayment (LAS sends it as a "collateral" kind, category "prepayment") is a Drawdown notice in the customer's words and an ordinary
// transaction one, not the red Collateral alert (2026-11-25). Only what is shown changes: the notice, its kind and its trigger are as LAS sent.
export const typeKeyOf = (n) => (n.category === 'limit' ? 'limit' : n.category === 'prepayment' ? 'drawdown' : n.type)
export const typeMeta = (type) => NOTIFICATION_TYPES[type] || { label: type || 'Notice', icon: Mail, tone: 'bg-slate-100 text-slate-700' }
