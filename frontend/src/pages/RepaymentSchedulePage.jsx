import { useEffect, useState } from 'react'
import AppShell from '../components/layout/AppShell'
import PageContainer from '../components/layout/PageContainer'
import CashflowTable from '../components/finance/CashflowTable'
import { getMyCashflows } from '../api/cashflows'

// Cashflows: each drawdown's cashflow as LAS's Cashflow table shows it (read from SAP each time). The page holds only that table.
export default function RepaymentSchedulePage() {
  const [cashflows, setCashflows] = useState(null)
  const [cashLoading, setCashLoading] = useState(false)
  const [readAt, setReadAt] = useState('')
  const loadCashflows = () => {
    setCashLoading(true)
    getMyCashflows()
      .then((body) => { setCashflows(body); setReadAt(new Date().toLocaleTimeString('en-IN', { hour: 'numeric', minute: '2-digit' })) })
      .catch(() => setCashflows({ lines: [], drawdowns: [], totals: {}, unavailable: [], error: true }))
      .finally(() => setCashLoading(false))
  }
  useEffect(() => { loadCashflows() }, [])
  return (
    <AppShell breadcrumb="Cashflows">
      <PageContainer className="grid gap-3 pb-4">
        <CashflowTable data={cashflows} onRefresh={loadCashflows} loading={cashLoading} readAt={readAt} />
      </PageContainer>
    </AppShell>
  )
}
