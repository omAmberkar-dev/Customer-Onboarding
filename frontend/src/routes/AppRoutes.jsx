import { lazy, Suspense } from 'react'
import { Route, Routes } from 'react-router-dom'
import LoginPage from '../pages/LoginPage'
import ProtectedRoute from '../components/layout/ProtectedRoute'
import { AuthProvider } from '../context/AuthContext'
import { AGREEMENT_STAGES, FORM_STAGES, STAGES, WAITING_STAGES } from '../utils/stages'

const InvoiceDashboardPage = lazy(() => import('../pages/InvoiceDashboardPage'))
const UpdateRequestsPage = lazy(() => import('../pages/UpdateRequestsPage'))
const VendorRequestPage = lazy(() => import('../pages/VendorRequestPage'))
const ApplicationStatusPage = lazy(() => import('../pages/ApplicationStatusPage'))
const AgreementSigningPage = lazy(() => import('../pages/AgreementSigningPage'))
const AgreementsPage = lazy(() => import('../pages/AgreementsPage'))
const MyLoansPage = lazy(() => import('../pages/MyLoansPage'))
const NotificationCenterPage = lazy(() => import('../pages/NotificationCenterPage'))
const CashflowPage = lazy(() => import('../pages/CashflowPage'))
const LoansDrawdownPage = lazy(() => import('../pages/LoansDrawdownPage'))
const RepaymentSchedulePage = lazy(() => import('../pages/RepaymentSchedulePage'))
const PaymentsPage = lazy(() => import('../pages/PaymentsPage'))
const RefundsPage = lazy(() => import('../pages/RefundsPage'))
const LoanClosurePage = lazy(() => import('../pages/LoanClosurePage'))
const HomePage = lazy(() => import('../pages/HomePage'))
const SupportPage = lazy(() => import('../pages/SupportPage'))
const NotFoundPage = lazy(() => import('../pages/NotFoundPage'))
const DocumentsPage = lazy(() => import('../pages/DocumentsPage'))

export default function AppRoutes() {
  return (
    <AuthProvider>
      <Suspense fallback={null}>
      <Routes>
        <Route path="/" element={<LoginPage />} />
        <Route path="/home" element={<ProtectedRoute stages={[STAGES.active]}><HomePage /></ProtectedRoute>} />
        {/* Also while the agreement awaits the signature: its "Contact Support" link opens here with the reference filled in. */}
        <Route path="/support" element={<ProtectedRoute stages={[STAGES.active, STAGES.agreement]}><SupportPage /></ProtectedRoute>} />
        {/* Drawdowns (was Drawdown History; the path stays so links keep working). */}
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
      </Suspense>
    </AuthProvider>
  )
}
