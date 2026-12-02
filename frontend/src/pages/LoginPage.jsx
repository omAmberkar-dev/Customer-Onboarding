import { useCallback, useEffect, useState, useSyncExternalStore } from 'react'
import { Navigate, useLocation, useNavigate } from 'react-router-dom'
import { AlertCircle, ArrowRight, ChevronDown, Download, Eye, EyeOff, FileText, Lock, RefreshCw, ShieldCheck, UserRound, Wallet } from 'lucide-react'
import AppLogo from '../components/common/AppLogo'
import SignupPanel, { CheckMailPanel } from '../components/auth/SignupPanel'
import SessionActiveNotice from '../components/auth/SessionActiveNotice'
import LoginPreview from '../components/auth/LoginPreview'
import useAuth from '../hooks/useAuth'
import { isInstalledApp } from '../utils/installedApp'
import { getInstallPrompt, isIosDevice, promptInstall, subscribeInstallPrompt } from '../utils/installPrompt'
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

// The sign-in code is shown for this many seconds, then a new one is loaded on its own.
const CAPTCHA_REFRESH_SECONDS = 30

export default function LoginPage() {
  const { login, logout, updateProfile, isAuthenticated, stage } = useAuth()
  const navigate = useNavigate()
  const location = useLocation()
  // A rejected vendor can come back here from their status page to start a new application.
  // The card shows one step at a time: Sign In, the new customer's application (in its place), or the check-mail step after it.
  const [view, setView] = useState(location.state?.startNewApplication ? 'signup' : 'signin')
  // Set when the login was right but the application was rejected: the reasons, and a way to start again.
  const [rejected, setRejected] = useState(null)
  const [sessionActive, setSessionActive] = useState(null) // the 409 body when another device holds the account
  const [email, setEmail] = useState(location.state?.email || '')
  const [password, setPassword] = useState('')
  const [showPassword, setShowPassword] = useState(false)
  // Phone only: a new visitor sees the landing first; the installed app (a returning customer) goes straight to the sign-in form.
  const [phoneForm, setPhoneForm] = useState(() => isInstalledApp())
  const installOffer = useSyncExternalStore(subscribeInstallPrompt, getInstallPrompt, () => null)
  const [showIosGuide, setShowIosGuide] = useState(false)
  const canInstall = !isInstalledApp() && (Boolean(installOffer) || isIosDevice())
  // The security check is made and checked by the server (login_captcha.py): an image and its id, never the code itself.
  const [captcha, setCaptcha] = useState(null) // { captcha_id, image }
  const [captchaLoading, setCaptchaLoading] = useState(true)
  const [captchaInput, setCaptchaInput] = useState('')
  const [captchaError, setCaptchaError] = useState('')
  const [captchaExpiresAt, setCaptchaExpiresAt] = useState(0) // when the code on screen stops being accepted (ms)
  const [now, setNow] = useState(() => Date.now())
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
      .then((next) => { setCaptcha(next); setCaptchaExpiresAt(Date.now() + CAPTCHA_REFRESH_SECONDS * 1000) })
      .catch((err) => {
        setCaptcha(null)
        setCaptchaError(err?.message || 'The Security Code Could Not Be Loaded. Please Try Again.')
      })
      .finally(() => setCaptchaLoading(false))
  }, [])
  useEffect(() => { refreshCaptcha() }, [refreshCaptcha])
  useEffect(() => {
    if (!captchaExpiresAt) return undefined
    setNow(Date.now())
    const timer = setInterval(() => setNow(Date.now()), 1000)
    return () => clearInterval(timer)
  }, [captchaExpiresAt])
  const captchaSecondsLeft = captchaExpiresAt ? Math.max(0, Math.ceil((captchaExpiresAt - now) / 1000)) : null
  // The code has run out: a new one is asked for at once (its id is refused after the time, so the form never sends a dead code).
  useEffect(() => {
    if (captchaSecondsLeft === 0 && !captchaLoading) refreshCaptcha()
  }, [captchaSecondsLeft, captchaLoading, refreshCaptcha])

  // The session token is stored by login(); the vendor's record is then read with it. Where they land depends
  // on their stage: the application form, the progress page, or (once approved) invoices.
  const finishSignIn = async (session, fallbackEmail) => {
    login({ email: session.email || fallbackEmail, vendorId: session.vendor_id, token: session.token })
    const profile = await getVendorProfile()
    updateProfile(profile)
    navigate(homeForStage(profile.stage), { replace: true })
  }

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
    setSessionActive(null)
    setCaptchaError('')
    setSubmitting(true)
    try {
      const session = await loginVendor(normalizedEmail, password, captcha.captcha_id, captchaInput.trim())
      await finishSignIn(session, normalizedEmail)
    } catch (requestError) {
      logout()
      if (requestError?.code === 'session_active') {
        // First come, first served: another device already holds the account. Its details show on hover, and a WhatsApp code can end it.
        setSessionActive(requestError.body)
        refreshCaptcha()
        return
      }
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

  // The account is created: the check-mail step asks for the e-mailed password; the email is filled in for the sign-in that follows.
  const handleAccountCreated = (createdEmail) => {
    // The new account replaces the rejected application, so its message and any earlier error no longer apply.
    setRejected(null)
    setError('')
    setEmail(createdEmail)
    setPassword('')
    setView('checkmail')
  }
  const goToSignIn = () => {
    setView('signin')
    refreshCaptcha()
    setTimeout(() => document.getElementById('login-password')?.focus(), 0)
  }
  const startApplication = () => {
    setView('signup')
    setPhoneForm(true)
  }

  if (isAuthenticated && stage) return <Navigate to={homeForStage(stage)} replace />

  return (
    <main className={`vendor-login${phoneForm ? ' is-phone-form' : ''}${view !== 'signin' ? ' is-signup-open' : ''}`}>
      <section className="vendor-login__intro">
        {/* Phone only: the area graph behind the landing (decorative), with its scale and months (illustrative, no real figures). */}
        <svg className="vendor-login__bg-graph" viewBox="0 0 300 300" preserveAspectRatio="none" aria-hidden="true" focusable="false">
          <defs>
            <linearGradient id="vl-bg-area" x1="0" y1="0" x2="0" y2="1">
              <stop offset="0%" stopColor="#1a5fd6" stopOpacity="0.22" />
              <stop offset="100%" stopColor="#1a5fd6" stopOpacity="0" />
            </linearGradient>
            <linearGradient id="vl-bg-area-2" x1="0" y1="0" x2="0" y2="1">
              <stop offset="0%" stopColor="#f0b319" stopOpacity="0.28" />
              <stop offset="100%" stopColor="#f0b319" stopOpacity="0" />
            </linearGradient>
          </defs>
          <path d="M0 215 L60 190 L110 200 L165 150 L215 165 L255 118 L300 70 L300 300 L0 300 Z" fill="url(#vl-bg-area)" />
          <path d="M0 215 L60 190 L110 200 L165 150 L215 165 L255 118 L300 70" fill="none" stroke="#1a5fd6" strokeOpacity="0.3" strokeWidth="2" strokeLinejoin="miter" strokeLinecap="square" />
          <path d="M0 250 L50 232 L105 240 L150 205 L200 222 L250 180 L300 150 L300 300 L0 300 Z" fill="url(#vl-bg-area-2)" />
          <path d="M0 250 L50 232 L105 240 L150 205 L200 222 L250 180 L300 150" fill="none" stroke="#f0b319" strokeOpacity="0.4" strokeWidth="2" strokeLinejoin="miter" strokeLinecap="square" />
        </svg>
        <div className="vendor-login__graph-axis" aria-hidden="true">
          <span className="vendor-login__graph-y">100</span>
          <span className="vendor-login__graph-y">50</span>
          <span className="vendor-login__graph-y">0</span>
          <div className="vendor-login__graph-x"><span>Jan</span><span>Mar</span><span>Jun</span><span>Sep</span><span>Dec</span></div>
        </div>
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
          <span>Customer Self Service Portal</span>
          <span>Fourth Signal Finance</span>
        </div> */}
        {/* Phone only: the intro is the landing; these open the sign-in form as a pop-up, or the new-customer application. */}
        <div className="vendor-login__phone-actions">
          <button type="button" className="vendor-login__open" onClick={() => setPhoneForm(true)}>Sign In <ArrowRight size={16} /></button>
          <div className="vendor-login__phone-divider"><span>New customer?</span></div>
          <button type="button" className="vendor-login__open vendor-login__open--outline" onClick={startApplication}>Start Customer Application</button>
          {canInstall && (
            <button type="button" className="vendor-login__open vendor-login__open--outline vendor-login__install" onClick={() => (installOffer ? promptInstall() : setShowIosGuide((shown) => !shown))}>
              <Download size={16} aria-hidden="true" /> Install the app
            </button>
          )}
          {showIosGuide && !installOffer && (
            <p className="vendor-login__install-hint" role="status">Tap the Share button in Safari, then choose “Add to Home Screen”.</p>
          )}
        </div>
      </section>

      <section className="vendor-login__panel">
        <button type="button" className="vendor-login__back" onClick={() => setPhoneForm(false)} aria-label="Close sign in"><ChevronDown size={20} aria-hidden="true" /></button>
        {view === 'signup' && <SignupPanel onBack={() => setView('signin')} onAccountCreated={handleAccountCreated} />}
        {view === 'checkmail' && <CheckMailPanel email={email} onContinue={goToSignIn} />}
        {view === 'signin' && <form className={`vendor-login__card${submitting ? " is-submitting" : ""}`} onSubmit={handleSubmit} aria-busy={submitting} noValidate>
          <span className="vendor-login__lock"><Lock size={22} /></span>
          <h2>Welcome Back</h2>
          <p className="vendor-login__sub">Sign In to Continue to Customer Self Service Portal.</p>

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
              {captchaError ? (
                <p id="captcha-help" className="vendor-login__captcha-error">{captchaError}</p>
              ) : captchaSecondsLeft > 0 ? (
                <p id="captcha-help" className="vendor-login__captcha-help" role="timer">
                  Code Expires In {Math.floor(captchaSecondsLeft / 60)}:{String(captchaSecondsLeft % 60).padStart(2, '0')}
                </p>
              ) : null}
            </div>

            {error && <div className="vendor-login__error" role="alert">{error}</div>}

            {sessionActive && (
              <SessionActiveNotice
                info={sessionActive}
                email={email.trim()}
                password={password}
                onSignedIn={(session) => finishSignIn(session, email.trim()).catch(() => { logout(); setError('Unable to Connect to the Server. Please Try Again.') })}
              />
            )}

            {rejected && (
              <div className="vendor-login__error" role="alert">
                <p className="flex items-center gap-1.5 font-bold"><AlertCircle size={14} /> Your Application Was Not Approved</p>
                <p className="mt-1.5 font-medium">This Application Is Closed, and the Reason Was Sent to Your Email. You Can Apply Again With a New Application.</p>
                <button type="button" onClick={startApplication} className="mt-2 font-bold underline underline-offset-2">
                  Start a New Application
                </button>
              </div>
            )}

            <button type="submit" className="vendor-login__secondary" disabled={submitting}>Sign In</button>
          </div>

          <div className="vendor-login__divider"><span>New Customer?</span></div>
          <button type="button" className="vendor-login__start" onClick={startApplication}>
            Start Customer Application <ArrowRight size={16} />
          </button>

          <p className="vendor-login__secure"><ShieldCheck size={15} /> Workspace login · Application data</p>
        </form>}
        <p className="vendor-login__foot">© Fourth Signal Finance Private Limited · <a href="mailto:Support@fourthsignal.com">Support@fourthsignal.com</a></p>
      </section>
    </main>
  )
}
