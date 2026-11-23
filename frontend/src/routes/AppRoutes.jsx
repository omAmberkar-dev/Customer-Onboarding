import { Route, Routes } from 'react-router-dom'
import LoginPage from '../pages/LoginPage'
import InvoiceDashboardPage from '../pages/InvoiceDashboardPage'
import UpdateRequestsPage from '../pages/UpdateRequestsPage'
import VendorRequestPage from '../pages/VendorRequestPage'
import ApplicationStatusPage from '../pages/ApplicationStatusPage'
import AgreementSigningPage from '../pages/AgreementSigningPage'
import AgreementsPage from '../pages/AgreementsPage'
import MyLoansPage from '../pages/MyLoansPage'
import NotificationCenterPage from '../pages/NotificationCenterPage'
import CashflowPage from '../pages/CashflowPage'
import LoansDrawdownPage from '../pages/LoansDrawdownPage'
import RepaymentSchedulePage from '../pages/RepaymentSchedulePage'
import PaymentsPage from '../pages/PaymentsPage'
import RefundsPage from '../pages/RefundsPage'
import LoanClosurePage from '../pages/LoanClosurePage'
import HomePage from '../pages/HomePage'
import SupportPage from '../pages/SupportPage'
import NotFoundPage from '../pages/NotFoundPage'
import DocumentsPage from '../pages/DocumentsPage'
import ProtectedRoute from '../components/layout/ProtectedRoute'
import { AuthProvider } from '../context/AuthContext'
import { AGREEMENT_STAGES, FORM_STAGES, STAGES, WAITING_STAGES } from '../utils/stages'

export default function AppRoutes() {
  return (
    <AuthProvider>
      <Routes>
        <Route path="/" element={<LoginPage />} />
        <Route path="/home" element={<ProtectedRoute stages={[STAGES.active]}><HomePage /></ProtectedRoute>} />
        {/* Also while the agreement awaits the signature: its "Contact Support" link opens here with the reference filled in. */}
        <Route path="/support" element={<ProtectedRoute stages={[STAGES.active, STAGES.agreement]}><SupportPage /></ProtectedRoute>} />
        {/* Loans & Drawdown (was Drawdown History; the path stays so links keep working). */}
        <Route path="/drawdowns" element={<ProtectedRoute stages={[STAGES.active]}><LoansDrawdownPage /></ProtectedRoute>} />
        <Route path="/repayments" element={<ProtectedRoute stages={[STAGES.active]}><RepaymentSchedulePage /></ProtectedRoute>} />
        <Route path="/cashflow" element={<ProtectedRoute stages={[STAGES.active]}><CashflowPage /></ProtectedRoute>} />
        <Route path="/payments" element={<ProtectedRoute stages={[STAGES.active]}><PaymentsPage /></ProtectedRoute>} />
        {/* Refunds the bank approved (customer_refunds.py); a refund notification opens /refunds?refund=<id>. */}
        <Route path="/refunds" element={<ProtectedRoute stages={[STAGES.active]}><RefundsPage /></ProtectedRoute>} />
        {/* Loan Closure requests (customer_loan_closure.py); a closure notification opens /loan-closure?request=<id>. */}
        <Route path="/loan-closure" element={<ProtectedRoute stages={[STAGES.active]}><LoanClosurePage /></ProtectedRoute>} />
        {/* Documents: the customer's KYC documents (uploaded and held by LAS, with change requests) and loan PDFs. */}
        <Route path="/documents" element={<ProtectedRoute stages={[STAGES.active]}><DocumentsPage /></ProtectedRoute>} />
        <Route path="/invoices" element={<ProtectedRoute stages={[STAGES.active]}><InvoiceDashboardPage /></ProtectedRoute>} />
        <Route path="/update-requests" element={<ProtectedRoute stages={[STAGES.active]}><UpdateRequestsPage /></ProtectedRoute>} />
        <Route path="/request-vendor" element={<ProtectedRoute stages={FORM_STAGES}><VendorRequestPage /></ProtectedRoute>} />
        <Route path="/application-status" element={<ProtectedRoute stages={WAITING_STAGES}><ApplicationStatusPage /></ProtectedRoute>} />
        <Route path="/agreement" element={<ProtectedRoute stages={AGREEMENT_STAGES}><AgreementSigningPage /></ProtectedRoute>} />
        <Route path="/agreements" element={<ProtectedRoute stages={[STAGES.active, STAGES.agreementSigned, STAGES.makerReview, STAGES.checkerReview, STAGES.changeRequested, STAGES.returned]}><AgreementsPage /></ProtectedRoute>} />
        <Route path="/agreements/:id/sign" element={<ProtectedRoute stages={[STAGES.active]}><AgreementSigningPage /></ProtectedRoute>} />
        {/* Only once onboarding is complete (the active stage): before that these are neither shown nor reachable by address. */}
        <Route path="/loans" element={<ProtectedRoute stages={[STAGES.active]}><MyLoansPage /></ProtectedRoute>} />
        {/* Every communication sent to the customer (notification_center.py). */}
        <Route path="/notifications" element={<ProtectedRoute stages={[STAGES.active]}><NotificationCenterPage /></ProtectedRoute>} />
        <Route path="*" element={<NotFoundPage />} />
      </Routes>
    </AuthProvider>
  )
}
