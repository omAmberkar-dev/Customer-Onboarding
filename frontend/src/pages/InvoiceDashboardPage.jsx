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
  return (
    <AppShell breadcrumb="Invoice Management">
      <PageContainer wide className="vendor-workspace h-full">
        <div className="mx-auto flex h-full max-w-[1820px] min-h-0 flex-col gap-3 overflow-y-auto px-1 pb-3 sm:px-2">
          <div className="shrink-0"><LasInvoices /></div>
        </div>
      </PageContainer>
    </AppShell>
  )
}
