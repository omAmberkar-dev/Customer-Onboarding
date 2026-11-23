import { describe, expect, it, vi } from 'vitest'
import { bellWhen, fromBell, fromCenter, keepDerived, markUnifiedRead, mergeNotifications, unreadOf, workflowOf } from './notifications'

/*
 * The one list (utils/notifications.js): the Notification Center's messages and the bell's own items in one shape, newest first, the
 * same id once, the bell items LAS already pushes left out, and read marks sent to the side that holds each item.
 */
const message = (id, at, extra = {}) => ({ id, type: 'receipt', subject: `S ${id}`, summary: '', at, link: '/payments', read: false, ...extra })
const bell = (id, workflow, stage, on, extra = {}) => ({ id, kind: 'update', tone: 'pending', workflow, stage, title: `B ${id}`, detail: ['d1', '', 'd2'], on, to: '/x', read: false, ...extra })

describe('which bell items are kept', () => {
  it('leaves out what LAS now pushes, keeps what it does not, and always keeps what needs the customer', () => {
    const covered = [['loans', 'maker'], ['loans', 'checker'], ['loans', 'approved'], ['loans', 'rejected'], ['drawdowns', 'maker'], ['drawdowns', 'checker'], ['drawdowns', 'approved'],
      ['drawdowns', 'rejected'], ['payments', 'verifying'], ['payments', 'confirmed'], ['payments', 'rejected'], ['payments', 'allocated'], ['invoices', 'issued'], ['invoices', 'submitted']]
    for (const [workflow, stage] of covered) expect(keepDerived(bell('x', workflow, stage, '2026-11-19')), `${workflow}/${stage}`).toBe(false)
    const kept = [['onboarding', 'checker'], ['onboarding', 'approved'], ['change_requests', 'maker'], ['drawdowns', 'disbursed'], ['drawdowns', 'settled'], ['agreement', 'agreement'], ['repayments', 'due']]
    for (const [workflow, stage] of kept) expect(keepDerived(bell('x', workflow, stage, '2026-11-19')), `${workflow}/${stage}`).toBe(true)
    // An action is never left out, even in a workflow LAS pushes (a correction asked for, a payment overdue).
    expect(keepDerived(bell('x', 'payments', 'verifying', '2026-11-19', { kind: 'action' }))).toBe(true)
  })

  it('reads an old item’s workflow from the page it opens', () => {
    expect(workflowOf({ to: '/drawdowns' })).toBe('drawdowns')
    expect(workflowOf({ to: '/payments?receipt=7001' })).toBe('payments')
    expect(workflowOf({ to: '/nowhere' })).toBe('other')
    expect(workflowOf({ workflow: 'onboarding', to: '/loans' })).toBe('onboarding')
  })
})

describe('the merged list', () => {
  it('is one list, newest first, whatever order each source answered in', () => {
    const merged = mergeNotifications(
      [message('comm-1', '2026-11-19T05:00:00'), message('comm-3', '2026-11-19T09:00:00'), message('comm-2', '2026-11-18T23:59:00')],
      [bell('onb-1', 'onboarding', 'checker', '2026-11-19'), bell('onb-0', 'onboarding', 'submitted', '2026-11-10')],
    )
    // A bell item is dated by the day only, counted from the start of that day: on 19 Nov it sits below both pushes of that day (which have a
    // real time) and above the previous evening's.
    expect(merged.map((n) => n.id)).toEqual(['comm-3', 'comm-1', 'onb-1', 'comm-2', 'onb-0'])
  })

  it('never lets a bell item dated in the future (a due date, a value date) sit above what has just happened', () => {
    const now = new Date()
    const day = (offset) => {
      const d = new Date(now.getFullYear(), now.getMonth(), now.getDate() + offset)
      return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`
    }
    const merged = mergeNotifications(
      [message('comm-now', `${day(0)}T13:03:58`), message('comm-earlier', `${day(-1)}T14:48:00`)],
      [bell('due-later', 'repayments', 'due', day(5)), bell('ahead-tomorrow', 'onboarding', 'checker', day(1)), bell('stage-today', 'onboarding', 'submitted', day(0))],
    )
    // The push at 13:03 today is first; the items dated ahead count as today (start of day), so they follow it, still above yesterday's push.
    expect(merged[0].id).toBe('comm-now')
    expect(merged.at(-1).id).toBe('comm-earlier')
    expect(merged.slice(1, 4).map((n) => n.id).sort()).toEqual(['ahead-tomorrow', 'due-later', 'stage-today'])
    // The date shown is today, never a day that has not come.
    expect(merged.find((n) => n.id === 'due-later').when).toBe(`${day(0)}T00:00:00`)
  })

  it('counts a bell item’s day from its start, and a missing day as no time at all', () => {
    expect(bellWhen('2026-11-19', '2026-11-23')).toBe('2026-11-19T00:00:00')
    expect(bellWhen('2026-12-01', '2026-11-23')).toBe('2026-11-23T00:00:00')
    expect(bellWhen('', '2026-11-23')).toBe('')
    expect(bellWhen(undefined, '2026-11-23')).toBe('')
  })

  it('tells the same notification once (an agreement event is in both sources) and the centre’s copy wins', () => {
    const merged = mergeNotifications([message('agr-A-1-v1-issued', '2026-11-01T10:00:00', { type: 'agreement' })], [bell('agr-A-1-v1-issued', 'agreement', 'agreement', '2026-11-01')])
    expect(merged).toHaveLength(1)
    expect(merged[0].source).toBe('center')
  })

  it('does not copy or invent: each row keeps its source item, its link and its read state', () => {
    const c = fromCenter(message('comm-9', '2026-11-19T09:00:00', { link: '/payments?receipt=3009', read: true }))
    expect([c.id, c.source, c.title, c.link, c.read, c.raw.id]).toEqual(['comm-9', 'center', 'S comm-9', '/payments?receipt=3009', true, 'comm-9'])
    const b = fromBell(bell('due-1', 'repayments', 'due', '2026-11-20', { kind: 'action', to: '/repayments' }))
    expect([b.source, b.kind, b.link, b.workflow, b.text]).toEqual(['bell', 'action', '/repayments', 'repayments', 'd1 · d2'])
    expect(mergeNotifications(null, undefined)).toEqual([])
  })

  it('counts unread ones', () => {
    expect(unreadOf(mergeNotifications([message('a', '2026-11-19T01:00:00'), message('b', '2026-11-19T02:00:00', { read: true })], []))).toBe(1)
  })
})

describe('marking read', () => {
  const list = mergeNotifications([message('comm-1', '2026-11-19T05:00:00')], [bell('onb-1', 'onboarding', 'checker', '2026-11-19')])
  const api = () => ({ markNotificationCenterRead: vi.fn(async () => ({})), markNotificationsRead: vi.fn(async () => ({})) })

  it('sends each id to the side that holds it, and only that side', async () => {
    const a = api()
    await markUnifiedRead(list, ['comm-1'], a)
    expect(a.markNotificationCenterRead).toHaveBeenCalledWith(['comm-1'])
    expect(a.markNotificationsRead).not.toHaveBeenCalled()
    const b = api()
    await markUnifiedRead(list, ['onb-1'], b)
    expect(b.markNotificationsRead).toHaveBeenCalledWith(['onb-1'])
    expect(b.markNotificationCenterRead).not.toHaveBeenCalled()
  })

  it('marks everything on both sides, and an id nobody holds on neither', async () => {
    const a = api()
    await markUnifiedRead(list, 'all', a)
    expect(a.markNotificationCenterRead).toHaveBeenCalledWith('all')
    expect(a.markNotificationsRead).toHaveBeenCalledWith('all')
    const b = api()
    await markUnifiedRead(list, ['someone-elses'], b)
    expect(b.markNotificationCenterRead).not.toHaveBeenCalled()
    expect(b.markNotificationsRead).not.toHaveBeenCalled()
  })
})
