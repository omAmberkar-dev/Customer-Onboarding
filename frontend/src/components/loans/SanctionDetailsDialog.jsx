import { useCallback, useEffect, useState } from 'react'
import { RefreshCw } from 'lucide-react'
import RecordDialog from './RecordDialog'
import Button from '../common/Button'
import { Bone, SkeletonRegion } from '../common/Skeleton'
import { CollateralTable } from './Collateral'
import FeesCharges from './FeesCharges'
import PushbackCorrection, { PushbackNotice } from './PushbackCorrection'
import { Details, Section, Strip } from './lasDetails'
import { getLoanApplicationHistory, getMyLoanApplications, getMyLoans } from '../../api/vendorApi'
import { formatLoanDate, formatMoney, formatRate } from '../../utils/loans'
import { applicationNo, statusOf, isReturnedToCustomer } from '../../utils/loanApplications'
import { sanctionProductLabel } from '../../utils/productType'
import { formatServerDate } from '../../utils/serverTime'
import { useFinance } from '../../utils/finance'
import { matchRecord } from '../../utils/sanctionRecord'

// The sanction's details as a pop-up, in LAS's own record pop-up layout (summary strip, titled sections; LAS src/modals/details). Opened from a
// Facility (Sanction) Number or an Application Number, it loads that record from LAS (the customer's loan applications, their journey and their
// facility figures) and matches it by number, so it always shows the one clicked. It is read-only: what LAS holds is LAS's. The one thing the
// customer can fill in here is an application LAS returned for correction (Pushback to Customer): the existing correction form opens in the
// pop-up, with only the fields in LAS's Required Changes editable, and it goes back to LAS as the same application.
const day = (value) => (value ? formatServerDate(value, { day: 'numeric', month: 'short', year: 'numeric' }) : '')

export default function SanctionDetailsDialog({ applicationId = '', sanctionNo = '', initialTab = 'details', onClose, onResubmitted }) {
  const [state, setState] = useState({ loading: true, error: '', applications: [], sanctions: [] })
  const [correcting, setCorrecting] = useState(false)
  const finance = useFinance()

  const load = useCallback(() => {
    setState((s) => ({ ...s, loading: true, error: '' }))
    Promise.all([getMyLoanApplications().catch(() => ({ applications: [] })), getMyLoans()])
      .then(([apps, journey]) => setState({ loading: false, error: '', applications: apps?.applications || [], sanctions: journey?.sanctions || [] }))
      .catch((err) => setState({ loading: false, error: err?.message || 'Your sanction details can’t be loaded right now. Please try again.', applications: [], sanctions: [] }))
  }, [])
  useEffect(() => { load() }, [load])

  const { app, sanction, facility } = matchRecord({ ...state, facilities: finance.data?.facilities || [] }, { applicationId, sanctionNo })

  // The application's own steps, from SAP's history (loan_applications.py application_history). A sanction opened from Loans & Drawdown
  // carries its sanction id, so the matched application's id is the one asked for.
  const historyId = app?.id || applicationId
  const [steps, setSteps] = useState([])
  useEffect(() => {
    if (!historyId) return undefined
    let live = true
    getLoanApplicationHistory(historyId)
      .then((body) => { if (live) setSteps(body?.steps || []) })
      .catch(() => { if (live) setSteps([]) })
    return () => { live = false }
  }, [historyId])

  const no = sanction?.sanctionNo || app?.sanctionNo || sanctionNo
  const title = no ? `Sanction ${no}` : `Application ${applicationNo(app?.id || applicationId)}`
  const status = app ? statusOf(app).text : sanction?.statusLabel || ''
  const currency = sanction?.currency || app?.currency || 'INR'
  const returned = Boolean(app) && isReturnedToCustomer(app)
  const limit = sanction?.limit ?? app?.requestedAmount
  const collateral = sanction?.collateral?.length ? sanction.collateral : app?.lasCollateral
  const found = Boolean(app || sanction)

  const finish = () => { setCorrecting(false); onResubmitted?.(); onClose() }

  return (
    <RecordDialog
      title={title}
      subtitle={status || 'Sanction details'}
      initialTab={initialTab}
      history={found ? (steps.length ? steps : (sanction?.stageHistory || [])) : undefined}
      onClose={onClose}
      footer={<>
        <Button variant="secondary" onClick={onClose}>Close</Button>
        <div className="button-row">
          {returned && !correcting && <Button onClick={() => setCorrecting(true)}>Correct and Resubmit</Button>}
        </div>
      </>}
    >
        {state.loading && !found ? (
          <SkeletonRegion label="Loading the sanction details…" className="grid gap-3"><Bone className="h-12 w-full" /><Bone className="h-28 w-full" /><Bone className="h-20 w-full" /></SkeletonRegion>
        ) : state.error && !found ? (
          <div className="grid gap-2" role="alert"><p className="text-sm font-semibold text-red-700">{state.error}</p>
            <div><Button variant="secondary" className="min-h-8! px-3! py-1! text-[12.5px]!" onClick={load}><RefreshCw size={14} /> Try again</Button></div></div>
        ) : !found ? (
          <p className="text-sm text-slate-600" role="status">We couldn’t find the details of {no ? `sanction ${no}` : `application ${applicationId}`}. It may have been replaced or closed. Please close this and refresh the page.</p>
        ) : (
          <div className="record-body">
            {/* LAS's summary strip: the headline figure, then the facility, application and product. */}
            <Strip entries={[
              [sanction ? 'Sanctioned limit' : 'Amount applied for', formatMoney(limit, currency), 'lead'],
              ['Facility No.', sanction?.sanctionNo],
              ['Application No.', applicationNo(app?.id || sanction?.requestNo)],
              ['Product', sanctionProductLabel(app?.loanType ?? sanction?.product)],
            ]} />
            {returned && (
              <Section title="Returned for correction">
                <PushbackNotice app={app} onCorrect={() => setCorrecting(true)} />
                {correcting && <PushbackCorrection app={app} onClose={() => setCorrecting(false)} onResubmitted={finish} />}
              </Section>
            )}
            {!returned && app && pushbackResubmitted(app) && <PushbackNotice app={app} />}
            {/* LAS's Sanction details beside Loan details: the application and the sanction side by side, one column on a narrow screen. */}
            <div className="pr-pair">
            <Details title="Application details" entries={[
              ['Application No.', applicationNo(app?.id || sanction?.requestNo)],
              ['Loan type', sanctionProductLabel(app?.loanType ?? sanction?.product)],
              ['Amount applied for', app?.requestedAmount != null ? formatMoney(app.requestedAmount, currency) : ''],
              ['Tenure', app?.tenureMonths ? `${app.tenureMonths} month${Number(app.tenureMonths) === 1 ? '' : 's'}` : ''],
              ['Start date', formatLoanDate(app?.startDate || sanction?.startDate) !== '—' ? formatLoanDate(app?.startDate || sanction?.startDate) : ''],
              ['End date', formatLoanDate(app?.endDate || sanction?.endDate) !== '—' ? formatLoanDate(app?.endDate || sanction?.endDate) : ''],
              ['Submitted on', day(app?.submittedAt)],
              ['Penal interest', app?.penalInterest != null ? formatRate(app.penalInterest) : ''],
              ['Purpose', app?.purpose],
              ['Remarks', app?.remarks],
              ...(app?.status === '03' && app.decisionRemark ? [['Reason for rejection', app.decisionRemark]] : []),
            ]} />
            {sanction && (
              <Details title="Sanction" entries={[
                ['Sanction No.', sanction.sanctionNo],
                ['Product', sanctionProductLabel(sanction.product)],
                ['Limit', limit != null && limit !== '' ? formatMoney(limit, currency) : ''],
                ['Valid from', sanction.startDate ? formatLoanDate(sanction.startDate) : ''],
                ['Valid until', sanction.endDate ? formatLoanDate(sanction.endDate) : ''],
                ['Applied on', sanction.appliedOn ? formatLoanDate(sanction.appliedOn) : ''],
                [sanction.status === 'approved' ? 'Approved on' : 'Decided on', sanction.status !== 'under_review' && sanction.decidedOn ? formatLoanDate(sanction.decidedOn) : ''],
              ]} />
            )}
            </div>
            {facility && (
              <Details title="Facility" entries={[
                ['Sanctioned', formatMoney(facility.sanctionedAmount, facility.currency)],
                ['Utilised', formatMoney(facility.utilised, facility.currency)],
                ['Outstanding', facility.outstandingPrincipal === null ? '' : formatMoney(facility.outstandingPrincipal, facility.currency)],
                ['Available', formatMoney(facility.available, facility.currency)],
              ]} />
            )}
            <CollateralTable items={collateral} label="Collateral" note={app?.lasCollateral?.length ? 'Set by LAS' : ''} />
            <FeesCharges fees={sanction?.fees} available={sanction?.feesAvailable !== false} />
          </div>
        )}
    </RecordDialog>
  )
}

const pushbackResubmitted = (app) => app.pushback?.status === 'Resubmitted by Customer'
