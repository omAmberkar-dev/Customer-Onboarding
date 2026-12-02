import { describe, expect, it } from 'vitest'
import { currentPhaseOf, scopeOf, sumOf, trackerOf } from './loanTracker'
import { sanctionRacers } from './loanTrack'

const TODAY = new Date('2026-10-28T12:00:00')
const journey = (over = {}) => ({ onboarded: true, sanctions: [], drawdowns: [], invoices: [], invoicesAvailable: true, ...over })
const sanction = (over = {}) => ({ id: '1000-11', requestNo: '11', sanctionNo: '', status: 'under_review', limit: 5000000, currency: 'INR', appliedOn: '2026-10-01', decidedOn: '', startDate: '', endDate: '', hasDocument: false, ...over })
const approved = (over = {}) => sanction({ sanctionNo: '100411', status: 'approved', decidedOn: '2026-10-05', startDate: '2026-10-06', endDate: '2027-10-05', hasDocument: true, ...over })
const drawdown = (over = {}) => ({ id: '1000-5', requestNo: '5', drawdownNo: '', sanctionNo: '100411', status: 'requested', amount: 1000000, currency: 'INR', requestedOn: '2026-10-10', endDate: '2027-04-10', ...over })
const states = (t) => Object.fromEntries(t.phases.map((p) => [p.id, [p.state, p.steps.map((s) => s.state).join(',')]]))

describe('trackerOf', () => {
  it('a new customer: only onboarding done, the application is the current step', () => {
    const t = trackerOf(journey(), { today: TODAY })
    expect(states(t)).toEqual({
      origination: ['current', 'done,current,upcoming'],
      sanction: ['upcoming', 'upcoming,upcoming,upcoming,upcoming,upcoming'],
      disbursement: ['upcoming', 'upcoming,upcoming,upcoming'],
      servicing: ['upcoming', 'upcoming,upcoming'],
    })
    expect(t.current).toBe('origination')
    expect(t.phases[0].steps[1].note).toBe('Your Relationship Manager Raises It for You.')
  })

  it('an application under review: assessment and approval are in progress', () => {
    const t = trackerOf(journey({ sanctions: [sanction()] }), { today: TODAY })
    expect(states(t).origination).toEqual(['current', 'done,done,current'])
    expect(states(t).sanction).toEqual(['current', 'current,upcoming,upcoming,upcoming,upcoming'])
    expect(t.phases[0].steps[1]).toMatchObject({ note: 'Sanction Request No. 11', date: '2026-10-01' })
    expect(t.current).toBe('origination')
  })

  it('an approved sanction: memo issued, facility active, a drawdown can be requested', () => {
    const t = trackerOf(journey({ sanctions: [approved()] }), { today: TODAY })
    // An older LAS sends no pledge status: the two pledge steps are shown, upcoming, and do not hold the phase open.
    expect(states(t).sanction).toEqual(['done', 'done,upcoming,upcoming,done,done'])
    expect(t.phases[1].steps[0]).toMatchObject({ note: 'Sanction No. 100411', date: '2026-10-05' })
    expect(t.phases[1].steps[4].note).toBe('Valid until 2027-10-05')
    expect(states(t).disbursement).toEqual(['current', 'current,upcoming,upcoming'])
    expect(t.current).toBe('disbursement')
    expect(t.totals).toMatchObject({ applications: 1, activeFacilities: 1, sanctionedLimit: { amount: 5000000, currency: 'INR' } })
  })

  it('a sanction approved for a later start is not yet active', () => {
    const t = trackerOf(journey({ sanctions: [approved({ startDate: '2026-11-01' })] }), { today: TODAY })
    expect(t.phases[1].steps[4]).toMatchObject({ state: 'current', note: 'Starts 2026-11-01' })
    expect(t.totals.activeFacilities).toBe(0)
  })

  it('a refused application stops the journey at the sanction', () => {
    const t = trackerOf(journey({ sanctions: [sanction({ status: 'not_approved', decidedOn: '2026-10-04' })] }), { today: TODAY })
    expect(states(t).sanction[0]).toBe('stopped')
    expect(t.phases[1].steps[0]).toMatchObject({ state: 'stopped', note: 'Your Application Was Not Approved.' })
    expect(t.current).toBe('sanction')
  })

  it('drawdowns move through approval, disbursement and settlement', () => {
    const at = (status, extra = {}) => trackerOf(journey({ sanctions: [approved()], drawdowns: [drawdown({ status, ...extra })] }), { today: TODAY })
    expect(states(at('requested')).disbursement).toEqual(['current', 'done,current,upcoming'])
    expect(states(at('approved', { drawdownNo: '23000068' })).disbursement).toEqual(['current', 'done,done,current'])
    expect(at('approved', { drawdownNo: '23000068' }).phases[2].steps[1].note).toBe('Drawdown No. 23000068')
    const paid = at('disbursed', { drawdownNo: '23000068' })
    expect(states(paid).disbursement).toEqual(['done', 'done,done,done'])
    expect(paid.phases[2].steps[2].amount).toEqual({ amount: 1000000, currency: 'INR' })
    expect(states(paid).servicing).toEqual(['current', 'current,current'])
    expect(paid.phases[3].steps[1].note).toBe('Repay by 2027-04-10')
    expect(paid.current).toBe('servicing')
    expect(states(at('settled')).servicing).toEqual(['current', 'current,done'])
    expect(states(at('not_approved')).disbursement).toEqual(['stopped', 'done,stopped,upcoming'])
  })

  it('posted invoices complete invoicing; unreadable invoices are unknown, not missing', () => {
    const base = { sanctions: [approved()], drawdowns: [drawdown({ status: 'settled' })] }
    const t = trackerOf(journey({ ...base, invoices: [{ id: 'a', sanctionNo: '100411', dueDate: '2026-10-31' }] }), { today: TODAY })
    expect(states(t).servicing).toEqual(['done', 'done,done'])
    expect(t.current).toBe('servicing') // all done: the last phase
    const unknown = trackerOf(journey({ ...base, invoicesAvailable: false }), { today: TODAY })
    expect(unknown.phases[3].steps[0]).toMatchObject({ state: 'unknown', note: 'Your Invoices Can’t Be Shown Right Now.' })
  })
})

// The two security pledge milestones of the Sanction phase (2026-11-23), from the `pledge` block LAS works out from TPI's records.
describe('the security pledge steps', () => {
  const pledge = (over = {}) => ({ state: 'not_started', initiatedOn: '', pledgedOn: '', lines: [], ...over })
  const steps = (s, extra = {}) => trackerOf(journey({ sanctions: s }), { today: TODAY, ...extra }).phases[1].steps
  const labels = (list) => list.map((x) => x.label)

  it('sit between the Sanction Approval and the Sanction Memo, once each, whatever the number of sanctions', () => {
    const list = steps([approved({ pledge: pledge() })])
    expect(labels(list)).toEqual(['Sanction Approval', 'Security Pledge Initiated', 'Security Pledged', 'Sanction Memo Issued', 'Facility Active'])
    expect(labels(steps([approved({ pledge: pledge() }), approved({ id: '1000-12', requestNo: '12', sanctionNo: '100412', pledge: pledge() })]))).toHaveLength(5)
  })

  it('initiated in LAS: Initiated is done with its actual date, Pledged is still current (waiting), never done', () => {
    const [, init, done] = steps([approved({ pledge: pledge({ state: 'initiated', initiatedOn: '2026-10-07' }) })])
    expect(init).toMatchObject({ state: 'done', date: '2026-10-07' })
    expect(done).toMatchObject({ state: 'current', note: 'Waiting for the Pledge to Be Completed.' })
    expect(done.date).toBe('')
  })

  it('pledged in LAS: both done, the dates are the actual ones, and the ISIN of a single sanction is named', () => {
    const [, init, done] = steps([approved({ pledge: pledge({ state: 'pledged', initiatedOn: '2026-10-07', pledgedOn: '2026-10-09', lines: [{ isin: 'INE002A01018', quantity: 500, status: 'Pledged' }] }) })])
    expect(init).toMatchObject({ state: 'done', date: '2026-10-07' })
    expect(done).toMatchObject({ state: 'done', date: '2026-10-09', note: 'Your Securities Are Pledged: INE002A01018.' })
  })

  it('needs attention (an unexpected TPI status, or collateral changed after pledging): current with LAS’s words, never done', () => {
    const [, init, att] = steps([approved({ pledge: pledge({ state: 'attention', initiatedOn: '2026-10-07', message: 'Collateral changed after pledging' }) })])
    expect(init.state).toBe('done')
    expect(att).toMatchObject({ state: 'current', note: 'Needs the Bank’s Attention: Collateral changed after pledging' })
  })

  it('with several sanctions, Pledged is done only when every one is, and says how many are', () => {
    const a = approved({ pledge: pledge({ state: 'pledged', initiatedOn: '2026-10-07', pledgedOn: '2026-10-09' }) })
    const b = approved({ id: '1000-12', requestNo: '12', sanctionNo: '100412', pledge: pledge({ state: 'initiated', initiatedOn: '2026-10-08' }) })
    const [, init, part] = steps([a, b])
    expect(init).toMatchObject({ state: 'done', date: '2026-10-07' })
    expect(part).toMatchObject({ state: 'current', note: '1 of 2 sanctions pledged so far.', date: '2026-10-09' })
    const all = steps([a, { ...b, pledge: pledge({ state: 'pledged', initiatedOn: '2026-10-08', pledgedOn: '2026-10-12' }) }])
    expect(all[2]).toMatchObject({ state: 'done', note: 'All 2 sanctions are pledged.', date: '2026-10-12' })
  })

  it('a sanction not yet sent for pledging: both upcoming; a refused one is left out', () => {
    const list = steps([sanction({ pledge: pledge() })])
    expect([list[1].state, list[2].state]).toEqual(['upcoming', 'upcoming'])
    const refused = steps([sanction({ status: 'not_approved', decidedOn: '2026-10-04', pledge: pledge({ state: 'pledged', pledgedOn: '2026-10-09' }) })])
    expect([refused[1].state, refused[2].state]).toEqual(['upcoming', 'upcoming'])
  })

  it('TPI unreadable is "unknown", never started and never pledged; SAP’s own marker (sent as pledged by LAS) still counts', () => {
    const [, init, done] = steps([approved({ pledge: pledge({ state: 'unknown' }) })])
    expect([init.state, done.state]).toEqual(['unknown', 'unknown'])
    expect(done.note).toBe('The Pledge Status Can’t Be Read Right Now.')
    const marker = steps([approved({ pledge: pledge({ state: 'pledged', pledgedOn: '2026-10-09' }) })])
    expect(marker[2].state).toBe('done')
  })

  it('does not disturb the other phases: the pledge steps are informational and never change which phase is current', () => {
    const phase = (p, over = {}) => trackerOf(journey({ sanctions: [approved({ pledge: p, ...over })] }), { today: TODAY })
    for (const p of [undefined, pledge(), pledge({ state: 'unknown' }), pledge({ state: 'initiated', initiatedOn: '2026-10-07' }), pledge({ state: 'attention', message: 'x' }),
      pledge({ state: 'pledged', initiatedOn: '2026-10-07', pledgedOn: '2026-10-09' })]) {
      const t = phase(p)
      expect([t.phases[1].state, t.current]).toEqual(['done', 'disbursement'])
    }
    // The steps themselves still show the truth: an initiated pledge is current under a done phase, not hidden or promoted.
    expect(phase(pledge({ state: 'initiated', initiatedOn: '2026-10-07' })).phases[1].steps[2].state).toBe('current')
    // And with the sanction still under review, the phase is the review's, exactly as before.
    expect(trackerOf(journey({ sanctions: [sanction({ pledge: pledge({ state: 'initiated', initiatedOn: '2026-10-07' }) })] }), { today: TODAY }).phases[1].state).toBe('current')
  })
})

describe('one application at a time', () => {
  const two = journey({
    sanctions: [approved(), sanction({ id: '1000-12', requestNo: '12', appliedOn: '2026-10-20' })],
    drawdowns: [drawdown({ status: 'disbursed' }), drawdown({ id: '1000-9', sanctionNo: '100499', status: 'requested' })],
    invoices: [{ id: 'a', sanctionNo: '100411' }, { id: 'b', sanctionNo: '100499' }],
  })

  it('keeps only that sanction’s drawdowns and invoices', () => {
    expect(scopeOf(two, '1000-11')).toMatchObject({ sanctions: [{ id: '1000-11' }], drawdowns: [{ id: '1000-5' }], invoices: [{ id: 'a' }] })
    // An application without a Sanction No. has no drawdowns or invoices yet.
    expect(scopeOf(two, '1000-12')).toMatchObject({ drawdowns: [], invoices: [] })
    expect(scopeOf(two, 'nope')).toEqual({ sanctions: [], drawdowns: [], invoices: [] })
  })

  it('matches a sanction to its invoices whether or not SAP padded the number', () => {
    const padded = journey({ sanctions: [approved({ sanctionNo: '0000100411' })], drawdowns: [drawdown()], invoices: [{ id: 'a', sanctionNo: '100411' }] })
    expect(scopeOf(padded, '1000-11')).toMatchObject({ drawdowns: [{ id: '1000-5' }], invoices: [{ id: 'a' }] })
  })

  it('gives each application its own current phase', () => {
    expect(currentPhaseOf(two, '1000-11', TODAY).id).toBe('servicing')
    expect(currentPhaseOf(two, '1000-12', TODAY).id).toBe('origination')
  })
})

describe('sumOf', () => {
  it('adds amounts in one currency only', () => {
    expect(sumOf([{ limit: 1, currency: 'INR' }, { limit: '2' }], 'limit')).toEqual({ amount: 3, currency: 'INR' })
    expect(sumOf([{ limit: 1, currency: 'INR' }, { limit: 2, currency: 'USD' }], 'limit')).toEqual({ amount: null, currency: null })
    expect(sumOf([], 'limit')).toEqual({ amount: 0, currency: 'INR' })
  })
})

// A pending sanction the checker approved waits for the customer's agreement; signing sends the securities to TPI (SAP's T001 dates).
describe('a sanction the checker approved but SAP has not yet made a facility', () => {
  const pending = (over = {}) => sanction({ checkerApprovedOn: '2026-10-20', pledge: { state: 'not_started', initiatedOn: '', pledgedOn: '', lines: [] }, ...over })
  const phase = (s) => trackerOf(journey({ sanctions: [s] }), { today: TODAY }).phases
  const racerAt = (s) => sanctionRacers(journey({ sanctions: [s] }))[0].at

  it('before signing: credit check and approval are done, the agreement is what is next', () => {
    const [origination, sanctionPhase] = phase(pending())
    expect(origination.steps[2]).toMatchObject({ label: 'Credit Assessment', state: 'done' })
    expect(sanctionPhase.steps[0]).toMatchObject({ label: 'Sanction Approval', state: 'done', note: 'Approved by the Checker. Sign Your Agreement to Go On.', date: '2026-10-20' })
    expect(sanctionPhase.steps[1].state).toBe('upcoming')                       // Security Pledge Initiated
    expect(racerAt(pending())).toBe(2)                                          // "Approved"
  })

  it('once signed: the securities are sent for pledging, and the track moves to Pledge sent', () => {
    const signed = pending({ agreementSignedOn: '2026-10-22', pledge: { state: 'initiated', initiatedOn: '2026-10-22', pledgedOn: '', lines: [] } })
    const sanctionPhase = phase(signed)[1]
    expect(sanctionPhase.steps[0].note).toBe('Approved by the Checker. Your Agreement Is Signed.')
    expect(sanctionPhase.steps[1]).toMatchObject({ label: 'Security Pledge Initiated', state: 'done', date: '2026-10-22' })
    expect(sanctionPhase.steps[2]).toMatchObject({ label: 'Security Pledged', state: 'current' })
    expect(racerAt(signed)).toBe(4)                                             // Pledged is the current step
  })

  it('without CheckerApprovedOn it is still with the maker / checker', () => {
    expect(phase(sanction())[1].steps[0]).toMatchObject({ state: 'current', note: 'Waiting for the Checker’s Approval.' })
  })
})

describe('where an application sits on the track', () => {
  const at = (s) => sanctionRacers(journey({ sanctions: [s] }))[0].at
  it('an application with the maker is at Credit check, not Approved', () => {
    expect(at(sanction())).toBe(1)
  })
  it('an approved sanction with its pledge confirmed is at Facility active', () => {
    expect(at(approved({ pledge: { state: 'pledged', initiatedOn: '2026-10-07', pledgedOn: '2026-10-09', lines: [] } }))).toBe(6)
  })
})

describe('drawdowns that arrive with SAP codes', () => {
  const codes = journey({ drawdowns: [
    drawdown({ id: 'a', status: '01' }), drawdown({ id: 'b', status: '02', transactionNo: '80000031' }),
    drawdown({ id: 'c', status: '02', transactionNo: '' }), drawdown({ id: 'd', status: '03' }),
  ] })
  it('are read as requested, disbursed, approved and not approved on the track', async () => {
    const { drawdownRacers, DRAWDOWN_STAGES } = await import('./loanTrack')
    expect(drawdownRacers(codes).map((r) => DRAWDOWN_STAGES[r.at])).toEqual(['Requested', 'Disbursed', 'Approved', 'Requested'])
    expect(drawdownRacers(codes)[3].stopped).toBe(true)
  })
  it('settled is Repaid, in LAS words or through the journey', async () => {
    const { drawdownRacers, DRAWDOWN_STAGES } = await import('./loanTrack')
    expect(DRAWDOWN_STAGES[drawdownRacers(journey({ drawdowns: [drawdown({ status: 'settled' })] }))[0].at]).toBe('Repaid')
  })
})
