import RecordDialog from './RecordDialog'
import { Details } from './lasDetails'
import Button from '../common/Button'
import { formatLoanDate, formatMoney } from '../../utils/loans'
import { formatServerDate } from '../../utils/serverTime'
import { drawdownProductLabel } from '../../utils/productType'
import { sourceText, statusOf } from '../../utils/drawdowns'

// One drawdown request as the customer passed it (Details), and what has happened to it since (History: LAS's dated steps for it).
// The sections sit in the record-body grid, two to a row, so the headings of a row start on one line.
export default function DrawdownDetailsDialog({ drawdown: d, journeyDrawdown, initialTab = 'details', onClose }) {
  const status = statusOf(d)
  const currency = d.currency || 'INR'
  const remark = d.returnRemark || (status.code === '03' ? d.decisionRemark : '')
  return (
    <RecordDialog
      title={`Drawdown request ${d.id}`}
      subtitle={status.text}
      initialTab={initialTab}
      history={journeyDrawdown?.stageHistory || []}
      onClose={onClose}
      footer={<Button variant="secondary" onClick={onClose}>Close</Button>}
    >
      <div className="record-body">
        <Details title="Drawdown" entries={[
          ['Request No.', d.id],
          ['Sanction No.', d.sanctionNo || d.sanctionId],
          ['Product type', drawdownProductLabel(d)],
          ['Amount requested', d.amount != null ? formatMoney(d.amount, currency) : ''],
          ['Submitted on', d.submittedAt ? formatServerDate(d.submittedAt) : ''],
          ['Raised by', sourceText(d)],
          ['Round', Number(d.round) > 1 ? String(d.round) : ''],
        ]} />
        <Details title="Period" entries={[
          ['Start date', formatLoanDate(d.startDate)],
          ['End date', formatLoanDate(d.endDate)],
        ]} />
        <Details title="LAS record" entries={[
          ['Transaction No.', d.transactionNo],
          ['Status', status.text],
          ['Remark', remark],
        ]} />
      </div>
    </RecordDialog>
  )
}
