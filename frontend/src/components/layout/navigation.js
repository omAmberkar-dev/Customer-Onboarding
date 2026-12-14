import { ArrowLeftRight, Banknote, CalendarClock, FileSignature, FileText, Files, Inbox, LayoutDashboard, Landmark, LifeBuoy, Replace, Undo2, UserRound, Wallet, Handshake } from 'lucide-react'

// The support mailbox, as the backend's SUPPORT_EMAIL (app.py) and its emails name it. No phone line is configured.
export const SUPPORT_EMAIL = 'support@fourthsignal.com'

// The sidebar's sections, in order. `profile: true` opens the profile panel instead of a page; `group: 'account'` sits
// below the divider. `match` lists the other paths that keep the item active.
// Agreements (2026-11-18): the first agreement is signed at onboarding and unlocks the portal; every later one is previewed, signed and
// managed on /agreements (signing a given one is /agreements/:id/sign, which keeps this item active).
// The Dashboard is also the financial overview (one screen, not two). Collateral is shown on Application & Sanction, under each sanction.
// The labels name the modules; the paths stay as they were, so links in emails and the bell keep working (Receipts is
// /payments). Documents lists the KYC documents and the loan PDFs.
// Cashflows (/repayments) and Transactions (/cashflow) are hidden for now (user, 2026-11-16): out of the sidebar, search and
// the Dashboard's links; their pages and routes stay, so they come back by restoring the two items here.
// Each page as its header shows it, in DSA Central's page header (human, 2026-11-19: the portal follows DSA Central):
// `eyebrow` the small blue line over the title, `description` the line under it. `art` is no longer drawn (it was the
// LAS heading's picture) but kept for the empty states that may use it.
export const NAV_ITEMS = [
  { to: '/home', label: 'Dashboard', art: 'analytics', icon: LayoutDashboard, eyebrow: 'Customer Overview', description: 'Your loans, invoices and requests at a glance.' },
  { to: '/loans', label: 'Application & Sanction', art: 'approval', icon: Landmark, eyebrow: 'Lending', description: 'Your applications and sanctions, their collateral, and where each one stands.' },
  // Loans & Drawdown (was Drawdown History, 2026-11-16): request drawdowns and follow them; the path stays /drawdowns.
  { to: '/drawdowns', label: 'Loans & Drawdown', art: 'drawdown', icon: Banknote, eyebrow: 'Lending', description: 'Request drawdowns against your approved sanctions and follow each one to disbursement.' },
  // Cashflows is back in the sidebar (human, 2026-11-25): the repayment schedule, at /repayments.
  { to: '/repayments', label: 'Cashflows', art: 'processing', icon: CalendarClock, eyebrow: 'Servicing', description: "Your repayment schedule, loan by loan, as the bank's loan servicing records hold it." },
  { to: '/invoices', label: 'Invoice Management', art: 'success', icon: FileText, eyebrow: 'Servicing', description: 'Invoices issued to you by LAS for interest, repayments and charges, each with its invoice number, due date, payment status and PDF.' },
  { to: '/payments', label: 'Receipts', art: 'bank', icon: Wallet, eyebrow: 'Servicing', description: 'Payments the bank has received from you, and how each was allocated to your dues.' },
  { to: '/refunds', label: 'Refunds', art: 'wallet', icon: Undo2, eyebrow: 'Servicing', description: 'Refunds the bank has approved from your excess payments, each with its Refund Details PDF.' },
  { to: '/loan-closure', label: 'Loan Closure', art: 'approval', icon: Handshake, eyebrow: 'Servicing', description: 'Ask for a loan to be closed once it is fully repaid, and follow your request through approval to your closure documents.' },
  { to: '/documents', label: 'Documents', art: 'collateral', icon: Files, eyebrow: 'Records', description: 'Your KYC documents and the PDFs sent with your approval emails, all in one place.' },
  { to: '/agreements', label: 'Agreements', art: 'onboarding', icon: FileSignature, match: ['/agreements'], eyebrow: 'Records', description: 'Sign the agreements waiting for you and see the ones in force.' },
  { to: '/update-requests', label: 'Change Requests', art: 'customers', icon: Replace, eyebrow: 'Records', description: 'Track the changes you asked for. Your current details stay active until a request is approved.' },
  { label: 'Profile', icon: UserRound, profile: true, group: 'account' },
  { to: '/support', label: 'Help & Support', art: 'search', icon: LifeBuoy, group: 'account', eyebrow: 'Account', description: 'Send our team a message, or find where your question is answered.' },
]

// Pages reached from the header rather than the sidebar.
export const OTHER_PAGES = [
  { to: '/notifications', label: 'Notification Center', art: 'processing', icon: Inbox, eyebrow: 'Updates', description: 'Your memos, invoices and receipts, newest first. Open one to go to its record; other updates are in the bell.' },
  { to: '/cashflow', label: 'Transactions', art: 'wallet', icon: ArrowLeftRight, eyebrow: 'Servicing', description: 'Disbursements, your payments and the charges billed under your facilities, as the bank records them.' },
]

// The page a path belongs to, for its heading's icon and picture.
export const pageFor = (pathname) =>
  [...NAV_ITEMS, ...OTHER_PAGES].find((item) => item.to && (pathname === item.to || pathname.startsWith(`${item.to}/`) || (item.match || []).some((prefix) => pathname.startsWith(prefix))))

export const isActivePath = (item, pathname) =>
  Boolean(item.to) && (pathname === item.to || (item.match || []).some((prefix) => pathname.startsWith(prefix)))
