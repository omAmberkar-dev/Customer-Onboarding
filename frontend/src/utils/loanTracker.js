/*
 * The loan tracker on Application & Sanction: LAS's Lifecycle view (its LifecyclePage: four numbered phases, each with an
 * owner and its steps) for one customer, built only from what LAS's customer journey API sends (GET /vendors/me/loans):
 * sanctions (under_review, approved, not_approved), drawdowns (requested, approved, disbursed, settled, not_approved)
 * and posted invoices.
 *
 * A step is shown done only when that data proves it. LAS's own lifecycle has steps the API does not expose (fees,
 * KYC and agreement checks, pledge confirmation, receipts and allocation, closure), so they are not shown as steps
 * here rather than guessed.
 *
 * Step and phase states: done, current, upcoming, stopped (not approved), unknown (could not be read).
 */

const PAID = ['disbursed', 'settled']
const APPROVED_ON = ['approved', 'disbursed', 'settled']

const isoDay = (d) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`
const day = (iso) => (/^\d{4}-\d{2}-\d{2}/.test(iso || '') ? iso.slice(0, 10) : '')
const earliest = (values) => values.map(day).filter(Boolean).sort()[0] || ''
const latest = (values) => values.map(day).filter(Boolean).sort().at(-1) || ''
const plural = (n, one, many = `${one}s`) => `${n} ${n === 1 ? one : many}`

// Amounts added up only when they share one currency; else null (never a sum across currencies).
export function sumOf(items, amountKey) {
  const currencies = new Set(items.map((i) => i.currency || 'INR'))
  if (!items.length) return { amount: 0, currency: 'INR' }
  if (currencies.size !== 1) return { amount: null, currency: null }
  return { amount: items.reduce((s, i) => s + (Number(i[amountKey]) || 0), 0), currency: [...currencies][0] }
}

// A Sanction No. without SAP's leading zeros: LAS sends a sanction's number as SAP holds it, but its invoices' unpadded.
const sanctionKey = (no) => String(no ?? '').trim().replace(/^0+(?=\d)/, '')
export const sameSanction = (a, b) => Boolean(sanctionKey(a)) && sanctionKey(a) === sanctionKey(b)

// The part of the journey one application covers: the sanction, its drawdowns and their invoices (by Sanction No.).
// A sanction's status as the tracker reads it. LAS's own words ('approved', 'under_review', 'not_approved') pass through; the SAP
// codes a sanction can still arrive with (02 approved, 01 pending, 03 rejected, 04 returned for correction) are read the same way.
const SANCTION_STATUS = { '02': 'approved', approved: 'approved', '01': 'under_review', under_review: 'under_review', '04': 'under_review', '03': 'not_approved', not_approved: 'not_approved' }
export const sanctionStatusOf = (s) => ({ ...s, status: SANCTION_STATUS[String(s.status)] ?? s.status })

// A drawdown's status as the tracker reads it. LAS's own words pass through; the SAP codes it can still arrive with are read the same way:
// 01 pending is requested, 03 rejected is not_approved, 02 approved is disbursed once it has a disbursement number (transactionNo), else approved.
export const drawdownStatusOf = (d) => {
  const code = String(d.status)
  const status = code === '01' ? 'requested' : code === '03' ? 'not_approved' : code === '02' ? (d.transactionNo ? 'disbursed' : 'approved') : d.status
  return status === d.status ? d : { ...d, status }
}

export function scopeOf(journey, sanctionId) {
  const sanctions = (journey.sanctions || []).map(sanctionStatusOf)
  const allDrawdowns = (journey.drawdowns || []).map(drawdownStatusOf)
  if (!sanctionId || sanctionId === 'all') return { sanctions, drawdowns: allDrawdowns, invoices: journey.invoices }
  const s = sanctions.find((x) => x.id === sanctionId)
  if (!s) return { sanctions: [], drawdowns: [], invoices: [] }
  const mine = (x) => sameSanction(s.sanctionNo, x.sanctionNo)
  return { sanctions: [s], drawdowns: allDrawdowns.filter(mine), invoices: journey.invoices.filter(mine) }
}

const step = (label, state, note = '', date = '') => ({ label, state, note, date })

// A step marked `optional` is shown but does not hold its phase open: the security pledge steps of a sanction with nothing to track (no pledge
// in TPI for an older sanction) or whose status cannot be read now, so the Sanction phase and the phases after it are never disturbed by them.
function phaseState(all) {
  const steps = all.some((s) => !s.optional) ? all.filter((s) => !s.optional) : all
  if (steps.every((s) => s.state === 'done')) return 'done'
  if (steps.some((s) => s.state === 'stopped')) return 'stopped'
  if (steps.some((s) => s.state === 'current' || s.state === 'unknown') || steps.some((s) => s.state === 'done')) return 'current'
  return 'upcoming'
}

export const PHASE_IDS = ['origination', 'sanction', 'disbursement', 'servicing']

// The two security pledge milestones of the Sanction phase (2026-11-23), before the Sanction Memo (the memo follows the pledge, human 2026-11-26): Security Pledge Initiated and Security Pledged. Each
// sanction carries a `pledge` block that LAS worked out from TPI's records with its own pledging logic (LAS customer-pledge.mjs: not_started,
// initiated, pledged, attention, unknown, with the actual dates). Nothing here is guessed: Security Pledged is done only when LAS says every
// sanction in view is pledged, and a pledge that is only initiated, needs attention or cannot be read is never shown as done.
//
// They are informational (`optional`): they show where the pledge stands but never decide which phase is current. LAS approves a sanction only
// once TPI shows its collateral pledged, so an approved sanction is past its pledge, and a status that lingers in TPI (an addition, a line not
// yet matched) must not pull "You are here" back from Disbursement or Servicing, nor change any other phase.
function pledgeSteps(sanctions) {
  const live = sanctions.filter((s) => s.status !== 'not_approved')
  const initiated = 'Security Pledge Initiated'
  const pledgedLabel = 'Security Pledged'
  if (!live.length) return [step(initiated, 'upcoming'), step(pledgedLabel, 'upcoming')].map((x) => ({ ...x, optional: true }))
  const blocks = live.map((s) => s.pledge || null)
  // No block at all is an older LAS that sends no pledge status: nothing is claimed (not "can't be read").
  const stateOf = (b) => (b ? b.state || 'unknown' : 'absent')
  const n = live.length
  const started = blocks.filter((b) => ['initiated', 'pledged', 'attention'].includes(stateOf(b)))
  const pledged = blocks.filter((b) => stateOf(b) === 'pledged')
  const attention = blocks.filter((b) => stateOf(b) === 'attention')
  const unreadable = blocks.filter((b) => stateOf(b) === 'unknown').length
  const isins = pledged.length === 1 && n === 1 ? [...new Set((pledged[0].lines || []).map((l) => l.isin).filter(Boolean))] : []

  const first = started.length === n
    ? step(initiated, 'done', n === 1 ? 'Your Securities Were Sent for Pledging.' : `Sent for pledging for all ${n} sanctions.`, earliest(started.map((b) => b.initiatedOn)))
    : started.length ? step(initiated, 'current', `${started.length} of ${n} sanctions sent for pledging.`, earliest(started.map((b) => b.initiatedOn)))
      : unreadable === n ? step(initiated, 'unknown', 'The Pledge Status Can’t Be Read Right Now.') : step(initiated, 'upcoming')

  const second = pledged.length === n
    ? step(pledgedLabel, 'done', n === 1 ? `Your Securities Are Pledged${isins.length && isins.length <= 3 ? `: ${isins.join(', ')}.` : '.'}` : `All ${n} sanctions are pledged.`, latest(pledged.map((b) => b.pledgedOn)))
    : attention.length ? step(pledgedLabel, 'current', `Needs the Bank’s Attention: ${attention[0].message || 'The pledge is being checked.'}`)
      : started.length ? step(pledgedLabel, 'current', pledged.length ? `${pledged.length} of ${n} sanctions pledged so far.` : 'Waiting for the Pledge to Be Completed.', latest(pledged.map((b) => b.pledgedOn)))
        : unreadable === n ? step(pledgedLabel, 'unknown', 'The Pledge Status Can’t Be Read Right Now.') : step(pledgedLabel, 'upcoming')
  return [first, second].map((x) => ({ ...x, optional: true }))
}

export function trackerOf(journey, { sanctionId = 'all', today = new Date() } = {}) {
  const now = isoDay(today)
  const { sanctions, drawdowns, invoices } = scopeOf(journey, sanctionId)
  const one = sanctions.length === 1 ? sanctions[0] : null
  const approved = sanctions.filter((s) => s.status === 'approved')
  const reviewing = sanctions.filter((s) => s.status === 'under_review')
  // A pending sanction the checker has approved (CheckerApprovedOn): its credit check is over and it waits for the customer's agreement, then
  // the pledge, before SAP creates the facility (Status 02). Without that date the sanction is simply with the maker / checker.
  const checkerOk = sanctions.filter((s) => s.status === 'under_review' && s.checkerApprovedOn)
  const decided = sanctions.filter((s) => s.status !== 'under_review' || s.checkerApprovedOn)
  const allRefused = sanctions.length > 0 && sanctions.every((s) => s.status === 'not_approved')
  const dApproved = drawdowns.filter((d) => APPROVED_ON.includes(d.status))
  const dRequested = drawdowns.filter((d) => d.status === 'requested')
  const dPaid = drawdowns.filter((d) => PAID.includes(d.status))
  const dSettled = drawdowns.filter((d) => d.status === 'settled')
  const dRefusedAll = drawdowns.length > 0 && drawdowns.every((d) => d.status === 'not_approved')
  const live = approved.filter((s) => (!day(s.startDate) || day(s.startDate) <= now) && (!day(s.endDate) || now <= day(s.endDate)))
  const disbursed = sumOf(dPaid, 'amount')

  const origination = [
    step('Customer Onboarding & KYC', 'done', 'Your Customer Account Is Approved.'),
    sanctions.length
      ? step('Loan Application Raised', 'done', one ? `Sanction Request No. ${one.requestNo}` : `${plural(sanctions.length, 'application')} raised`, earliest(sanctions.map((s) => s.appliedOn)))
      : step('Loan Application Raised', 'current', 'Your Relationship Manager Raises It for You.'),
    decided.length
      ? step('Credit Assessment', 'done', 'Assessment Completed.', latest(decided.map((s) => s.decidedOn)))
      : reviewing.length ? step('Credit Assessment', 'current', 'Your Application Is With the Credit Team.') : step('Credit Assessment', 'upcoming'),
  ]

  const facility = (() => {
    if (!approved.length) return step('Facility Active', 'upcoming')
    if (live.length) return step('Facility Active', 'done', `Valid until ${latest(live.map((s) => s.endDate)) || '—'}`, earliest(live.map((s) => s.startDate)))
    const starts = earliest(approved.map((s) => s.startDate).filter((d) => day(d) > now))
    if (starts) return step('Facility Active', 'current', `Starts ${starts}`)
    return step('Facility Active', 'done', `Validity ended ${latest(approved.map((s) => s.endDate))}`)
  })()
  const sanction = [
    approved.length
      ? step('Sanction Approval', 'done', one ? `Sanction No. ${one.sanctionNo}` : plural(approved.length, 'sanction approved', 'sanctions approved'), latest(approved.map((s) => s.decidedOn)))
      : allRefused ? step('Sanction Approval', 'stopped', 'Your Application Was Not Approved.', latest(decided.map((s) => s.decidedOn)))
        : checkerOk.length ? step('Sanction Approval', 'done', checkerOk.every((s) => s.agreementSignedOn) ? 'Approved by the Checker. Your Agreement Is Signed.' : 'Approved by the Checker. Sign Your Agreement to Go On.', latest(checkerOk.map((s) => s.checkerApprovedOn)))
        : reviewing.length ? step('Sanction Approval', 'current', 'Waiting for the Checker’s Approval.') : step('Sanction Approval', 'upcoming'),
    ...pledgeSteps(sanctions),
    approved.some((s) => s.hasDocument) ? step('Sanction Memo Issued', 'done', 'Download It From Your Sanction Below.') : step('Sanction Memo Issued', 'upcoming'),
    facility,
  ]

  const disbursement = [
    drawdowns.length
      ? step('Drawdown Requested', 'done', plural(drawdowns.length, 'drawdown request'), earliest(drawdowns.map((d) => d.requestedOn)))
      : approved.length ? step('Drawdown Requested', 'current', 'You Can Now Request a Drawdown Against Your Sanction.') : step('Drawdown Requested', 'upcoming'),
    dApproved.length
      ? step('Approval & loan deal', 'done', dApproved.length === 1 && dApproved[0].drawdownNo ? `Drawdown No. ${dApproved[0].drawdownNo}` : plural(dApproved.length, 'drawdown approved', 'drawdowns approved'))
      : dRefusedAll ? step('Approval & Loan Deal', 'stopped', 'Your Drawdown Request Was Not Approved.')
        : dRequested.length ? step('Approval & Loan Deal', 'current', 'Waiting for the Checker’s Approval.') : step('Approval & Loan Deal', 'upcoming'),
    dPaid.length
      // The amount paid out (the UI formats it), or a count when the drawdowns are in several currencies.
      ? { ...step('Amount disbursed', 'done', disbursed.amount === null ? plural(dPaid.length, 'drawdown paid out') : ''), amount: disbursed.amount === null ? null : disbursed }
      : dApproved.length ? step('Amount Disbursed', 'current', 'The Amount Is Being Paid Out to You.') : step('Amount Disbursed', 'upcoming'),
  ]

  const invoicesKnown = journey.invoicesAvailable !== false
  const servicing = [
    !invoicesKnown ? step('Dues Invoiced', 'unknown', 'Your Invoices Can’t Be Shown Right Now.')
      : invoices.length ? step('Dues Invoiced', 'done', plural(invoices.length, 'invoice') + ' issued', latest(invoices.map((i) => i.dueDate)))
        : dPaid.length ? step('Dues Invoiced', 'current', 'Invoices Appear as Your Dues Are Raised.') : step('Dues Invoiced', 'upcoming'),
    dPaid.length && dSettled.length === dPaid.length
      ? step('Repaid & Settled', 'done', plural(dSettled.length, 'drawdown settled', 'drawdowns settled'))
      : dPaid.length ? step('Repaid & settled', 'current', `Repay by ${latest(dPaid.filter((d) => d.status !== 'settled').map((d) => d.endDate)) || 'the drawdown end date'}`) : step('Repaid & settled', 'upcoming'),
  ]

  const phases = [
    { id: 'origination', title: 'Origination', description: 'Your Account and Your Loan Application.', owner: 'You & Your Relationship Manager', steps: origination },
    { id: 'sanction', title: 'Sanction', description: 'Approval of Your Limit and Your Sanction Memo.', owner: 'Bank’s Credit Team (Maker & Checker)', steps: sanction },
    { id: 'disbursement', title: 'Disbursement', description: 'Drawing Funds Against Your Sanction.', owner: 'You Request; the Bank Approves and Pays Out', steps: disbursement },
    { id: 'servicing', title: 'Servicing & Closure', description: 'Your Dues, Invoices and Repayment.', owner: 'Bank Operations', steps: servicing },
  ].map((p) => ({ ...p, state: phaseState(p.steps) }))

  const currentIndex = phases.findIndex((p) => p.state !== 'done')
  return {
    phases,
    current: phases[currentIndex === -1 ? phases.length - 1 : currentIndex].id,
    totals: {
      applications: sanctions.length,
      activeFacilities: live.length,
      sanctionedLimit: sumOf(approved, 'limit'),
      disbursed,
    },
  }
}

// One application's current phase, for the register: the first phase not done, by the same rules.
export const currentPhaseOf = (journey, sanctionId, today) => {
  const t = trackerOf(journey, { sanctionId, today })
  return t.phases.find((p) => p.id === t.current)
}
