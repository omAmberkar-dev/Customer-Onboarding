// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { act, cleanup, fireEvent, render, screen, within } from '@testing-library/react'
import { MemoryRouter, useLocation } from 'react-router-dom'
import * as api from '../../api/vendorApi'
import NotificationBell, { LATEST } from './NotificationBell'
import AppShell from './AppShell'
import { NOTIFICATION_CENTER_ARRIVED_EVENT } from '../../utils/liveEvents'

/*
 * The header's Notifications panel (NotificationBell.jsx) with the backend stubbed at the API module, every call of it (isolated test
 * data, never presented as live). It shows what needs the customer first, then the LATEST TEN notifications, newest at the top and
 * older below, from the one list the Notification Center page shows (utils/notifications.js): what LAS pushed, and the bell's own
 * items LAS does not push. Opening one marks it read and goes to its own record; the badge counts every unread one; a push appears
 * at once; one source failing never hides the other.
 */
vi.mock('../../api/vendorApi', async (importOriginal) => {
  const actual = await importOriginal()
  return Object.fromEntries(Object.entries(actual).map(([name, value]) => [name, typeof value === 'function' ? vi.fn(async () => ({})) : value]))
})
const auth = { stage: 'maker_review' }
vi.mock('../../hooks/useAuth', () => ({
  default: () => ({ logout: vi.fn(), user: { email: 'n@x.test', vendor_id: 85, token: 't' }, profile: { vendor_id: 85, name: 'Neekhat A' }, stage: auth.stage, updateProfile: vi.fn() }),
}))

// Twelve pushed messages, one an hour apart on 19 Nov, so the newest ten are known.
const pushed = (n, extra = {}) => ({
  id: `comm-${n}`, type: 'receipt', subject: `Receipt ${3000 + n} approved`, summary: '', at: `2026-11-19T${String(n).padStart(2, '0')}:00:00`,
  link: `/payments?receipt=${3000 + n}`, source: 'LAS', read: false, ...extra,
})
const CENTER_ITEMS = Array.from({ length: 12 }, (_, i) => pushed(i + 1)).reverse() // the backend answers newest first
const CENTER = { items: CENTER_ITEMS.slice(0, LATEST), unread: 12, readState: true, unavailable: [] }
const BELL = {
  items: [
    { id: 'due-2026-11-20', kind: 'action', tone: 'pending', workflow: 'repayments', stage: 'due', title: '₹500.00 due on 2026-11-20', detail: ['Principal, interest and charges as scheduled'], on: '2026-11-20', to: '/repayments', read: false },
    { id: 'onb-a7', kind: 'update', tone: 'pending', workflow: 'onboarding', stage: 'checker', title: 'Your application was sent to the checker for approval', detail: ['By the maker'], on: '2026-11-17', to: '/application-status', read: true },
    // LAS pushes these now, so the bell's own copy is left out.
    { id: 'drawdown-1000-501-raised', kind: 'update', tone: 'pending', workflow: 'drawdowns', stage: 'maker', title: 'Drawdown request 501 raised by your relationship manager', detail: [], on: '2026-11-19', to: '/drawdowns', read: false },
    { id: 'payment-7001', kind: 'update', tone: 'approved', workflow: 'payments', stage: 'confirmed', title: 'Payment of ₹12,000.00 confirmed', detail: [], on: '2026-11-19', to: '/payments', read: false },
    // Not pushed: a drawdown that was disbursed stays.
    { id: 'disbursed-23000068', kind: 'update', tone: 'approved', workflow: 'drawdowns', stage: 'disbursed', title: '₹10,00,000.00 disbursed to you', detail: ['Disbursement No. 23000068'], on: '2026-11-18', to: '/drawdowns', read: true },
  ],
  unread: 3, readState: true, unavailable: [],
}

function Where() {
  const here = useLocation()
  return <p data-testid="where">{here.pathname + here.search}</p>
}

async function openBell(ui = <NotificationBell />) {
  await act(async () => { render(<MemoryRouter initialEntries={['/start']}>{ui}<Where /></MemoryRouter>) })
  await act(async () => { fireEvent.click(screen.getByRole('button', { name: /^Notifications/ })) })
  return screen.getByRole('dialog', { name: 'Notifications' })
}
const titles = (panel) => within(within(panel).getByRole('region', { name: /^Latest/ })).getAllByRole('listitem').map((li) => li.querySelector('b').textContent.replace(' (unread)', ''))

beforeEach(() => {
  auth.stage = 'maker_review'
  api.getNotificationCenter.mockResolvedValue(CENTER)
  api.getMyNotifications.mockResolvedValue(BELL)
  api.markNotificationCenterRead.mockResolvedValue({ marked: 1 })
  api.markNotificationsRead.mockResolvedValue({ marked: 1 })
})
afterEach(() => {
  cleanup()
  vi.clearAllMocks()
})

describe('Notifications panel', () => {
  it('asks the Notification Center for the latest ten and shows them newest first, with the rest behind View All', async () => {
    const panel = await openBell()
    expect(api.getNotificationCenter).toHaveBeenCalledWith({ limit: LATEST })
    const shown = titles(panel)
    expect(shown).toHaveLength(LATEST)
    // Newest at the top (the 12th receipt, 12:00), the disbursed item (18 Nov) and the application's stage below, older than every push.
    expect(shown[0]).toBe('Receipt 3012 approved')
    expect(shown.slice(0, 3)).toEqual(['Receipt 3012 approved', 'Receipt 3011 approved', 'Receipt 3010 approved'])
    expect(within(panel).getByRole('link', { name: /View All Notifications/ }).getAttribute('href')).toBe('/notifications')
  })

  it('puts what needs the customer first, apart from the ten, and leaves out what LAS pushes', async () => {
    const panel = await openBell()
    const attention = within(panel).getByRole('region', { name: /Needs Your Attention/ })
    expect(within(attention).getByText('₹500.00 due on 2026-11-20')).toBeTruthy()
    expect(within(attention).getByText('Due Soon')).toBeTruthy() // the stage chip
    const all = within(panel).getAllByRole('listitem').map((li) => li.textContent)
    expect(all.filter((t) => t.includes('₹500.00 due')).length).toBe(1) // not repeated among the latest
    expect(all.some((t) => t.includes('raised by your relationship manager'))).toBe(false)
    expect(all.some((t) => t.includes('Payment of ₹12,000.00 confirmed'))).toBe(false)
  })

  it('keeps the application’s own stages for a customer who has had no push yet', async () => {
    api.getNotificationCenter.mockResolvedValue({ items: [], unread: 0, readState: true, unavailable: [] })
    const panel = await openBell()
    expect(titles(panel)).toEqual(['₹10,00,000.00 disbursed to you', 'Your application was sent to the checker for approval'])
  })

  it('counts every unread one on the bell, not only the ten it lists', async () => {
    await openBell()
    // 12 unread messages in the Notification Center + the bell's own unread ones that are shown (the due-soon action).
    expect(screen.getByRole('button', { name: 'Notifications: 13 unread' })).toBeTruthy()
  })

  it('opens a notification at its own record and marks it read, on the side that holds it', async () => {
    let panel = await openBell()
    await act(async () => { fireEvent.click(within(panel).getByText('Receipt 3012 approved')) })
    expect(screen.getByTestId('where').textContent).toBe('/payments?receipt=3012')
    expect(api.markNotificationCenterRead).toHaveBeenCalledWith(['comm-12'])
    // The server now holds that read mark, as it would: the next answer has it read.
    api.getNotificationCenter.mockResolvedValue({ ...CENTER, items: CENTER.items.map((i) => (i.id === 'comm-12' ? { ...i, read: true } : i)), unread: 11 })
    expect(api.markNotificationsRead).not.toHaveBeenCalled()
    expect(screen.queryByRole('dialog')).toBeNull()
    panel = await (async () => { await act(async () => { fireEvent.click(screen.getByRole('button', { name: /^Notifications/ })) }); return screen.getByRole('dialog', { name: 'Notifications' }) })()
    await act(async () => { fireEvent.click(within(panel).getByText('₹500.00 due on 2026-11-20')) })
    expect(api.markNotificationsRead).toHaveBeenCalledWith(['due-2026-11-20'])
    expect(screen.getByTestId('where').textContent).toBe('/repayments')
    // The one opened first is read now: opening it again goes there but does not mark it again.
    await act(async () => { fireEvent.click(screen.getByRole('button', { name: /^Notifications/ })) })
    await act(async () => { fireEvent.click(within(screen.getByRole('dialog', { name: 'Notifications' })).getByText('Receipt 3012 approved')) })
    expect(api.markNotificationCenterRead).toHaveBeenCalledTimes(1)
    expect(screen.getByTestId('where').textContent).toBe('/payments?receipt=3012')
  })

  it('shows a message LAS just pushed at the top at once, without opening it again or asking for the bell’s slow items', async () => {
    const panel = await openBell()
    const before = api.getMyNotifications.mock.calls.length
    const fresh = pushed(13, { subject: 'Collateral sale initiated on Sanction 100132', type: 'collateral', link: '/loans?focus=collateral&sanction_no=100132' })
    api.getNotificationCenter.mockResolvedValue({ ...CENTER, items: [fresh, ...CENTER_ITEMS].slice(0, LATEST), unread: 13 })
    await act(async () => { window.dispatchEvent(new Event(NOTIFICATION_CENTER_ARRIVED_EVENT)) })
    expect(titles(panel)[0]).toBe('Collateral sale initiated on Sanction 100132')
    expect(titles(panel)).toHaveLength(LATEST)
    expect(api.getMyNotifications.mock.calls.length).toBe(before) // the records are not re-read for every push
    expect(screen.getByRole('button', { name: 'Notifications: 14 unread' })).toBeTruthy()
  })

  it('marks everything read at once, on both sides', async () => {
    const panel = await openBell()
    await act(async () => { fireEvent.click(within(panel).getByRole('button', { name: 'Mark All Read' })) })
    expect(api.markNotificationCenterRead).toHaveBeenCalledWith('all')
    expect(api.markNotificationsRead).toHaveBeenCalledWith('all')
    expect(screen.getByRole('button', { name: 'Notifications' })).toBeTruthy()
  })

  it('closes on Escape and gives the focus back to the bell', async () => {
    await openBell()
    const bell = screen.getByRole('button', { name: /^Notifications/ })
    await act(async () => { fireEvent.keyDown(document, { key: 'Escape' }) })
    expect(screen.queryByRole('dialog')).toBeNull()
    expect(document.activeElement).toBe(bell)
  })

  it('fits a phone: across the screen under the header, hanging from the bell from sm up', async () => {
    const panel = await openBell()
    expect(panel.className).toMatch(/\bfixed\b/)
    expect(panel.className).toMatch(/\binset-x-2\b/)
    expect(panel.className).toMatch(/sm:w-\[24rem\]/)
  })

  it('says when there is nothing, and one source failing never hides the other', async () => {
    api.getNotificationCenter.mockResolvedValue({ items: [], unread: 0, readState: true, unavailable: [] })
    api.getMyNotifications.mockResolvedValue({ items: [], unread: 0, readState: true, unavailable: [] })
    let panel = await openBell()
    expect(within(panel).getByText('No Notifications Yet.')).toBeTruthy()
    cleanup()
    // The bell's own items cannot be worked out: the pushed messages still show.
    api.getNotificationCenter.mockResolvedValue(CENTER)
    api.getMyNotifications.mockRejectedValue(new Error('down'))
    panel = await openBell()
    expect(titles(panel)[0]).toBe('Receipt 3012 approved')
    expect(within(panel).queryByRole('alert')).toBeNull()
    cleanup()
    // The Notification Center cannot be read: it is said, and the bell's own items still show.
    api.getNotificationCenter.mockRejectedValue(new Error('Your notifications can’t be loaded right now.'))
    api.getMyNotifications.mockResolvedValue(BELL)
    panel = await openBell()
    expect(within(panel).getByRole('alert').textContent).toBe('Your notifications can’t be loaded right now.')
    expect(within(panel).getByText('₹500.00 due on 2026-11-20')).toBeTruthy()
  })
})

describe('The shell', () => {
  it('shows the bell to an active customer, and not to one still in onboarding (their application page tells them)', async () => {
    await act(async () => { render(<MemoryRouter initialEntries={['/start']}><AppShell><p>Page</p></AppShell></MemoryRouter>) })
    expect(screen.queryByRole('button', { name: /^Notifications/ })).toBeNull()
    cleanup()
    auth.stage = 'active'
    const panel = await openBell(<AppShell><p>Page</p></AppShell>)
    expect(panel).toBeTruthy()
    expect(within(panel).getByText('Receipt 3012 approved')).toBeTruthy()
  })
})
