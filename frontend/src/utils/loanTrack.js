import { drawdownStatusOf, trackerOf } from './loanTracker'

// The lifecycles drawn as a horizontal track (components/loans/LifecycleTrack.jsx): the stages along the line, and for each
// application, drawdown or invoice group, the stage it has reached (its racer). Built from the same rules as the phase tracker.
export const SANCTION_STAGES = ['Applied', 'Credit check', 'Approved', 'Pledge sent', 'Pledged', 'Memo', 'Facility active']
export const DRAWDOWN_STAGES = ['Requested', 'Approved', 'Disbursed', 'Repaid']
export const INVOICE_STAGES = ['Invoiced', 'Settled']

const SANCTION_STEP = {
  'Loan Application Raised': 0,
  'Credit Assessment': 1,
  'Sanction Approval': 2,
  'Security Pledge Initiated': 3,
  'Security Pledged': 4,
  'Sanction Memo Issued': 5,
  'Facility Active': 6,
}
const APPROVED_ON = ['approved', 'disbursed', 'settled']
const PAID = ['disbursed', 'settled']

const racer = (id, label, title, at, stopped = false) => ({ id, label, title, at, stopped })

// Each application (sanction request): the furthest stage its steps have reached.
export function sanctionRacers(journey) {
  return (journey?.sanctions || []).map((s) => {
    const tracker = trackerOf(journey, { sanctionId: s.id })
    const steps = tracker.phases.filter((p) => p.id === 'origination' || p.id === 'sanction').flatMap((p) => p.steps)
    const onTrack = (x) => SANCTION_STEP[x.label] !== undefined
    const done = steps.filter((x) => x.state === 'done' && onTrack(x))
    const open = steps.filter((x) => ['current', 'stopped'].includes(x.state) && onTrack(x))
    // Where the application is: its first step still in progress (an application with the maker has its credit check under way, and its
    // approval is only waiting behind it, so it is not "Approved"); with nothing in progress, the furthest step done.
    const at = open.length ? Math.min(...open.map((x) => SANCTION_STEP[x.label])) : done.length ? Math.max(...done.map((x) => SANCTION_STEP[x.label])) : 0
    const stopped = steps.some((x) => x.state === 'stopped')
    return racer(s.id, `#${s.requestNo}`, `Request ${s.requestNo}${s.sanctionNo ? ` · Sanction ${s.sanctionNo}` : ''} · ${SANCTION_STAGES[at]}`, at, stopped)
  })
}

// Each drawdown: requested, approved, disbursed, then repaid.
export function drawdownRacers(journey) {
  return (journey?.drawdowns || []).map(drawdownStatusOf).map((d) => {
    const at = d.status === 'settled' ? 3 : PAID.includes(d.status) ? 2 : APPROVED_ON.includes(d.status) ? 1 : 0
    const no = d.drawdownNo || d.transactionNo || d.id
    return racer(d.id, `#${no}`, `Drawdown ${no} · ${DRAWDOWN_STAGES[at]}`, at, d.status === 'not_approved')
  })
}

// Each paid drawdown's dues: invoiced, then settled.
export function invoiceRacers(journey) {
  return (journey?.drawdowns || []).map(drawdownStatusOf).filter((d) => PAID.includes(d.status)).map((d) => {
    const at = d.status === 'settled' ? 1 : 0
    const no = d.drawdownNo || d.transactionNo || d.id
    return racer(d.id, `#${no}`, `Drawdown ${no} · ${INVOICE_STAGES[at]}`, at)
  })
}
