import { Banknote, FileSignature, FileText, Files, LayoutDashboard, Landmark, LifeBuoy, Replace, UserRound, Wallet } from 'lucide-react'

// The support mailbox, as the backend's SUPPORT_EMAIL (app.py) and its emails name it. No phone line is configured.
export const SUPPORT_EMAIL = 'support@fourthsignal.com'

// The sidebar's sections, in order. `profile: true` opens the profile panel instead of a page; `group: 'account'` sits
// below the divider. `match` lists the other paths that keep the item active.
// Agreements (2026-11-18): the first agreement is signed at onboarding and unlocks the portal; every later one is previewed, signed and
// managed on /agreements (signing a given one is /agreements/:id/sign, which keeps this item active).
// The Dashboard is also the financial overview (one screen, not two). Collateral is shown on Loans & Sanctions, under each sanction.
// The labels name the modules; the paths stay as they were, so links in emails and the bell keep working (Receipts is
// /payments). Documents lists the KYC documents and the loan PDFs.
// Cashflows (/repayments) and Transactions (/cashflow) are hidden for now (user, 2026-11-16): out of the sidebar, search and
// the Dashboard's links; their pages and routes stay, so they come back by restoring the two items here.
export const NAV_ITEMS = [
  { to: '/home', label: 'Dashboard', icon: LayoutDashboard },
  { to: '/loans', label: 'Loans & Sanctions', icon: Landmark },
  // Loans & Drawdown (was Drawdown History, 2026-11-16): request drawdowns and follow them; the path stays /drawdowns.
  { to: '/drawdowns', label: 'Loans & Drawdown', icon: Banknote },
  { to: '/invoices', label: 'Invoice Management', icon: FileText },
  { to: '/payments', label: 'Receipts', icon: Wallet },
  { to: '/documents', label: 'Documents', icon: Files },
  { to: '/agreements', label: 'Agreements', icon: FileSignature, match: ['/agreements'] },
  { to: '/update-requests', label: 'Change Requests', icon: Replace },
  { label: 'Profile', icon: UserRound, profile: true, group: 'account' },
  { to: '/support', label: 'Help & Support', icon: LifeBuoy, group: 'account' },
]

export const isActivePath = (item, pathname) =>
  Boolean(item.to) && (pathname === item.to || (item.match || []).some((prefix) => pathname.startsWith(prefix)))
