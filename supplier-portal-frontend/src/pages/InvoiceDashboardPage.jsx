import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { FilePenLine } from 'lucide-react'
import { getMyAgreements } from '../api/vendorApi'
import AppShell from '../components/layout/AppShell'
import PageContainer from '../components/layout/PageContainer'
import LasInvoices from '../components/invoices/LasInvoices'

// Invoice Management: the invoices LAS's maker and checker issued to this customer (interest, repayments and charges), with
// SAP's invoice number, amount, due date, payment status and the PDF to view or download. They are LAS's own records and appear
// here as soon as LAS issues them (LasInvoices.jsx).
//
// The supplier-portal days' own-invoice upload and Invoice Inbox (OCR of PDFs the customer uploads, components/invoices/
// InvoiceUploader, InvoiceList, hooks/useInvoiceUploads, backend invoices.py) are not shown here any more (human, 2026-11-19: a
// loan customer does not upload invoices). The components, hooks and backend routes are kept, just no longer shown, in case they are wanted again.
export default function InvoiceDashboardPage() {
  const [renewalReady, setRenewalReady] = useState(false)

  // A renewed agreement waiting for the vendor's signature gets a thin banner; failing to check just hides it.
  useEffect(() => {
    let ignore = false
    getMyAgreements().then((list) => { if (!ignore) setRenewalReady(list.some((item) => item.can_sign && item.status === 'sent')) }).catch(() => {})
    return () => { ignore = true }
  }, [])

  return (
    <AppShell breadcrumb="Invoice Management">
      <PageContainer wide className="vendor-workspace h-full">
        <div className="mx-auto flex h-full max-w-[1820px] min-h-0 flex-col gap-3 overflow-y-auto px-1 pb-3 sm:px-2">
          {renewalReady && (
            <Link to="/agreements" className="flex shrink-0 items-center gap-2 rounded-lg border border-[#b7d4f5] bg-[#e8f1fc] px-3 py-2 text-xs font-semibold text-[#0f56c7] transition hover:bg-[#d3e7fa]/60">
              <FilePenLine size={15} className="shrink-0" />
              <span>A renewed agreement is waiting for your signature. <span className="font-bold underline">Review and Sign</span></span>
            </Link>
          )}
          <div className="shrink-0"><LasInvoices /></div>
        </div>
      </PageContainer>
    </AppShell>
  )
}
