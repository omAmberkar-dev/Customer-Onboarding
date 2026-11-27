import { useCallback, useEffect, useState } from 'react'
import { Navigate, useLocation, useNavigate } from 'react-router-dom'
import { AlertCircle, ArrowRight, BadgeCheck, Building2, Check, Eye, EyeOff, Landmark, RefreshCw, ShieldCheck } from 'lucide-react'
import AppLogo from '../components/common/AppLogo'
import { Illustration } from '../components/common/Illustration'
import Loader from '../components/common/Loader'
import SignupModal from '../components/auth/SignupModal'
import useAuth from '../hooks/useAuth'
import { clearSessionExpiredNotice, getLoginCaptcha, getVendorProfile, loginVendor, sessionExpiredNotice } from '../api/vendorApi'
import { homeForStage } from '../utils/stages'

const applicationSteps = [
  ['1', 'Tell Us About Your Business', 'Company, Tax and Contact Information'],
  ['2', 'Add Your Payment Details', 'Registered Address and Bank Details'],
  ['3', 'Review and Submit', 'Check Your Information Before Sending'],
  ['4', 'Manage and Track Your Business', 'Follow Your Loans, Documents and Updates in One Place'],
]

const readyItems = [
  { icon: Building2, label: 'Company Details' },
  { icon: BadgeCheck, label: 'PAN & GSTIN' },
  { icon: Landmark, label: 'Bank Details' },
]

export default function LoginPage() {
  const { login, logout, updateProfile, isAuthenticated, stage } = useAuth()
  const navigate = useNavigate()
  const location = useLocation()
  // A rejected vendor can come back here from their status page to start a new application.
  const [signupOpen, setSignupOpen] = useState(Boolean(location.state?.startNewApplication))
  // Set when the login was right but the application was rejected: the reasons, and a way to start again.
  const [rejected, setRejected] = useState(null)
  const [email, setEmail] = useState(location.state?.email || '')
  const [password, setPassword] = useState('')
  const [showPassword, setShowPassword] = useState(false)
  // The security check is made and checked by the server (login_captcha.py): an image and its id, never the code itself.
  const [captcha, setCaptcha] = useState(null) // { captcha_id, image }
  const [captchaLoading, setCaptchaLoading] = useState(true)
  const [captchaInput, setCaptchaInput] = useState('')
  const [captchaError, setCaptchaError] = useState('')
  // Back here because the server ended the session (401, e.g. one from before a system change): say so, once.
  const [error, setError] = useState(() => (sessionExpiredNotice() ? 'Your Session Has Ended. Please Sign in Again.' : ''))
  const [submitting, setSubmitting] = useState(false)
  useEffect(() => { clearSessionExpiredNotice() }, [])

  // A new code from the server: on opening, on "New code", and after every attempt (each code is good for one).
  const refreshCaptcha = useCallback((message = '') => {
    setCaptchaInput('')
    setCaptchaError(message)
    setCaptchaLoading(true)
    getLoginCaptcha()
      .then(setCaptcha)
      .catch((err) => {
        setCaptcha(null)
        setCaptchaError(err?.message || 'The Security Code Could Not Be Loaded. Please Try Again.')
      })
      .finally(() => setCaptchaLoading(false))
  }, [])
  useEffect(() => { refreshCaptcha() }, [refreshCaptcha])

  const handleSubmit = async (event) => {
    event.preventDefault()
    const normalizedEmail = email.trim()
    if (!normalizedEmail || !password) {
      setError('Enter Your Email and Password to Continue.')
      return
    }
    if (!captchaInput.trim()) {
      setCaptchaError('Enter the Security Code Shown.')
      return
    }
    if (!captcha?.captcha_id) {
      refreshCaptcha('The Security Code Could Not Be Loaded. Please Try the New Code.')
      return
    }

    setError('')
    setRejected(null)
    setCaptchaError('')
    setSubmitting(true)
    try {
      const session = await loginVendor(normalizedEmail, password, captcha.captcha_id, captchaInput.trim())
      // The session token is stored by login(); the vendor's record is then read with it. Where they land depends
      // on their stage: the application form, the progress page, or (once approved) invoices.
      login({ email: session.email || normalizedEmail, vendorId: session.vendor_id, token: session.token })
      const profile = await getVendorProfile()
      updateProfile(profile)
      navigate(homeForStage(profile.stage), { replace: true })
    } catch (requestError) {
      logout()
      if (requestError?.code === 'captcha_invalid') {
        // The server's own check failed: its reason under the code, and a new code (each is good for one attempt).
        refreshCaptcha(requestError.message || 'The Security Code Does Not Match. Please Try Again With the New Code.')
        return
      }
      if (requestError?.code === 'application_rejected') {
        // No session for a rejected application: the vendor is told why instead, and can start a new one.
        setRejected(true)
      } else {
        setError(requestError?.status === 401
          ? 'Invalid Email or Password.'
          : requestError?.message || 'Unable to Connect to the Server. Please Try Again.')
      }
      refreshCaptcha()
    } finally {
      setSubmitting(false)
    }
  }

  // After signing up, drop the vendor at the login form with their email filled in.
  const handleSignedUp = (signedUpEmail) => {
    setSignupOpen(false)
    // The new account replaces the rejected application, so its message and any earlier error no longer apply.
    setRejected(null)
    setError('')
    setEmail(signedUpEmail)
    setPassword('')
    refreshCaptcha()
    setTimeout(() => document.getElementById('login-password')?.focus(), 0)
  }

  if (isAuthenticated && stage) return <Navigate to={homeForStage(stage)} replace />

  return (
    <main className="vendor-login">
      <section className="vendor-login__welcome">
        <AppLogo light />

        <div className="vendor-login__welcome-body">
          {/* <div className="vendor-login__art"><Illustration name="onboarding" size={200} /></div>*/}
          <span className="vendor-login__kicker">Customer Central</span>
          <h1>Become a Customer.<br />Start Here.</h1>
          <p>
            Send Us the Information We Need to Create Your Customer Account. The Guided Application Is
            Simple, Secure, and You Can Save Your Progress Along the Way.
          </p>

          <ol className="vendor-login__steps">
            {applicationSteps.map(([number, title, detail]) => (
              <li key={number}>
                <span>{number}</span>
                <div><strong>{title}</strong><small>{detail}</small></div>
              </li>
            ))}
          </ol>
        </div>

        <div className="vendor-login__privacy">
          <ShieldCheck size={18} />
          <span><strong>Your Information Stays Protected.</strong> Details Are Securely Shared With Our Onboarding Team.</span>
        </div>
      </section>

      <section className="vendor-login__panel">
        <form className="vendor-login__card" onSubmit={handleSubmit} noValidate>
          <div className="vendor-login__start">
            <span className="vendor-login__start-icon"><BadgeCheck size={24} /></span>
            <span className="vendor-login__kicker">New Customer</span>
            <h2>Start Your Application</h2>
            <p>Have These Details Ready. Most Customers Finish in About 10–15 Minutes.</p>

            <div className="vendor-login__ready-list">
              {readyItems.map(({ icon: Icon, label }) => (
                <span key={label}><Icon size={15} /> {label}</span>
              ))}
            </div>

            <button type="button" className="vendor-login__primary" onClick={() => setSignupOpen(true)}>
              Start Customer Application <ArrowRight size={18} />
            </button>
          </div>

          <div className="vendor-login__divider"><span>Already Have an Account?</span></div>

          <div className="vendor-login__signin">
            <div className="vendor-login__signin-heading">
              <div><h3>Login to Your Account</h3><p>Continue Your Application, or Access Invoices and Your Customer Profile.</p></div>
              <Check size={17} aria-hidden="true" />
            </div>

            <div className="vendor-login__field">
              <label htmlFor="login-email">Email Address</label>
              <input id="login-email" type="email" autoComplete="email" placeholder="you@company.com"
                value={email} onChange={(event) => { setEmail(event.target.value); setRejected(null) }} aria-invalid={Boolean(error)} required />
            </div>

            <div className="vendor-login__field">
              <label htmlFor="login-password">Password</label>
              <div className="vendor-login__password">
                <input id="login-password" type={showPassword ? 'text' : 'password'} autoComplete="current-password"
                  placeholder="Enter Your Password" value={password} onChange={(event) => setPassword(event.target.value)}
                  aria-invalid={Boolean(error)} required />
                <button type="button" onClick={() => setShowPassword((show) => !show)}
                  aria-label={showPassword ? 'Hide Password' : 'Show Password'}>
                  {showPassword ? <EyeOff size={18} /> : <Eye size={18} />}
                </button>
              </div>
            </div>

            <div className="vendor-login__field vendor-login__captcha-field">
              <label htmlFor="login-captcha">Security Check <span aria-hidden="true">*</span></label>
              <div className="vendor-login__captcha-row">
                <div className="vendor-login__captcha">
                  {captcha?.image && !captchaLoading ? (
                    <img className="vendor-login__captcha-image" src={captcha.image} alt="Security Code: Type the Characters Shown" width={180} height={56} draggable={false} />
                  ) : (
                    <span className="vendor-login__captcha-code" role="status">{captchaLoading ? 'Loading…' : 'Unavailable'}</span>
                  )}
                  <button type="button" onClick={() => refreshCaptcha()} disabled={captchaLoading} aria-label="Generate a New Security Code" title="New Code">
                    <RefreshCw size={16} />
                  </button>
                </div>
                <input
                  id="login-captcha"
                  type="text"
                  inputMode="text"
                  autoComplete="off"
                  spellCheck="false"
                  placeholder="Enter the Code"
                  value={captchaInput}
                  onChange={(event) => {
                    setCaptchaInput(event.target.value.toUpperCase())
                    if (captchaError) setCaptchaError('')
                  }}
                  aria-invalid={Boolean(captchaError)}
                  aria-describedby="captcha-help"
                  maxLength={5}
                  required
                />
              </div>
              <p id="captcha-help" className={captchaError ? 'vendor-login__captcha-error' : 'vendor-login__captcha-help'}>
                {captchaError || 'Not Case-Sensitive.'}
              </p>
            </div>

            {error && <div className="vendor-login__error" role="alert">{error}</div>}

            {rejected && (
              <div className="vendor-login__error" role="alert">
                <p className="flex items-center gap-1.5 font-bold"><AlertCircle size={14} /> Your Application Was Not Approved</p>
                <p className="mt-1.5 font-medium">This Application Is Closed, and the Reason Was Sent to Your Email. You Can Apply Again With a New Application.</p>
                <button type="button" onClick={() => setSignupOpen(true)} className="mt-2 font-bold underline underline-offset-2">
                  Start a New Application
                </button>
              </div>
            )}

            <button type="submit" className="vendor-login__secondary" disabled={submitting}>
              {submitting ? <><Loader /> Logging In…</> : <>Login <ArrowRight size={17} /></>}
            </button>
          </div>
        </form>
      </section>
      <SignupModal open={signupOpen} onClose={() => setSignupOpen(false)} onSignedUp={handleSignedUp} initialEmail={email.trim()} />
    </main>
  )
}
