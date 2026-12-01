import { useEffect, useState } from 'react'
import { useForm } from 'react-hook-form'
import { Landmark, Wallet } from 'lucide-react'
// import { Lock, ShieldCheck } from 'lucide-react' // for the floating cards below, if they come back
import BankDetails from '../vendor-request/BankDetails'
import { SanctionCard } from '../loans/LoanCards'
import { DataTable, KpiCard, Panel } from '../finance/FinanceUi'
import StatusBadge from '../common/StatusBadge'
import { formatMoney } from '../../utils/loans'

// The sign-in page's product preview: cutouts of the screens the customer really uses (the dashboard's figures and drawdowns, the
// application form, the sanction and drawdown cards), drawn by the app's own components with made-up sample figures, so it can never
// drift from the product. The window is cropped (overflow hidden, fading out at the bottom), inert (nothing in it can be clicked or
// focused) and hidden from assistive tech; it moves to the next screen every few seconds unless the visitor prefers reduced motion.
const SCREENS = ['Dashboard', 'Application', 'Sanctions']
const ROTATE_MS = 7000
const NOOP = () => {}

const SANCTION = {
  id: 'preview-sanction', product: 'LAS', sanctionNo: 'SN-1042', requestNo: 'SN-1042', status: 'approved', statusLabel: 'Approved', currency: 'INR',
  limit: 50000000, appliedOn: '2026-10-12', startDate: '2026-11-01', endDate: '2027-10-31', decidedOn: '2026-10-28', hasDocument: true, fees: [], feesAvailable: true, collateral: [],
}
const DRAWDOWN_ROWS = [
  { id: 1, no: 'DD-2087', amount: 12500000, due: '5 May 2027', status: 'Disbursed', tone: 'success' },
  { id: 2, no: 'DD-2061', amount: 7500000, due: '18 Mar 2027', status: 'Disbursed', tone: 'success' },
  { id: 3, no: 'DD-2118', amount: 2500000, due: '—', status: 'Under review', tone: 'review' },
]
const DRAWDOWN_COLUMNS = [
  { key: 'no', label: 'Drawdown', render: (row) => <b className="text-navy-900">{row.no}</b> },
  { key: 'amount', label: 'Amount', align: 'right', render: (row) => formatMoney(row.amount, 'INR') },
  { key: 'due', label: 'Repay By' },
  { key: 'status', label: 'Status', render: (row) => <StatusBadge tone={row.tone}>{row.status}</StatusBadge> },
]
const BANK_SAMPLE = { accountHolderName: 'Sample Traders Pvt Ltd', bankName: 'Sample Bank', ifsc: 'SAMP0000001', accountNumber: '000000000000', confirmAccountNumber: '000000000000', branchName: 'Main Branch' }

function Dashboard() {
  return (
    <>
      <div className="grid grid-cols-2 gap-2">
        <KpiCard label="Sanctioned Limit" value={formatMoney(50000000, 'INR')} caption="1 active sanction" icon={Landmark} />
        <KpiCard label="Available Limit" value={formatMoney(30000000, 'INR')} caption="Ready to draw" icon={Wallet} tone="navy" />
      </div>
      <Panel title="Drawdowns" subtitle="Your drawdowns under SN-1042.">
        <DataTable columns={DRAWDOWN_COLUMNS} rows={DRAWDOWN_ROWS} initialSort={{ key: 'no', dir: 'desc' }} minWidth={0} />
      </Panel>
    </>
  )
}

function Application() {
  const { register, watch, formState: { errors } } = useForm({ defaultValues: BANK_SAMPLE })
  return <BankDetails register={register} errors={errors} watch={watch} />
}

function Sanctions() {
  return (
    <>
      {/* One whole card, not two cut in half: the screen's heading, then the sanction as the app shows it. */}
      <div>
        <h2 className="text-sm font-bold text-navy-950">Your Sanctions</h2>
        <p className="mt-0.5 text-[12px] text-[#64778c]">Limits approved for you, with their memo to view or download.</p>
      </div>
      <SanctionCard sanction={SANCTION} onView={NOOP} />
    </>
  )
}

const BODIES = [Dashboard, Application, Sanctions]

export default function LoginPreview() {
  const [screen, setScreen] = useState(0)
  useEffect(() => {
    if (window.matchMedia?.('(prefers-reduced-motion: reduce)').matches) return undefined
    const timer = setInterval(() => setScreen((current) => (current + 1) % SCREENS.length), ROTATE_MS)
    return () => clearInterval(timer)
  }, [])
  const Body = BODIES[screen]

  return (
    <div className="vendor-login__shot" aria-hidden="true" inert>
      <div className="vendor-login__preview-bar">
        <span /><span /><span />
        <em>customer central / {SCREENS[screen].toLowerCase()}</em>
      </div>
      <div className="vendor-login__preview-body">
        <aside>
          {SCREENS.map((name, index) => <b key={name} className={index === screen ? 'is-active' : undefined}>{name}</b>)}
        </aside>
        <div className="vendor-login__screen"><div key={screen} className="vendor-login__screen-page"><Body /></div></div>
      </div>
      {/* The floating cards, commented out (human, 2026-11-30); restore them with the Lock and ShieldCheck import above:
      <div className="vendor-login__float vendor-login__float--top"><ShieldCheck size={15} /> <span><strong>Secure login</strong><small>Encrypted session</small></span></div>
      <div className="vendor-login__float vendor-login__float--bottom"><Lock size={15} /> <span><strong>Protected data</strong><small>Your details stay private</small></span></div>
      */}
    </div>
  )
}
