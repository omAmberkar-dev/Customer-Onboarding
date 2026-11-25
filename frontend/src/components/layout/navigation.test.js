import { describe, expect, it } from 'vitest'
import { NAV_ITEMS, SUPPORT_EMAIL, isActivePath } from './navigation'
import { displayName, greetingName } from '../../utils/customer'

// Every route the sidebar can send a customer to must exist (src/routes/AppRoutes.jsx).
const ROUTES = ['/home', '/loans', '/drawdowns', '/repayments', '/cashflow', '/invoices', '/payments', '/refunds', '/loan-closure', '/documents', '/agreements', '/update-requests', '/support']

describe('navigation', () => {
  it('links only to routes that exist; Profile opens the panel', () => {
    for (const item of NAV_ITEMS) {
      if (item.profile) expect(item.to).toBeUndefined()
      else expect(ROUTES).toContain(item.to)
    }
    expect(NAV_ITEMS.map((i) => i.label)).toEqual(['Dashboard', 'Application & Sanction', 'Loans & Drawdown', 'Cashflows',
      'Invoice Management', 'Receipts', 'Refunds', 'Loan Closure', 'Documents', 'Agreements', 'Change Requests', 'Profile', 'Help & Support'])
  })

  it('keeps the module paths links already point at, and links Documents at /documents', () => {
    const path = (name) => NAV_ITEMS.find((i) => i.label === name).to
    expect([path('Receipts'), path('Application & Sanction')]).toEqual(['/payments', '/loans'])
    // Loans & Drawdown replaced Drawdown History at the same path, so links to /drawdowns keep working.
    expect(path('Loans & Drawdown')).toBe('/drawdowns')
    expect(NAV_ITEMS.some((i) => i.label === 'Drawdown History')).toBe(false)
    // Cashflows is in the sidebar again (2026-11-25); Transactions stays hidden
    expect(path('Cashflows')).toBe('/repayments')
    expect(NAV_ITEMS.some((i) => i.to === '/cashflow')).toBe(false)
    expect(path('Documents')).toBe('/documents')
  })

  it('has one sidebar entry into the Agreement section, at /agreements', () => {
    // Agreements is in the sidebar now (2026-11-18); the signing page (/agreement, /agreements/:id/sign) is reached from it.
    const entries = NAV_ITEMS.filter((item) => /agreement/i.test(`${item.to || ''} ${item.label}`))
    expect(entries.map((item) => [item.label, item.to])).toEqual([['Agreements', '/agreements']])
    expect(isActivePath(entries[0], '/agreements/42/sign')).toBe(true)
  })

  it('marks the active item', () => {
    const invoices = NAV_ITEMS.find((i) => i.label === 'Invoice Management')
    expect(isActivePath(invoices, '/invoices')).toBe(true)
    expect(isActivePath(invoices, '/home')).toBe(false)
    expect(isActivePath(NAV_ITEMS.find((i) => i.profile), '/anything')).toBe(false)
  })

  it('uses the configured support mailbox, not a placeholder', () => {
    expect(SUPPORT_EMAIL).toBe('support@fourthsignal.com')
  })
})

describe('customer name', () => {
  it('prefers the person, then the company, then the email', () => {
    expect(displayName({ name: ' Neekhat A ', vendor_legal_name: 'Acme' }, { email: 'n@x.test' })).toBe('Neekhat A')
    expect(displayName({ vendor_legal_name: 'Acme Pvt Ltd' }, { email: 'n@x.test' })).toBe('Acme Pvt Ltd')
    expect(displayName(null, { email: 'neekhat.a@x.test' })).toBe('neekhat.a@x.test')
  })

  it('greets a person by first name and a company by its whole name', () => {
    expect(greetingName({ name: 'Rahul Sharma', vendor_legal_name: 'Sharma Traders Pvt Ltd' })).toBe('Rahul')
    // Most accounts repeat the company's name in `name`: "Hello, Aditya!" would read as a person.
    expect(greetingName({ name: 'Aditya Birla Capital Limited', vendor_legal_name: 'Aditya Birla Capital Limited' })).toBe('Aditya Birla Capital Limited')
    expect(greetingName({ name: ' OSPREY SECURITY SOLUTIONS', vendor_legal_name: 'Osprey Security Solutions ' })).toBe('OSPREY SECURITY SOLUTIONS')
    expect(greetingName({ vendor_legal_name: 'Acme Pvt Ltd' })).toBe('Acme Pvt Ltd')
    expect(greetingName(null, { email: 'n@x.test' })).toBe('n@x.test')
  })
})
