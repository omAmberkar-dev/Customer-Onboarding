// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { act, cleanup, fireEvent, render, screen, within } from '@testing-library/react'
import { MemoryRouter, useLocation } from 'react-router-dom'
import * as api from '../../api/vendorApi'
import { NOTIFICATION_CENTER_CHANGED_EVENT } from '../../api/notifications'
import NotificationBell, { LATEST, REFRESH_MS } from './NotificationBell'
import AppShell from './AppShell'
import { NOTIFICATION_CENTER_ARRIVED_EVENT, NOTIFICATION_UNREAD_EVENT } from '../../utils/liveEvents'

/*
 * The header's ONE notifications icon and its sliding panel (NotificationBell.jsx) with the backend stubbed at the API module, every call of it (isolated test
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
const titles = (panel) => within(within(panel).getByRole('list', { name: 'Latest notifications' })).getAllByRole('listitem').map((li) => li.querySelector('b').textContent.replace(' (unread)', ''))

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
  it('asks for the latest ten and lists them in the server’s order, what needs the customer first, with one plain link to the Notification Center', async () => {
    const panel = await openBell()
    expect(api.getNotificationCenter).toHaveBeenCalledWith({ limit: LATEST })
    const shown = titles(panel)
    expect(shown).toHaveLength(LATEST)
    // Nothing is sorted here: what needs the customer (the due-soon action) first, then the pushed messages in the order the server gave them (newest first).
    expect(shown.slice(0, 4)).toEqual(['₹500.00 due on 2026-11-20', 'Receipt 3012 approved', 'Receipt 3011 approved', 'Receipt 3010 approved'])
    const link = within(panel).getByRole('link', { name: /Open Notification Center/ })
    expect(link.getAttribute('href')).toBe('/notifications')
    // No second "show all" mechanism: the history is the page's.
    expect(within(panel).queryByRole('button', { name: /Show All/ })).toBeNull()
  })

  it('is a Windows-style panel from the right edge, the full height, with its own scroll; the page behind is untouched', async () => {
    const panel = await openBell()
    expect(panel.className).toMatch(/\bnc-panel\b/)
    expect(panel.className).toMatch(/\bright-0\b/)
    expect(panel.className).toMatch(/\binset-y-0\b/)
    expect(panel.className).toMatch(/w-\[24rem\]/)
    expect(panel.className).toMatch(/max-w-full/)
    expect(screen.getByTestId('notification-panel-list').className).toMatch(/overflow-y-auto/)
    expect(screen.getByTestId('where').textContent).toBe('/start')
  })

  it('leaves out what LAS pushes from the bell’s own items, and never repeats one', async () => {
    const panel = await openBell()
    const all = within(panel).getAllByRole('listitem').map((li) => li.textContent)
    expect(all.filter((t) => t.includes('₹500.00 due')).length).toBe(1)
    expect(all.some((t) => t.includes('raised by your relationship manager'))).toBe(false)
    expect(all.some((t) => t.includes('Payment of ₹12,000.00 confirmed'))).toBe(false)
    expect(within(panel).getByText('Due Soon')).toBeTruthy() // the stage chip
  })

  it('keeps the application’s own stages for a customer who has had no push yet', async () => {
    api.getNotificationCenter.mockResolvedValue({ items: [], unread: 0, readState: true, unavailable: [] })
    const panel = await openBell()
    // The bell's own items in the order the server gave them (the action first), not re-ordered by date.
    expect(titles(panel)).toEqual(['₹500.00 due on 2026-11-20', 'Your application was sent to the checker for approval', '₹10,00,000.00 disbursed to you'])
  })

  it('counts every unread one on the icon, not only the ten it lists', async () => {
    await openBell()
    // 12 unread messages in the Notification Center + the bell's own unread ones that are shown (the due-soon action).
    expect(screen.getByRole('button', { name: 'Notifications: 13 unread' })).toBeTruthy()
  })

  it('tells the phone drawer the count, whenever it changes', async () => {
    const counts = []
    const on = (e) => counts.push(e.detail.count)
    window.addEventListener(NOTIFICATION_UNREAD_EVENT, on)
    try {
      await openBell()
      expect(counts.at(-1)).toBe(13)
      api.getNotificationCenter.mockResolvedValue({ ...CENTER, unread: 5 })
      await act(async () => { window.dispatchEvent(new Event(NOTIFICATION_CENTER_ARRIVED_EVENT)) })
      expect(counts.at(-1)).toBe(6)
    } finally {
      window.removeEventListener(NOTIFICATION_UNREAD_EVENT, on)
    }
  })

  it('opens a notification at its own record, marks it read on the side that holds it, and closes the panel', async () => {
    let panel = await openBell()
    await act(async () => { fireEvent.click(within(panel).getByText('Receipt 3012 approved')) })
    expect(screen.getByTestId('where').textContent).toBe('/payments?receipt=3012')
    expect(api.markNotificationCenterRead).toHaveBeenCalledWith(['comm-12'])
    expect(api.markNotificationsRead).not.toHaveBeenCalled()
    expect(screen.queryByRole('dialog')).toBeNull()
    // The server now holds that read mark, as it would: the next answer has it read.
    api.getNotificationCenter.mockResolvedValue({ ...CENTER, items: CENTER.items.map((i) => (i.id === 'comm-12' ? { ...i, read: true } : i)), unread: 11 })
    await act(async () => { fireEvent.click(screen.getByRole('button', { name: /^Notifications/ })) })
    panel = screen.getByRole('dialog', { name: 'Notifications' })
    await act(async () => { fireEvent.click(within(panel).getByText('₹500.00 due on 2026-11-20')) })
    expect(api.markNotificationsRead).toHaveBeenCalledWith(['due-2026-11-20'])
    expect(screen.getByTestId('where').textContent).toBe('/repayments')
    // The one opened first is read now: opening it again goes there but does not mark it again.
    await act(async () => { fireEvent.click(screen.getByRole('button', { name: /^Notifications/ })) })
    await act(async () => { fireEvent.click(within(screen.getByRole('dialog', { name: 'Notifications' })).getByText('Receipt 3012 approved')) })
    expect(api.markNotificationCenterRead).toHaveBeenCalledTimes(1)
    expect(screen.getByTestId('where').textContent).toBe('/payments?receipt=3012')
  })

  it('opens a Limit Monitoring notice in the Notification Center’s Limit Monitoring section, ready to read (it has no screen of its own)', async () => {
    const alert = pushed(13, {
      type: 'email', subject: 'Limit alert: facility 9990-100442', category: 'limit', hasBody: true, summary: 'The outstanding is above the updated maximum loan amount.',
      link: '/loans?focus=collateral&sanction_no=100442', at: '2026-11-19T13:00:00',
    })
    const empty = pushed(14, { type: 'collateral', subject: 'Margin shortfall on Sanction 9', category: 'limit', link: '/loans?focus=collateral&sanction_no=9', at: '2026-11-19T14:00:00' })
    api.getNotificationCenter.mockResolvedValue({ ...CENTER, items: [empty, alert, ...CENTER.items.slice(0, LATEST - 2)], unread: 14 })
    const panel = await openBell()
    // Its chip names the section, not "Email".
    expect(within(panel).getAllByText('Limit Monitoring').length).toBe(2)
    await act(async () => { fireEvent.click(within(panel).getByText('Limit alert: facility 9990-100442')) })
    expect(screen.getByTestId('where').textContent).toBe('/notifications?tab=limit&notice=comm-13')
    expect(api.markNotificationCenterRead).toHaveBeenCalledWith(['comm-13'])
    // One with nothing to read goes to its record, as any other does.
    await act(async () => { fireEvent.click(screen.getByRole('button', { name: /^Notifications/ })) })
    await act(async () => { fireEvent.click(within(screen.getByRole('dialog', { name: 'Notifications' })).getByText('Margin shortfall on Sanction 9')) })
    expect(screen.getByTestId('where').textContent).toBe('/loans?focus=collateral&sanction_no=9')
  })

  it('goes to the Notification Center from its link and closes the panel', async () => {
    const panel = await openBell()
    await act(async () => { fireEvent.click(within(panel).getByRole('link', { name: /Open Notification Center/ })) })
    expect(screen.getByTestId('where').textContent).toBe('/notifications')
    expect(screen.queryByRole('dialog')).toBeNull()
  })

  it('shows a message LAS just pushed at the top of the messages at once, without asking for the bell’s slow items', async () => {
    const panel = await openBell()
    const before = api.getMyNotifications.mock.calls.length
    const fresh = pushed(13, { subject: 'Collateral sale initiated on Sanction 100132', type: 'collateral', link: '/loans?focus=collateral&sanction_no=100132', at: '2026-11-21T09:00:00' })
    api.getNotificationCenter.mockResolvedValue({ ...CENTER, items: [fresh, ...CENTER_ITEMS].slice(0, LATEST), unread: 13 })
    await act(async () => { window.dispatchEvent(new Event(NOTIFICATION_CENTER_ARRIVED_EVENT)) })
    // First of the messages: only what needs the customer (the due-soon action) stands above it.
    expect(titles(panel).slice(0, 2)).toEqual(['₹500.00 due on 2026-11-20', 'Collateral sale initiated on Sanction 100132'])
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

  it('closes on Escape, on its close button and on a click outside, giving the focus back to the icon', async () => {
    await openBell()
    const bell = screen.getByRole('button', { name: /^Notifications/ })
    await act(async () => { fireEvent.keyDown(document, { key: 'Escape' }) })
    expect(screen.queryByRole('dialog')).toBeNull()
    expect(document.activeElement).toBe(bell)
    await act(async () => { fireEvent.click(bell) })
    await act(async () => { fireEvent.click(within(screen.getByRole('dialog', { name: 'Notifications' })).getByRole('button', { name: 'Close' })) })
    expect(screen.queryByRole('dialog')).toBeNull()
    await act(async () => { fireEvent.click(bell) })
    await act(async () => { fireEvent.click(screen.getByRole('button', { name: 'Close notifications' })) })
    expect(screen.queryByRole('dialog')).toBeNull()
  })

  it('is desktop only: the icon and the panel are hidden below 768 px by the shell’s own styles', async () => {
    const panel = await openBell()
    expect(screen.getByRole('button', { name: /^Notifications/ }).className).toMatch(/\bshell-bell\b/)
    expect(panel.parentElement.className).toMatch(/\bnc-desktop-only\b/)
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

describe('The one icon: a new message from LAS', () => {
  const fresh = pushed(13, { subject: 'Sanction SN-78 approved - Sanction Memo attached', files: [{ index: 1, fileName: 'Sanction_Memo_SN-78.pdf', size: 2048 }], at: '2026-11-21T09:00:00' })
  const arrive = async () => {
    api.getNotificationCenter.mockResolvedValue({ ...CENTER, items: [fresh, ...CENTER_ITEMS].slice(0, LATEST), unread: 13 })
    await act(async () => { window.dispatchEvent(new Event(NOTIFICATION_CENTER_CHANGED_EVENT)) })
  }

  it('says nothing about what was already there at sign-in, and raises the arrival event and an alert for what is new', async () => {
    const arrived = vi.fn()
    window.addEventListener(NOTIFICATION_CENTER_ARRIVED_EVENT, arrived)
    try {
      await act(async () => { render(<MemoryRouter initialEntries={['/start']}><NotificationBell /><Where /></MemoryRouter>) })
      expect(screen.queryByTestId('nc-alert')).toBeNull()
      expect(arrived).not.toHaveBeenCalled()
      await arrive()
      const alert = screen.getByTestId('nc-alert')
      expect(within(alert).getByText('New notification')).toBeTruthy()
      expect(within(alert).getByText('Sanction SN-78 approved - Sanction Memo attached')).toBeTruthy()
      expect(within(alert).getByText('Sanction_Memo_SN-78.pdf')).toBeTruthy()
      expect(within(alert).getByRole('link', { name: 'Open in Notification Center' }).getAttribute('href')).toBe('/notifications')
      expect(arrived).toHaveBeenCalledTimes(1)
      // The same check again finds nothing new: no second alert event.
      await act(async () => { window.dispatchEvent(new Event(NOTIFICATION_CENTER_CHANGED_EVENT)) })
      expect(arrived).toHaveBeenCalledTimes(1)
      await act(async () => { fireEvent.click(within(alert).getByRole('button', { name: 'Dismiss' })) })
      expect(screen.queryByTestId('nc-alert')).toBeNull()
    } finally {
      window.removeEventListener(NOTIFICATION_CENTER_ARRIVED_EVENT, arrived)
    }
  })

  it('checks again every REFRESH_MS while the tab is visible', async () => {
    vi.useFakeTimers()
    try {
      await act(async () => { render(<MemoryRouter><NotificationBell /></MemoryRouter>) })
      const calls = api.getNotificationCenter.mock.calls.length
      await act(async () => { await vi.advanceTimersByTimeAsync(REFRESH_MS) })
      expect(api.getNotificationCenter.mock.calls.length).toBeGreaterThan(calls)
    } finally {
      vi.useRealTimers()
    }
  })
})

describe('The shell', () => {
  it('shows the one icon to an active customer, and not to one still in onboarding (their application page tells them)', async () => {
    await act(async () => { render(<MemoryRouter initialEntries={['/start']}><AppShell><p>Page</p></AppShell></MemoryRouter>) })
    expect(screen.queryByRole('button', { name: /^Notifications/ })).toBeNull()
    cleanup()
    auth.stage = 'active'
    const panel = await openBell(<AppShell><p>Page</p></AppShell>)
    expect(panel).toBeTruthy()
    expect(within(panel).getByText('Receipt 3012 approved')).toBeTruthy()
  })

  it('has ONE notifications icon in the header (no second Notification Center icon), and the Notification Center in the phone drawer with the count', async () => {
    auth.stage = 'active'
    await act(async () => { render(<MemoryRouter initialEntries={['/home']}><AppShell><p>Page</p></AppShell></MemoryRouter>) })
    const header = screen.getByRole('banner')
    // The icon is the only notifications control in the header, and nothing in it links to the Notification Center page.
    expect(within(header).getAllByRole('button', { name: /^Notifications/ })).toHaveLength(1)
    expect(within(header).queryByRole('link', { name: /^Notification Center/ })).toBeNull()
    // The drawer's entry (hidden on a desktop by shell.css) goes to the page and shows the same unread count.
    const entry = within(screen.getByRole('navigation', { name: 'Portal navigation' })).getByRole('link', { name: 'Notification Center: 13 unread' })
    expect(entry.getAttribute('href')).toBe('/notifications')
    expect(entry.className).toMatch(/shell-nav__mobile-only/)
    expect(within(screen.getByRole('navigation', { name: 'Portal navigation' })).getAllByRole('link')[0]).toBe(entry)
  })
})
