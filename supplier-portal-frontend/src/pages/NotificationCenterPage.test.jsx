// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { act, cleanup, fireEvent, render, screen, within } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import AppRoutes from '../routes/AppRoutes'
import SafeHtml from '../components/common/SafeHtml'
import { safeHref } from '../utils/safeHtml'
import * as api from '../api/vendorApi'

/*
 * The Notification Center through the real routes, with the backend stubbed at the API module (isolated test data in the
 * shape notification_center.py answers, never presented as live): each type, its references, expanding an item to its
 * content (HTML rendered safely), its memo or invoice to view or download, filters, read marks, and the header icon's count.
 */
// pdf.js cannot run in jsdom: the PDF viewer's document is a stand-in.
vi.mock('../components/agreement/PdfDocument', () => ({ default: ({ title }) => <p>PDF {title}</p> }))
vi.mock('../api/vendorApi', async (importOriginal) => (await import('../test/vendorApiMock')).mockVendorApi(await importOriginal(), {
  getNotificationCenter: vi.fn(),
  getNotificationCenterItem: vi.fn(),
  markNotificationCenterRead: vi.fn(async () => ({ marked: 1 })),
  fetchLoanDocumentUrl: vi.fn(async () => 'blob:memo'),
  downloadLoanDocument: vi.fn(async () => {}),
  fetchNotificationFileUrl: vi.fn(async () => 'blob:kept'),
  downloadNotificationFile: vi.fn(async () => {}),
}))

const EMAIL = {
  id: 'comm-3', type: 'email', subject: 'Your drawdown DD-501 is approved', summary: 'Drawdown DD-501 for INR 5,00,000 is approved.',
  at: '2026-11-16T08:00:00', sentTo: 'a@x.test', applicationRef: '1000-55', sanctionNo: 'SN-77', drawdownNo: 'DD-501', attachment: null,
  document: null, hasBody: true, link: '/loans', source: 'LAS', read: false,
}
const INVOICE = {
  id: 'comm-2', type: 'invoice', subject: 'Interest invoice for October 2026', summary: 'Your interest invoice is attached.', at: '2026-11-16T07:00:00',
  sentTo: 'a@x.test', applicationRef: null, sanctionNo: 'SN-77', drawdownNo: 'DD-501', attachment: 'Invoice_Oct_2026.pdf',
  document: { kind: 'invoice', id: 'aW52LTEw' }, hasBody: false, link: '/loans', source: 'LAS', read: true,
}
const MEMO = {
  id: 'comm-1', type: 'memo', subject: 'Sanction SN-77 approved - Sanction Memo attached', summary: 'Your sanction is approved.', at: '2026-11-16T05:00:00',
  sentTo: 'a@x.test', applicationRef: '1000-55', sanctionNo: 'SN-77', drawdownNo: null, attachment: 'Sanction_Memo_SN-77.pdf',
  document: { kind: 'sanction', id: '1000-55' }, hasBody: false, link: '/loans', source: 'LAS', read: false,
}
const AGREEMENT = {
  id: 'agr-5', type: 'agreement', subject: 'Agreement AGR-1 signed', summary: 'Version 2', at: '2026-11-01T10:00:00', sentTo: null, applicationRef: null,
  sanctionNo: null, drawdownNo: null, attachment: null, document: null, hasBody: false, link: '/agreements', source: 'Portal', read: true,
}
const ALL = { items: [EMAIL, INVOICE, MEMO, AGREEMENT], unread: 2, counts: { memo: 1, invoice: 1, email: 1, agreement: 1 }, readState: true, unavailable: [] }
// What the backend's sanitiser would never let through, sent anyway to prove the page does not trust it either.
const HOSTILE_BODY = '<p>Dear Osprey Ltd,</p><p>Your drawdown <b>DD-501</b> is approved.</p><script>window.__pwned = 1</script>'
  + '<img src="x" onerror="window.__pwned = 2"><a href="javascript:window.__pwned=3">bad link</a> <a href="https://las.test/d/501" onclick="window.__pwned=4">details</a>'
  + '<iframe src="https://evil.test"></iframe><style>body{display:none}</style>'

// Answers as the backend would for the filters asked for.
function answer(overrides = {}) {
  api.getNotificationCenter.mockImplementation(async ({ type, unread } = {}) => {
    const body = { ...ALL, ...overrides }
    let items = body.items
    if (type) items = items.filter((i) => i.type === type)
    if (unread) items = items.filter((i) => !i.read)
    return { ...body, items }
  })
}

async function renderCenter() {
  // The session lives in sessionStorage (context/AuthContext.jsx, 2026-11-16).
  sessionStorage.setItem('vendor-onboarding-auth', JSON.stringify({ email: 'n@x.test', vendor_id: 84, token: 't' }))
  await act(async () => { render(<MemoryRouter initialEntries={['/notifications']}><AppRoutes /></MemoryRouter>) })
}
const list = () => screen.getByRole('region', { name: 'Notifications' })
const rows = () => within(list()).getAllByTestId('nc-item')
const row = (subject) => rows().find((r) => r.textContent.includes(subject))
const header = (subject) => within(row(subject)).getAllByRole('button')[0]
const filter = (name) => within(screen.getByRole('group', { name: 'Filter notifications' })).getByRole('button', { name: new RegExp(`^${name}`) })
const open = async (subject) => { await act(async () => { fireEvent.click(header(subject)) }) }

beforeEach(() => {
  // jsdom has no object URLs; the PDF viewer revokes the one it showed.
  URL.revokeObjectURL = vi.fn()
  delete window.__pwned
  answer()
  api.getNotificationCenterItem.mockResolvedValue({ ...EMAIL, body: HOSTILE_BODY, bodyFormat: 'html' })
  api.markNotificationCenterRead.mockResolvedValue({ marked: 1 })
})
afterEach(() => { cleanup(); localStorage.clear(); sessionStorage.clear(); vi.clearAllMocks() })

describe('Notification Center', () => {
  it('lists every type, newest first, with its pill, references, date and unread mark, and the header icon’s count', async () => {
    await renderCenter()
    expect(screen.getByRole('heading', { level: 1, name: 'Notification Center' })).toBeTruthy()
    expect(rows().map((r) => r.textContent)).toEqual([
      expect.stringContaining('Your drawdown DD-501 is approved (unread)'),
      expect.stringContaining('Interest invoice for October 2026'),
      expect.stringContaining('Sanction SN-77 approved - Sanction Memo attached (unread)'),
      expect.stringContaining('Agreement AGR-1 signed'),
    ])
    expect(['Email', 'Invoice', 'Memo', 'Agreement'].map((label, i) => within(rows()[i]).getByText(label))).toHaveLength(4)
    const email = header('Your drawdown DD-501')
    expect(email.getAttribute('aria-expanded')).toBe('false')
    expect(email.textContent).toContain('Application1000-55')
    expect(email.textContent).toContain('SanctionSN-77')
    expect(email.textContent).toContain('DrawdownDD-501')
    expect(within(email).getByText('16 Nov 2026', { exact: false })).toBeTruthy()
    expect(header('Agreement AGR-1').textContent).not.toContain('Application')
    expect(screen.getByRole('link', { name: 'Notification Center: 2 unread' }).getAttribute('href')).toBe('/notifications')
    expect(filter('All').textContent).toBe('All4')
    expect(filter('Emails').textContent).toBe('Emails1')
    expect(filter('Memos').textContent).toBe('Memos1')
    expect(filter('Invoices').textContent).toBe('Invoices1')
    expect(filter('Agreements').textContent).toBe('Agreements1')
    expect(filter('Unread').textContent).toBe('Unread2')
    // Nothing anywhere uploads, replaces or deletes a document.
    expect(screen.queryByRole('button', { name: /upload|delete|replace|remove|edit/i })).toBeNull()
    expect(document.querySelector('input[type="file"]')).toBeNull()
  })

  it('expands an email to its content, rendered safely, and marks it read; collapses again', async () => {
    await renderCenter()
    await open('Your drawdown DD-501')
    expect(api.markNotificationCenterRead).toHaveBeenCalledWith(['comm-3'])
    expect(api.getNotificationCenterItem).toHaveBeenCalledWith('comm-3')
    expect(header('Your drawdown DD-501').getAttribute('aria-expanded')).toBe('true')
    const panel = document.getElementById('nc-item-comm-3')
    expect(within(panel).getByText('Dear Osprey Ltd,')).toBeTruthy()
    expect(within(panel).getByText('DD-501').tagName).toBe('B')
    // The script, the image's onerror, the javascript: link, the iframe and the style never reach the DOM, nor run.
    expect(panel.querySelector('script, img, iframe, style')).toBeNull()
    expect(panel.innerHTML).not.toMatch(/onerror|onclick|javascript:/i)
    expect(within(panel).getByText('bad link').getAttribute('href')).toBeNull()
    const link = within(panel).getByRole('link', { name: 'details' })
    expect([link.getAttribute('href'), link.getAttribute('target'), link.getAttribute('rel')]).toEqual(['https://las.test/d/501', '_blank', 'noopener noreferrer nofollow'])
    expect(window.__pwned).toBeUndefined()
    expect(within(panel).getByText(/Sent to/).textContent).toContain('a@x.test')
    expect(row('Your drawdown DD-501').textContent).not.toContain('(unread)')
    // Collapse, and open again: the content is not fetched twice, the read item not marked again.
    await open('Your drawdown DD-501')
    expect(document.getElementById('nc-item-comm-3')).toBeNull()
    await open('Your drawdown DD-501')
    expect(api.getNotificationCenterItem).toHaveBeenCalledTimes(1)
    expect(api.markNotificationCenterRead).toHaveBeenCalledTimes(1)
  })

  it('shows a plain-text email as text, never as HTML', async () => {
    api.getNotificationCenterItem.mockResolvedValue({ ...EMAIL, body: 'Dear customer,\n<b>not bold</b> <img src=x onerror="window.__pwned=1">', bodyFormat: 'text' })
    await renderCenter()
    await open('Your drawdown DD-501')
    const panel = document.getElementById('nc-item-comm-3')
    expect(panel.querySelector('img')).toBeNull()
    expect([...panel.querySelectorAll('b')].map((b) => b.textContent)).not.toContain('not bold')
    expect(panel.textContent).toContain('<b>not bold</b> <img src=x onerror="window.__pwned=1">')
    expect(window.__pwned).toBeUndefined()
  })

  it('says when an email’s content cannot be loaded', async () => {
    api.getNotificationCenterItem.mockRejectedValue(new Error('This message can’t be loaded right now. Please try again.'))
    await renderCenter()
    await open('Your drawdown DD-501')
    expect(within(document.getElementById('nc-item-comm-3')).getByRole('alert').textContent).toBe('This message can’t be loaded right now. Please try again.')
  })

  it('opens a memo to view or download it, with its attachment name', async () => {
    await renderCenter()
    await open('Sanction SN-77 approved')
    expect(api.markNotificationCenterRead).toHaveBeenCalledWith(['comm-1'])
    expect(api.getNotificationCenterItem).not.toHaveBeenCalled() // no body: the summary is the content
    const panel = document.getElementById('nc-item-comm-1')
    expect(within(panel).getByText('Your sanction is approved.')).toBeTruthy()
    expect(within(panel).getByText('Sanction_Memo_SN-77.pdf')).toBeTruthy()
    expect(within(panel).queryByText('View only')).toBeNull()
    expect(within(panel).getByRole('link', { name: /Go to Loans & Sanctions/ }).getAttribute('href')).toBe('/loans')
    await act(async () => { fireEvent.click(within(panel).getByRole('button', { name: 'Download Sanction Memo' })) })
    expect(api.downloadLoanDocument).toHaveBeenCalledWith('sanction', '1000-55', 'Sanction_Memo_SN-77.pdf')
    await act(async () => { fireEvent.click(within(panel).getByRole('button', { name: 'View Sanction Memo' })) })
    expect(api.fetchLoanDocumentUrl).toHaveBeenCalledWith('sanction', '1000-55')
    expect(screen.getByRole('dialog', { name: 'Sanction Memo' })).toBeTruthy()
    await act(async () => { fireEvent.click(screen.getByRole('button', { name: 'Close document' })) })
    expect(screen.queryByRole('dialog')).toBeNull()
  })

  it('shows an invoice as view only: View and Download, nothing to change it', async () => {
    await renderCenter()
    await open('Interest invoice for October 2026')
    expect(api.markNotificationCenterRead).not.toHaveBeenCalled() // already read
    const panel = document.getElementById('nc-item-comm-2')
    expect(within(panel).getByText('View only')).toBeTruthy()
    expect(within(panel).getByText('Invoice_Oct_2026.pdf')).toBeTruthy()
    expect(within(panel).getAllByRole('button').map((b) => b.getAttribute('aria-label'))).toEqual(['View Invoice', 'Download Invoice'])
    await act(async () => { fireEvent.click(within(panel).getByRole('button', { name: 'Download Invoice' })) })
    expect(api.downloadLoanDocument).toHaveBeenCalledWith('invoice', 'aW52LTEw', 'Invoice_Oct_2026.pdf')
    await act(async () => { fireEvent.click(within(panel).getByRole('button', { name: 'View Invoice' })) })
    expect(api.fetchLoanDocumentUrl).toHaveBeenCalledWith('invoice', 'aW52LTEw')
    expect(screen.queryByRole('button', { name: /upload|delete|replace|remove|edit/i })).toBeNull()
  })

  it('filters by type and by unread, asking the backend for each view', async () => {
    await renderCenter()
    await act(async () => { fireEvent.click(filter('Agreements')) })
    expect(api.getNotificationCenter).toHaveBeenLastCalledWith({ type: 'agreement', unread: false })
    expect(rows().map((r) => r.textContent)).toEqual([expect.stringContaining('Agreement AGR-1 signed')])
    expect(filter('Agreements').getAttribute('aria-pressed')).toBe('true')
    await act(async () => { fireEvent.click(filter('Emails')) })
    expect(api.getNotificationCenter).toHaveBeenLastCalledWith({ type: 'email', unread: false })
    expect(rows()).toHaveLength(1)
    await act(async () => { fireEvent.click(filter('Invoices')) })
    expect(rows().map((r) => r.textContent)).toEqual([expect.stringContaining('Interest invoice')])
    answer({ items: [EMAIL, MEMO, AGREEMENT], counts: { memo: 1, email: 1, agreement: 1 } })
    await act(async () => { fireEvent.click(filter('Memos')) })
    await act(async () => { fireEvent.click(filter('Invoices')) })
    expect(within(list()).getByText('Nothing in this view')).toBeTruthy()
    await act(async () => { fireEvent.click(filter('All')) })
    await act(async () => { fireEvent.click(filter('Unread')) })
    expect(api.getNotificationCenter).toHaveBeenLastCalledWith({ type: '', unread: true })
    expect(rows()).toHaveLength(2)
  })

  it('marks everything read at once', async () => {
    await renderCenter()
    await act(async () => { fireEvent.click(screen.getByRole('button', { name: /Mark all read/ })) })
    expect(api.markNotificationCenterRead).toHaveBeenCalledWith('all')
    expect(within(list()).queryByText('(unread)')).toBeNull()
    expect(screen.queryByRole('button', { name: /Mark all read/ })).toBeNull()
  })

  it('says when read marks cannot be saved, and does not try', async () => {
    answer({ readState: false, items: [MEMO, AGREEMENT].map((i) => ({ ...i, read: false })), unread: 2 })
    await renderCenter()
    expect(screen.getByText('Read marks can’t be saved right now, so items may show as unread again.')).toBeTruthy()
    expect(screen.queryByRole('button', { name: /Mark all read/ })).toBeNull()
    await open('Agreement AGR-1 signed')
    expect(api.markNotificationCenterRead).not.toHaveBeenCalled()
    expect(within(document.getElementById('nc-item-agr-5')).getByRole('link', { name: /Go to Agreements/ })).toBeTruthy()
  })

  it('shows empty, partly unavailable and unavailable states', async () => {
    answer({ items: [], counts: {}, unread: 0 })
    await renderCenter()
    expect(within(list()).getByText('No notifications yet')).toBeTruthy()
    cleanup()
    answer({ unavailable: ['communications'], items: [AGREEMENT], counts: { agreement: 1 }, unread: 0 })
    await renderCenter()
    expect(screen.getByText(/Messages from LAS \(memos, invoices and emails\) can’t be loaded right now/)).toBeTruthy()
    cleanup()
    api.getNotificationCenter.mockRejectedValue(new Error('Your notifications can’t be loaded right now. Please try again.'))
    await renderCenter()
    expect(within(list()).getByRole('alert').textContent).toContain('Your notifications can’t be loaded right now.')
    expect(within(list()).getByRole('button', { name: /Try again/ })).toBeTruthy()
  })

  it('says when a read mark could not be saved', async () => {
    api.markNotificationCenterRead.mockRejectedValue(new Error('Your notifications can’t be marked as read right now.'))
    await renderCenter()
    await act(async () => { fireEvent.click(screen.getByRole('button', { name: /Mark all read/ })) })
    expect(screen.getByText('Your notifications can’t be marked as read right now.')).toBeTruthy()
  })

  // The PDFs LAS emailed, kept with the message (2026-11-17): opened from the portal's copy, never rebuilt.
  const KEPT = {
    ...MEMO, id: 'comm-7', subject: 'Sanction SN-78 approved - Sanction Memo attached', sanctionNo: 'SN-78', attachment: 'Sanction_Memo_SN-78.pdf',
    document: { kind: 'sanction', id: '1000-56' }, files: [{ index: 1, fileName: 'Sanction_Memo_SN-78.pdf', size: 48213 }], at: '2026-11-17T05:00:00',
  }

  it('opens the PDF kept with a message, the copy emailed, to view or download it', async () => {
    answer({ items: [KEPT, ...ALL.items], unread: 3, counts: { ...ALL.counts, memo: 2 } })
    await renderCenter()
    await open(KEPT.subject)
    const files = within(row(KEPT.subject)).getByRole('list', { name: 'Attachments' })
    expect(files.textContent).toContain('Sanction_Memo_SN-78.pdf')
    expect(files.textContent).toContain('47 KB')
    await act(async () => { fireEvent.click(within(files).getByRole('button', { name: 'View Sanction_Memo_SN-78.pdf' })) })
    expect(api.fetchNotificationFileUrl).toHaveBeenCalledWith('comm-7', 1)
    expect(api.fetchLoanDocumentUrl).not.toHaveBeenCalled()
    expect(screen.getByRole('dialog').textContent).toContain('Notification Center')
    await act(async () => { fireEvent.click(within(screen.getByRole('dialog')).getByRole('button', { name: /Close document/ })) })
    await act(async () => { fireEvent.click(within(files).getByRole('button', { name: 'Download Sanction_Memo_SN-78.pdf' })) })
    expect(api.downloadNotificationFile).toHaveBeenCalledWith('comm-7', 1, 'Sanction_Memo_SN-78.pdf')
    expect(api.downloadLoanDocument).not.toHaveBeenCalled()
  })

  it('says at once when a new message arrives, with its PDF, and shows it in the open list', async () => {
    await renderCenter()
    // What was unread at sign-in is the count only, never an alert.
    expect(screen.queryByTestId('nc-alert')).toBeNull()
    answer({ items: [KEPT, ...ALL.items], unread: 3, counts: { ...ALL.counts, memo: 2 } })
    await act(async () => { window.dispatchEvent(new Event(api.NOTIFICATION_CENTER_CHANGED_EVENT)) })
    const alert = screen.getByTestId('nc-alert')
    expect(alert.textContent).toContain('New message')
    expect(alert.textContent).toContain(KEPT.subject)
    expect(alert.textContent).toContain('Sanction_Memo_SN-78.pdf')
    expect(screen.getByRole('link', { name: 'Notification Center: 3 unread' })).toBeTruthy()
    expect(row(KEPT.subject)).toBeTruthy()
    await act(async () => { fireEvent.click(within(alert).getByRole('button', { name: 'Dismiss' })) })
    expect(screen.queryByTestId('nc-alert')).toBeNull()
    // Checked again with nothing new: no alert.
    await act(async () => { window.dispatchEvent(new Event(api.NOTIFICATION_CENTER_CHANGED_EVENT)) })
    expect(screen.queryByTestId('nc-alert')).toBeNull()
  })
})

describe('SafeHtml', () => {
  it('keeps only the allowlist and never runs anything', () => {
    const { container } = render(<SafeHtml html={'<h2>Notice</h2><table><tr><td colspan="2" onmouseover="x()">cell</td></tr></table><ul><li>one</li></ul>'
      + '<svg><script>window.__pwned=1</script></svg><form><input value="x"><button>go</button></form><p style="position:fixed">styled</p>'
      + '<a href="mailto:help@las.test">mail</a><a href="data:text/html,x">data</a><!-- note -->'} />)
    expect(container.querySelector('h2').textContent).toBe('Notice')
    expect(container.querySelector('td').getAttribute('colspan')).toBe('2')
    expect(container.querySelector('td').getAttribute('onmouseover')).toBeNull()
    expect(container.querySelector('svg, script, form, input, button')).toBeNull()
    expect(container.querySelector('p').getAttribute('style')).toBeNull()
    expect(container.textContent).toContain('go')
    expect(screen.getByText('mail').getAttribute('href')).toBe('mailto:help@las.test')
    expect(screen.getByText('data').getAttribute('href')).toBeNull()
    expect(container.innerHTML).not.toContain('note')
    expect(window.__pwned).toBeUndefined()
  })

  it('refuses every link but http(s) and mailto', () => {
    expect(safeHref('https://las.test/x')).toBe('https://las.test/x')
    expect(safeHref('mailto:a@x.test')).toBe('mailto:a@x.test')
    for (const bad of ['javascript:alert(1)', 'JAVASCRIPT:alert(1)', 'java\tscript:alert(1)', ' javascript:x', 'data:text/html,x', 'vbscript:x', '/relative', '', null]) {
      expect(safeHref(bad)).toBeNull()
    }
  })
})
