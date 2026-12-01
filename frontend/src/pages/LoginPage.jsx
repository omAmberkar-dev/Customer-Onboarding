import { useCallback, useEffect, useState } from 'react'
import { Navigate, useLocation, useNavigate } from 'react-router-dom'
import { AlertCircle, ArrowRight, Eye, EyeOff, Lock, RefreshCw, ShieldCheck } from 'lucide-react'
import AppLogo from '../components/common/AppLogo'
import Loader from '../components/common/Loader'
import SignupModal from '../components/auth/SignupModal'
import LoginPreview from '../components/auth/LoginPreview'
import useAuth from '../hooks/useAuth'
import { clearSessionExpiredNotice, getLoginCaptcha, getVendorProfile, loginVendor, sessionExpiredNotice } from '../api/vendorApi'
import { homeForStage } from '../utils/stages'

const applicationSteps = [
  ['01', 'Business', 'Company, tax and contact details'],
  ['02', 'Payment', 'Registered address and bank details'],
  ['03', 'Review', 'Check everything before sending'],
  ['04', 'Track', 'Loans, documents and updates in one place'],
]

const highlights = [
  ['Simple Application', 'Guided steps, about 10–15 minutes'],
  ['Save Progress', 'Pick up where you left off'],
  ['Secure Details', 'Shared only with our onboarding team'],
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
      <section className="vendor-login__intro">
        <AppLogo subtitle="Customer Onboarding" />

        {/* <span className="vendor-login__pill"><i aria-hidden="true" />Loans · Invoices · Profile, One Place</span> */}

        <h1>Become a Customer.<span>Start Here.</span></h1>

        <ul className="vendor-login__checks">
          {highlights.map(([title, detail]) => (
            <li key={title}><strong>{title}</strong> <span>{detail}</span></li>
          ))}
        </ul>

        {/* Cutouts of the app's real screens (the app's own components with sample figures; components/auth/LoginPreview.jsx). */}
        <LoginPreview />

        {/* The earlier illustration (a hand-drawn mock of an application table), kept in case it is wanted back:
        <div className="vendor-login__preview" aria-hidden="true">
          <div className="vendor-login__preview-bar">
            <span /><span /><span />
            <em>preview / customer application</em>
          </div>
          <div className="vendor-login__preview-body">
            <aside>
              <b className="is-active">Application</b>
              <b>Documents</b>
              <b>Loans</b>
              <b>Invoices</b>
            </aside>
            <div className="vendor-login__preview-main">
              <div className="vendor-login__preview-cards">
                <div><small>Steps</small><strong>4</strong></div>
                <div><small>Progress</small><strong>Saved</strong></div>
                <div><small>Access</small><strong>Secure</strong></div>
              </div>
              <table>
                <thead><tr><th>Step</th><th>What You Add</th><th>Status</th></tr></thead>
                <tbody>
                  {applicationSteps.map(([number, title, detail]) => (
                    <tr key={number}>
                      <td>{title}</td>
                      <td>{detail}</td>
                      <td><span>{number === '01' ? 'Start' : 'Next'}</span></td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
          <div className="vendor-login__float vendor-login__float--top"><ShieldCheck size={15} /> <span><strong>Secure login</strong><small>Encrypted session</small></span></div>
          <div className="vendor-login__float vendor-login__float--bottom"><Lock size={15} /> <span><strong>Protected data</strong><small>Your details stay private</small></span></div>
        </div>
        */}

        <div className="vendor-login__cycle" aria-hidden="true">
          <span>The Application</span>
          {applicationSteps.map(([number, title]) => (
            <b key={number}><i>{number}</i> {title}</b>
          ))}
        </div>

        {/* <div className="vendor-login__intro-foot">
          <span>Customer Central</span>
          <span>Fourth Signal Finance</span>
        </div> */}
      </section>

      <section className="vendor-login__panel">
        <form className="vendor-login__card" onSubmit={handleSubmit} noValidate>
          <span className="vendor-login__lock"><Lock size={22} /></span>
          <h2>Welcome Back</h2>
          <p className="vendor-login__sub">Sign In to Continue to Customer Central.</p>

          <div className="vendor-login__signin">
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
              <label htmlFor="login-captcha">Captcha <span aria-hidden="true">*</span></label>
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
                  placeholder="Enter the code"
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
              {submitting ? <><Loader /> Logging In…</> : <>Sign In <ArrowRight size={17} /></>}
            </button>
          </div>

          <div className="vendor-login__divider"><span>New Customer?</span></div>
          <button type="button" className="vendor-login__start" onClick={() => setSignupOpen(true)}>
            Start Customer Application <ArrowRight size={16} />
          </button>

          <p className="vendor-login__secure"><ShieldCheck size={15} /> Workspace login · Application data</p>
        </form>
        <p className="vendor-login__foot">© Fourth Signal Finance Private Limited · <a href="mailto:Support@fourthsignal.com">Support@fourthsignal.com</a></p>
      </section>
      <SignupModal open={signupOpen} onClose={() => setSignupOpen(false)} onSignedUp={handleSignedUp} initialEmail={email.trim()} />
    </main>
  )
}
