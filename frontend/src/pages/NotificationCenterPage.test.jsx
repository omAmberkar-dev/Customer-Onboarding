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
  document: null, hasBody: true, files: [{ index: 1, fileName: 'Drawdown_Memo_DD-501.pdf', size: 2048 }], link: '/loans', source: 'LAS', read: false,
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

async function renderCenter(path = '/notifications') {
  // The session lives in sessionStorage (context/AuthContext.jsx, 2026-11-16).
  sessionStorage.setItem('vendor-onboarding-auth', JSON.stringify({ email: 'n@x.test', vendor_id: 84, token: 't' }))
  await act(async () => { render(<MemoryRouter initialEntries={[path]}><AppRoutes /></MemoryRouter>) })
}
const list = () => screen.getByRole('region', { name: 'Notifications' })
const rows = () => within(list()).getAllByTestId('nc-item')
const row = (subject) => rows().find((r) => r.textContent.includes(subject))
// A row is two buttons (2026-11-19): the row itself goes to the notification's record; the arrow shows its content and PDFs in place.
const main = (subject) => within(row(subject)).getAllByRole('button')[0]
const header = (subject) => within(row(subject)).getByRole('button', { name: /details of/ })
const open = async (subject) => { await act(async () => { fireEvent.click(header(subject)) }) }

beforeEach(() => {
  // The "Open" link and the details arrow are hidden by default (2026-11-24) and come back with this build flag; the tests that drive them switch it on.
  vi.stubEnv('VITE_NC_ROW_LINKS', 'true')
  // jsdom has no object URLs; the PDF viewer revokes the one it showed.
  URL.revokeObjectURL = vi.fn()
  delete window.__pwned
  answer()
  api.getNotificationCenterItem.mockResolvedValue({ ...EMAIL, body: HOSTILE_BODY, bodyFormat: 'html' })
  api.markNotificationCenterRead.mockResolvedValue({ marked: 1 })
})
afterEach(() => { cleanup(); localStorage.clear(); sessionStorage.clear(); vi.clearAllMocks(); vi.unstubAllEnvs() })

describe('Notification Center, as shipped (the Open link and the details arrow hidden)', () => {
  it('shows neither the Open link nor the arrow, and a row’s title is still its way to the record', async () => {
    vi.stubEnv('VITE_NC_ROW_LINKS', 'false')
    await renderCenter()
    expect(rows().length).toBeGreaterThan(0)
    expect(screen.queryAllByRole('button', { name: /details of/ })).toHaveLength(0)
    expect(screen.queryAllByRole('button', { name: /^Open / })).toHaveLength(0)
    expect(main('Sanction SN-77 approved').getAttribute('aria-label')).toContain('Sanction SN-77 approved')
  })
})

describe('Notification Center', () => {
  it('lists every type, newest first, with its pill, references, date and unread mark, and the header icon’s count', async () => {
    await renderCenter()
    expect(screen.getByRole('heading', { level: 1, name: 'Notification Center' })).toBeTruthy()
    expect(rows().map((r) => r.textContent)).toEqual([
      expect.stringContaining('Your drawdown DD-501 is approved (unread)'),
      expect.stringContaining('Interest invoice for October 2026'),
      expect.stringContaining('Sanction SN-77 approved - Sanction Memo attached (unread)'),
    ])
    // Documents only: the agreement event is a message, the bell's, not listed here.
    expect(screen.queryByText(/Agreement AGR-1 signed/)).toBeNull()
    expect(['Email', 'Invoice', 'Memo'].map((label, i) => within(rows()[i]).getByText(label))).toHaveLength(3)
    expect(header('Your drawdown DD-501').getAttribute('aria-expanded')).toBe('false')
    // A table: its own columns for the application, sanction and drawdown.
    expect(within(screen.getByRole('table', { name: 'Documents' })).getAllByRole('columnheader').map((h) => h.textContent)).toEqual(['Unread', 'Type', 'Document', 'Application', 'Sanction', 'Drawdown', 'Date', 'Actions'])
    const cells = within(row('Your drawdown DD-501')).getAllByRole('cell').map((c) => c.textContent)
    expect(cells).toEqual(expect.arrayContaining(['1000-55', 'SN-77', 'DD-501']))
    expect(within(row('Your drawdown DD-501')).getByText('16 Nov 2026', { exact: false })).toBeTruthy()
    // ONE icon in the header (the bell: it opens the sliding panel), and the phone drawer's own entry to this page, both with the count.
    expect(screen.getByRole('button', { name: 'Notifications: 2 unread' })).toBeTruthy()
    expect(screen.getByRole('link', { name: 'Notification Center: 2 unread' }).getAttribute('href')).toBe('/notifications')
    // ONE screen: the old per-type tabs are not here; the nine subsections (2026-11-23) are, within it, with All.
    for (const tab of ['Emails', 'Memos', 'Invoices', 'Agreements', 'Receipts', 'Allocations', 'Drawdowns', 'Sanctions'])
      expect(screen.queryByRole('button', { name: new RegExp(`^${tab}\\d*$`) })).toBeNull()
    for (const tab of ['All', 'Sanction Memo', 'Disbursement Memo', 'Agreement', 'Invoice', 'Receipt', 'Refund', 'Limit Monitoring', 'Prepayment', 'Loan Closure'])
      expect(screen.getByRole('button', { name: new RegExp(`^${tab} \\d`) })).toBeTruthy()
    expect(screen.getByRole('button', { name: /^Unread Only/ }).textContent).toBe('Unread Only2')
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
    expect(within(panel).queryByText('View Only')).toBeNull()
    expect(within(panel).getByRole('link', { name: /Go to Application & Sanction/ }).getAttribute('href')).toBe('/loans')
    await act(async () => { fireEvent.click(within(panel).getByRole('button', { name: 'Download Sanction Memo' })) })
    expect(api.downloadLoanDocument).toHaveBeenCalledWith('sanction', '1000-55', 'Sanction_Memo_SN-77.pdf')
    await act(async () => { fireEvent.click(within(panel).getByRole('button', { name: 'View Sanction Memo' })) })
    expect(api.fetchLoanDocumentUrl).toHaveBeenCalledWith('sanction', '1000-55')
    expect(screen.getByRole('dialog', { name: 'Sanction Memo' })).toBeTruthy()
    await act(async () => { fireEvent.click(screen.getByRole('button', { name: 'Close Document' })) })
    expect(screen.queryByRole('dialog')).toBeNull()
  })

  it('shows an invoice as view only: View and Download, nothing to change it', async () => {
    await renderCenter()
    await open('Interest invoice for October 2026')
    expect(api.markNotificationCenterRead).not.toHaveBeenCalled() // already read
    const panel = document.getElementById('nc-item-comm-2')
    expect(within(panel).getByText('View Only')).toBeTruthy()
    expect(within(panel).getByText('Invoice_Oct_2026.pdf')).toBeTruthy()
    expect(within(panel).getAllByRole('button').map((b) => b.getAttribute('aria-label'))).toEqual(['View Invoice', 'Download Invoice'])
    await act(async () => { fireEvent.click(within(panel).getByRole('button', { name: 'Download Invoice' })) })
    expect(api.downloadLoanDocument).toHaveBeenCalledWith('invoice', 'aW52LTEw', 'Invoice_Oct_2026.pdf')
    await act(async () => { fireEvent.click(within(panel).getByRole('button', { name: 'View Invoice' })) })
    expect(api.fetchLoanDocumentUrl).toHaveBeenCalledWith('invoice', 'aW52LTEw')
    expect(screen.queryByRole('button', { name: /upload|delete|replace|remove|edit/i })).toBeNull()
  })

  it('has a small View and Download on each document’s own row, no need to open it', async () => {
    await renderCenter()
    const memo = row('Sanction SN-77 approved')
    await act(async () => { fireEvent.click(within(memo).getByRole('button', { name: 'Download Sanction Memo' })) })
    expect(api.downloadLoanDocument).toHaveBeenCalledWith('sanction', '1000-55', expect.stringMatching(/\.pdf$/))
    await act(async () => { fireEvent.click(within(memo).getByRole('button', { name: 'View Sanction Memo' })) })
    expect(api.fetchLoanDocumentUrl).toHaveBeenCalledWith('sanction', '1000-55')
    // A message with a kept PDF views that very copy.
    await act(async () => { fireEvent.click(within(row('Your drawdown DD-501')).getByRole('button', { name: 'View Drawdown_Memo_DD-501.pdf' })) })
    expect(api.fetchNotificationFileUrl).toHaveBeenCalledWith('comm-3', 1)
  })

  it('shows only the unread ones when asked, and everything again when not', async () => {
    await renderCenter()
    expect(rows()).toHaveLength(3)
    await act(async () => { fireEvent.click(screen.getByRole('button', { name: /^Unread Only/ })) })
    expect(rows().map((r) => r.textContent)).toEqual([expect.stringContaining('Your drawdown DD-501'), expect.stringContaining('Sanction SN-77 approved')])
    expect(screen.getByRole('button', { name: /^Unread Only/ }).getAttribute('aria-pressed')).toBe('true')
    await act(async () => { fireEvent.click(screen.getByRole('button', { name: /^Unread Only/ })) })
    expect(rows()).toHaveLength(3)
  })

  it('shows the messages in the order the backend answered (newest first), and a new one arrives at the top by itself', async () => {
    answer({ items: [EMAIL, INVOICE, MEMO, AGREEMENT] })
    await renderCenter()
    expect(rows().map((r) => [EMAIL, INVOICE, MEMO].findIndex((i) => r.textContent.includes(i.subject)))).toEqual([0, 1, 2])
    const NEW = { ...EMAIL, id: 'comm-9', type: 'receipt', subject: 'Receipt 30000005: payment of Rs.25,000.00 approved', at: '2026-11-19T09:00:00', read: false, link: '/payments?receipt=30000005', hasBody: true }
    answer({ items: [NEW, ...ALL.items], unread: 3 })
    await act(async () => { window.dispatchEvent(new Event(api.NOTIFICATION_CENTER_ARRIVED_EVENT)) })
    expect(rows()[0].textContent).toContain('Receipt 30000005')
    expect(rows()[0].textContent).toContain('(unread)')
    expect(rows()).toHaveLength(4) // the history stays
  })

  it('goes to the notification’s own record when its row is opened, marking it read', async () => {
    const RECEIPT = { ...EMAIL, id: 'comm-8', type: 'receipt', subject: 'Receipt 30000005 approved', link: '/payments?receipt=30000005', hasBody: false, read: false }
    answer({ items: [RECEIPT, ...ALL.items], unread: 3 })
    await renderCenter()
    await act(async () => { fireEvent.click(main('Receipt 30000005 approved')) })
    expect(api.markNotificationCenterRead).toHaveBeenCalledWith(['comm-8'])
    // Receipts (the page the link names), not the Notification Center any more.
    expect(await screen.findByRole('heading', { level: 1, name: 'Receipts' })).toBeTruthy()
  })

  it('lists documents only: memos, invoices, receipts and anything with a PDF; a plain message is the bell’s', async () => {
    const PLAIN = { ...EMAIL, id: 'comm-20', type: 'drawdown', subject: 'Drawdown request 10000257 raised by your relationship manager', files: [], hasBody: true, attachment: null, document: null, read: false }
    const RECEIPT = { ...PLAIN, id: 'comm-21', type: 'receipt', subject: 'Receipt 30000005 approved' }
    answer({ items: [PLAIN, RECEIPT, ...ALL.items], unread: 5 })
    await renderCenter()
    expect(row('Receipt 30000005 approved')).toBeTruthy() // a receipt is a document kind
    expect(screen.queryByText(/raised by your relationship manager/)).toBeNull()
    expect(screen.queryByText(/Agreement AGR-1 signed/)).toBeNull()
  })

  it('marks everything read at once', async () => {
    await renderCenter()
    await act(async () => { fireEvent.click(screen.getByRole('button', { name: /Mark all read/ })) })
    expect(api.markNotificationCenterRead).toHaveBeenCalledWith(expect.arrayContaining(['comm-3', 'comm-1']))
    expect(within(list()).queryByText('(unread)')).toBeNull()
    expect(screen.queryByRole('button', { name: /Mark all read/ })).toBeNull()
  })

  it('says when read marks cannot be saved, and does not try', async () => {
    answer({ readState: false, items: [{ ...MEMO, read: false }], unread: 1 })
    await renderCenter()
    expect(screen.getByText('Read Marks Can’t Be Saved Right Now, So Items May Show as Unread Again.')).toBeTruthy()
    expect(screen.queryByRole('button', { name: /Mark all read/ })).toBeNull()
    await open('Sanction SN-77 approved')
    expect(api.markNotificationCenterRead).not.toHaveBeenCalled()
    expect(within(document.getElementById('nc-item-comm-1')).getByRole('link', { name: /Go to Application & Sanction/ })).toBeTruthy()
  })

  it('shows empty, partly unavailable and unavailable states', async () => {
    answer({ items: [], counts: {}, unread: 0 })
    await renderCenter()
    expect(within(list()).getByText('No notifications yet')).toBeTruthy()
    cleanup()
    answer({ unavailable: ['communications'], items: [AGREEMENT], counts: { agreement: 1 }, unread: 0 })
    await renderCenter()
    expect(screen.getByText(/Messages From LAS \(Memos, Invoices, Receipts and Emails\) can’t be loaded right now/)).toBeTruthy()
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
    await act(async () => { fireEvent.click(within(screen.getByRole('dialog')).getByRole('button', { name: /Close Document/ })) })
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
    expect(alert.textContent).toContain('New notification')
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

describe('The nine subsections', () => {
  // What notification_center.py answers for LAS's events: each item carries the `category` the backend worked out.
  const item = (id, type, subject, category, at, extra = {}) => ({
    id, type, subject, summary: '', at, sentTo: null, applicationRef: null, sanctionNo: '9', drawdownNo: null, attachment: null, document: null,
    hasBody: false, files: [], link: '/loans', source: 'LAS', read: false, category, ...extra,
  })
  const pdf = (name) => [{ index: 1, fileName: name, size: 2048 }]
  // As the backend answers: newest first (notification_center.py orders the list; the page shows it as it is).
  const EVENTS = [
    item('comm-10', 'memo', 'Sanction 9 approved - Sanction Memo attached', 'sanction', '2026-11-20T09:00:00', { files: pdf('Sanction_Memo_9.pdf'), attachment: 'Sanction_Memo_9.pdf' }),
    item('comm-12', 'sanction', 'Pledge successful for your loan application 55', 'sanction', '2026-11-19T09:00:00', { files: pdf('Pledge_Confirmation_55.pdf') }),
    item('comm-11', 'memo', 'Drawdown 700001 approved - Drawdown Memo attached', 'disbursement', '2026-11-21T09:00:00', { files: pdf('Drawdown_Memo_700001.pdf'), link: '/drawdowns?request=1000-77' }),
    item('comm-19', 'drawdown', 'Loan amount of Rs.1,00,000.00 paid for drawdown 700001', 'disbursement', '2026-11-21T12:00:00', { files: pdf('Loan_Payment_Advice_700001.pdf'), link: '/drawdowns?request=1000-77' }),
    item('agr-5', 'agreement', 'Your loan agreement is ready to sign', 'agreement', '2026-11-18T10:00:00', { link: '/agreements', source: 'Portal' }),
    item('comm-18', 'invoice', 'Interest invoice for October 2026', 'invoice', '2026-11-16T09:00:00', { attachment: 'Invoice.pdf', document: { kind: 'invoice', id: 'aW52LTEw' }, link: '/invoices' }),
    item('comm-13', 'receipt', 'Receipt 30000005: payment of Rs.25,000.00 approved', 'receipt', '2026-11-22T09:00:00', { link: '/payments?receipt=30000005' }),
    item('comm-14', 'refund', 'Refund RF-1A2B3C4D paid: Rs.600.00', 'refund', '2026-11-23T09:00:00', { files: pdf('Refund_Payment_Advice.pdf'), link: '/refunds?refund=RF-1A2B3C4D' }),
    item('comm-15', 'collateral', 'Margin shortfall on Sanction 9', 'limit', '2026-11-18T09:00:00', { link: '/loans?focus=collateral&sanction_no=9' }),
    item('comm-16', 'collateral', 'Repayment performed on Sanction 9', 'prepayment', '2026-11-17T09:00:00', { files: pdf('Prepayment_Advice_PP-1.pdf'), link: '/loans?focus=collateral&sanction_no=9' }),
    item('comm-17', 'closure', 'Facility 9 closed - Loan Closure Letter attached', 'closure', '2026-11-24T09:00:00', { files: pdf('Loan_Closure_Letter_9.pdf'), link: '/loan-closure?request=CR-ABCD1234' }),
    item('comm-20', 'email', 'Welcome to the portal', null, '2026-11-15T09:00:00', { summary: 'Your account is ready.' }),
  ].sort((x, y) => y.at.localeCompare(x.at))
  const shownTitles = () => rows().map((r) => r.querySelector('b').textContent.replace(' (unread)', ''))
  const tab = (name) => within(screen.getByRole('group', { name: 'Subsections' })).getByRole('button', { name: new RegExp(`^${name} \\d`) })
  const go = async (name) => { await act(async () => { fireEvent.click(tab(name)) }) }

  beforeEach(() => answer({ items: EVENTS, unread: EVENTS.length }))

  it('keeps all nine inside the one Notification Center, with All showing every notification, newest first', async () => {
    await renderCenter()
    expect(screen.getAllByRole('heading', { level: 1 })).toHaveLength(1)
    // Every notification in a subsection (11 of the 12 sent); the plain welcome email has no document and no subsection, so it is the bell's.
    expect(shownTitles()).toHaveLength(EVENTS.length - 1)
    expect(shownTitles()).not.toContain('Welcome to the portal')
    expect(shownTitles()[0]).toBe('Facility 9 closed - Loan Closure Letter attached')
    expect(shownTitles().at(-1)).toBe('Interest invoice for October 2026')
  })

  it('keeps the Sanction Memo and the Disbursement Memo apart, each with its own events', async () => {
    await renderCenter()
    await go('Sanction Memo')
    expect(shownTitles()).toEqual(['Sanction 9 approved - Sanction Memo attached', 'Pledge successful for your loan application 55'])
    await go('Disbursement Memo')
    expect(shownTitles()).toEqual(['Loan amount of Rs.1,00,000.00 paid for drawdown 700001', 'Drawdown 700001 approved - Drawdown Memo attached'])
  })

  it('gives Agreement and Invoice their own subsections', async () => {
    await renderCenter()
    await go('Agreement')
    expect(shownTitles()).toEqual(['Your loan agreement is ready to sign'])
    await go('Invoice')
    expect(shownTitles()).toEqual(['Interest invoice for October 2026'])
  })

  it('files every other event in its own subsection, newest first, and never in another', async () => {
    await renderCenter()
    const expected = {
      Receipt: ['Receipt 30000005: payment of Rs.25,000.00 approved'],
      Refund: ['Refund RF-1A2B3C4D paid: Rs.600.00'],
      'Limit Monitoring': ['Margin shortfall on Sanction 9'],
      Prepayment: ['Repayment performed on Sanction 9'],
      'Loan Closure': ['Facility 9 closed - Loan Closure Letter attached'],
    }
    for (const [name, titles] of Object.entries(expected)) {
      await go(name)
      expect(shownTitles()).toEqual(titles)
    }
    await go('All')
    expect(shownTitles()).toHaveLength(11)
  })

  it('counts each subsection, with its own unread count; no document is counted twice', async () => {
    await renderCenter()
    expect(tab('Receipt').textContent).toBe('Receipt1Unread: 1')
    expect(tab('Sanction Memo').textContent).toBe('Sanction Memo2Unread: 2')
    expect(tab('Disbursement Memo').textContent).toBe('Disbursement Memo2Unread: 2')
    expect(tab('Agreement').textContent).toBe('Agreement1Unread: 1')
    expect(tab('Invoice').textContent).toBe('Invoice1Unread: 1')
    expect(tab('All').textContent).toBe('All11Unread: 11')
    // Every one of the 11 is in exactly one subsection: the counts add up to 11, never to more.
    const total = ['Sanction Memo', 'Disbursement Memo', 'Agreement', 'Invoice', 'Receipt', 'Refund', 'Limit Monitoring', 'Prepayment', 'Loan Closure']
      .reduce((n, name) => n + Number(tab(name).textContent.match(/(\d+)Unread/)[1]), 0)
    expect(total).toBe(11)
  })

  it('shows a notification with no document without an empty attachment section, and one with a PDF with View and Download', async () => {
    await renderCenter()
    await go('Limit Monitoring')
    // Nothing to attach and nothing more to show: no arrow to open, no attachment section, no View or Download.
    expect(within(row('Margin shortfall on Sanction 9')).queryByRole('button', { name: /details of/ })).toBeNull()
    expect(screen.queryByRole('list', { name: 'Attachments' })).toBeNull()
    expect(within(row('Margin shortfall on Sanction 9')).queryByRole('button', { name: /^(View|Download) / })).toBeNull()
    await go('Refund')
    await open('Refund RF-1A2B3C4D paid')
    expect(within(screen.getByRole('list', { name: 'Attachments' })).getByRole('button', { name: 'View Refund_Payment_Advice.pdf' })).toBeTruthy()
    expect(within(screen.getByRole('list', { name: 'Attachments' })).getByRole('button', { name: 'Download Refund_Payment_Advice.pdf' })).toBeTruthy()
  })

  // LAS's Limit Monitoring alert is an email by type; the backend files it under Limit Monitoring (notification_center.py _category).
  const LIMIT_ALERT = () => item('comm-30', 'email', 'Limit alert: facility 9990-9', 'limit', '2026-11-24T09:00:00', {
    hasBody: true, summary: 'The outstanding is above the updated maximum loan amount.', link: '/loans?focus=collateral&sanction_no=9',
  })
  const LIMIT_BODY = { body: '<p>The outstanding balance on your facility is above the updated maximum loan amount.</p>', bodyFormat: 'html' }

  it('reads a Limit Monitoring notice in place, from its title or its eye, with a way on to the sanction’s collateral', async () => {
    answer({ items: [LIMIT_ALERT(), ...EVENTS], unread: EVENTS.length + 1 })
    api.getNotificationCenterItem.mockResolvedValue(LIMIT_BODY)
    await renderCenter()
    await go('Limit Monitoring')
    expect(within(row('Limit alert: facility 9990-9')).getByText('Limit Monitoring')).toBeTruthy() // the chip, not "Email"
    await act(async () => { fireEvent.click(within(row('Limit alert: facility 9990-9')).getByRole('button', { name: /^View notice/ })) })
    const dialog = screen.getByRole('dialog')
    expect(within(dialog).getByText(/outstanding balance on your facility is above/)).toBeTruthy()
    expect(within(dialog).getByRole('link', { name: /Go to Application & Sanction/ }).getAttribute('href')).toBe('/loans?focus=collateral&sanction_no=9')
    expect(api.markNotificationCenterRead).toHaveBeenCalledWith(['comm-30'])
    await act(async () => { fireEvent.click(within(dialog).getByRole('button', { name: 'Close' })) })
    expect(screen.queryByRole('dialog')).toBeNull()
    // The title does the same; a notice with nothing to read has no eye and goes to its record.
    await act(async () => { fireEvent.click(within(row('Limit alert: facility 9990-9')).getByRole('button', { name: /Read the notice/ })) })
    expect(screen.getByRole('dialog')).toBeTruthy()
    expect(within(row('Margin shortfall on Sanction 9')).queryByRole('button', { name: /^View notice/ })).toBeNull()
  })

  it('shows a whole-page email (the shortfall and limit alert emails are full HTML pages) as itself in a frame, never as raw markup', async () => {
    answer({ items: [LIMIT_ALERT(), ...EVENTS], unread: EVENTS.length + 1 })
    api.getNotificationCenterItem.mockResolvedValue({ body: '<!doctype html><html><head><style>td{color:red}</style></head><body><p>Facility details</p></body></html>', bodyFormat: 'document' })
    await renderCenter('/notifications?tab=limit&notice=comm-30')
    const dialog = screen.getByRole('dialog')
    const frame = within(dialog).getByTitle('Limit alert: facility 9990-9')
    expect(frame.tagName).toBe('IFRAME')
    // Locked down: no scripts, and the markup is in the frame, not in the page's own text.
    expect(frame.getAttribute('sandbox')).not.toContain('allow-scripts')
    expect(dialog.textContent).not.toContain('<html')
    expect(dialog.textContent).not.toContain('<style>')
  })

  it('opens the notice a link names (the bell’s), on the Limit Monitoring tab', async () => {
    answer({ items: [LIMIT_ALERT(), ...EVENTS], unread: EVENTS.length + 1 })
    api.getNotificationCenterItem.mockResolvedValue(LIMIT_BODY)
    await renderCenter('/notifications?tab=limit&notice=comm-30')
    expect(tab('Limit Monitoring').getAttribute('aria-pressed')).toBe('true')
    expect(within(screen.getByRole('dialog')).getByText(/outstanding balance on your facility is above/)).toBeTruthy()
    expect(api.getNotificationCenterItem).toHaveBeenCalledWith('comm-30')
    // It opened once: closing it leaves it closed.
    await act(async () => { fireEvent.click(within(screen.getByRole('dialog')).getByRole('button', { name: 'Close' })) })
    expect(screen.queryByRole('dialog')).toBeNull()
  })

  it('opens each transaction record from its row, and says when a subsection is empty', async () => {
    await renderCenter()
    await go('Receipt')
    await act(async () => { fireEvent.click(main('Receipt 30000005')) })
    expect(api.markNotificationCenterRead).toHaveBeenCalledWith(['comm-13'])
    cleanup()
    answer({ items: EVENTS.filter((e) => e.category !== 'refund'), unread: 11 })
    await renderCenter()
    await go('Refund')
    expect(screen.getByText('No Refund notifications yet')).toBeTruthy()
  })
})
