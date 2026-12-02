import { useEffect, useRef, useState } from 'react'
import { BadgeCheck, MailCheck } from 'lucide-react'
import WhatsAppIcon from '../common/WhatsAppIcon'
import Button from '../common/Button'
import PhoneField from '../common/PhoneField'
import EmailVerificationPanel from '../vendor-request/EmailVerificationPanel'
import useEmailVerification from '../../hooks/useEmailVerification'
import usePhoneVerification from '../../hooks/usePhoneVerification'
import { checkEmailExists, signupVendor } from '../../api/vendorApi'
import { DEFAULT_COUNTRY_CODE, isValidPhone, joinPhone, phoneRuleFor } from '../../data/countryCodes'

const EMAIL_PATTERN = /^[^\s@]+@[^\s@]+\.[^\s@]+$/

/*
 * "Start Customer Application", shown in the sign-in card's place (no pop-up). The customer verifies their email and their phone; once both are
 * verified the account is created at once (no button to press), and the login password is e-mailed. `onAccountCreated(email)` then moves the
 * page to the check-mail step; `onBack()` returns to Sign In.
 */
export default function SignupPanel({ onBack, onAccountCreated }) {
  const [email, setEmail] = useState('')
  const [phoneCode, setPhoneCode] = useState(DEFAULT_COUNTRY_CODE)
  const [phone, setPhone] = useState('')
  const [checking, setChecking] = useState(false)
  const [emailError, setEmailError] = useState('')
  const [submitting, setSubmitting] = useState(false)
  const [submitError, setSubmitError] = useState('')
  const creating = useRef(false)
  const verification = useEmailVerification(email)
  const phoneValid = isValidPhone(phoneCode, phone)
  // Only a complete, valid number can be verified; while it is being edited the verification is dropped.
  const phoneVerification = usePhoneVerification(phoneValid ? joinPhone(phoneCode, phone) : '')

  const emailValid = EMAIL_PATTERN.test(email.trim())
  const canVerify = emailValid && !verification.verified && !verification.pending && !verification.busy && !checking
  const canVerifyPhone = phoneValid && !phoneVerification.verified && !phoneVerification.pending && !phoneVerification.busy

  // The email must not already belong to an account: say so before a code is sent.
  const sendCode = async () => {
    setEmailError('')
    setChecking(true)
    try {
      if (await checkEmailExists(email)) {
        setEmailError('An Account With This Email Already Exists. Please Log in Instead.')
        return
      }
    } catch {
      setEmailError('We Couldn’t Check This Email Right Now. Please Try Again.')
      return
    } finally {
      setChecking(false)
    }
    await verification.send()
  }

  const createAccount = async () => {
    if (creating.current) return
    creating.current = true
    setSubmitting(true)
    setSubmitError('')
    try {
      await signupVendor({
        email: email.trim(),
        phone: joinPhone(phoneCode, phone),
        verificationId: verification.verificationId,
        phoneVerificationId: phoneVerification.verificationId,
      })
      onAccountCreated(email.trim())
    } catch (error) {
      creating.current = false
      if (error.code === 'email_exists') setEmailError(error.message)
      else setSubmitError(error.message)
    } finally {
      setSubmitting(false)
    }
  }

  // Both checks done: the account is created straight away.
  useEffect(() => {
    if (verification.verified && phoneVerification.verified && !creating.current) createAccount()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [verification.verified, phoneVerification.verified])

  // While a code is being sent or checked, or the account is created, the card's top bar runs in the logo colours, as on Sign In.
  const busy = checking || verification.busy || phoneVerification.busy || submitting
  return (
    <section className={`vendor-login__card vendor-login__signup flex flex-col gap-6${busy ? ' is-submitting' : ''}`} aria-labelledby="signup-title" aria-busy={busy}>
      <div className="flex flex-col gap-2">
        <h2 id="signup-title" className="text-xl font-bold leading-7 text-navy-900">Start Customer Application</h2>
        <p className="text-[13px] leading-5 text-slate-600">To create your account, please verify your email and phone number.</p>
      </div>

      <div className="flex flex-col gap-2.5">
        <label htmlFor="signup-email" className="text-[13px] font-semibold text-navy-900">
          Email Address<span className="ml-1 text-red-600" aria-hidden="true">*</span>
        </label>
        <div className="flex items-stretch gap-2">
          <input
            id="signup-email"
            type="email"
            autoComplete="email"
            className={`app-field min-h-11 min-w-0 flex-1 ${verification.verified ? 'app-field--locked' : ''}`}
            value={email}
            readOnly={verification.verified || submitting}
            onChange={(event) => { setEmail(event.target.value); setEmailError('') }}
            aria-invalid={Boolean(emailError)}
            placeholder="You@company.com"
          />
          {verification.verified ? (
            <span className="inline-flex min-h-11 shrink-0 items-center gap-1.5 rounded-lg border border-emerald-200 bg-emerald-50 px-3 text-xs font-bold text-emerald-700">
              <BadgeCheck size={14} /> Verified
            </span>
          ) : (
            <button
              type="button"
              onClick={sendCode}
              disabled={!canVerify}
              className="inline-flex min-h-11 shrink-0 items-center gap-1.5 rounded-lg border border-brand-600 bg-transparent px-4 text-xs font-medium text-brand-700 transition hover:bg-brand-50 disabled:cursor-not-allowed disabled:opacity-50"
            >
              <MailCheck size={14} /> Verify
            </button>
          )}
        </div>
        {emailError
          ? <p role="alert" className="text-[11px] font-medium text-red-600">{emailError}</p>
          : <p className="text-[11px] leading-4 text-slate-500">{verification.verified ? 'Email verified.' : 'Enter the 6-digit code we send to your email.'}</p>}
        <EmailVerificationPanel email={email.trim()} verification={verification} />
      </div>

      <div className="flex flex-col gap-2.5">
        <label htmlFor="signup-phone" className="text-[13px] font-semibold text-navy-900">
          Phone Number<span className="ml-1 text-red-600" aria-hidden="true">*</span>
        </label>
        <div className="flex items-stretch gap-2 max-sm:flex-wrap">
          <div className="min-w-0 flex-1">
            <PhoneField
              id="signup-phone"
              codeId="signup-phone-code"
              code={phoneCode}
              onCodeChange={(code) => { setPhoneCode(code); setPhone((current) => current.slice(0, phoneRuleFor(code).max)) }}
              inputProps={{ value: phone, onChange: (event) => setPhone(event.target.value), name: 'signupPhone' }}
              onNumberReplace={setPhone}
              invalid={Boolean(phone) && !phoneValid}
              locked={phoneVerification.verified}
              required
            />
          </div>
          {phoneVerification.verified ? (
            <span className="inline-flex min-h-11 shrink-0 items-center gap-1.5 rounded-lg border border-emerald-200 bg-emerald-50 px-3 text-xs font-bold text-emerald-700">
              <BadgeCheck size={14} /> Verified
            </span>
          ) : (
            <button
              type="button"
              onClick={phoneVerification.send}
              disabled={!canVerifyPhone}
              className="inline-flex min-h-11 shrink-0 items-center gap-1.5 rounded-lg border border-brand-600 bg-transparent px-4 text-xs font-medium text-brand-700 transition hover:bg-brand-50 disabled:cursor-not-allowed disabled:opacity-50"
            >
              <WhatsAppIcon size={14} /> Verify
            </button>
          )}
        </div>
        <p className="text-[11px] leading-4 text-slate-500">
          {phone && !phoneValid
            ? phoneRuleFor(phoneCode).message
            : phoneVerification.verified
              ? 'Phone number verified.'
              : 'Enter the 6-digit code we sent to your number.'}
        </p>
        <EmailVerificationPanel
          verification={phoneVerification}
          Icon={WhatsAppIcon}
          message={(
            <span>
              We sent a 6-digit code on WhatsApp to <strong className="text-navy-900">{joinPhone(phoneCode, phone)}</strong>. Enter it below.
              It may take a minute to arrive.
            </span>
          )}
        />
      </div>

      {submitting && <p role="status" className="text-[13px] font-semibold text-navy-900">Creating your account…</p>}
      {submitError && (
        <div className="flex flex-col gap-3">
          <p role="alert" className="rounded-lg border border-red-200 bg-red-50 px-3 py-2 text-xs font-medium text-red-800">{submitError}</p>
          <Button className="w-full" onClick={createAccount}>Try Again</Button>
        </div>
      )}

      <p className="text-center text-[12px] text-slate-500">
        Already a customer?{' '}
        <button type="button" onClick={onBack} disabled={submitting} className="bg-transparent p-0 font-medium text-slate-600 underline-offset-2 hover:text-brand-700 hover:underline disabled:opacity-50">
          Sign In
        </button>
      </p>
    </section>
  )
}

/* The step after the account is created: the login password is e-mailed, so the customer checks their mail; then they are taken to Sign In on their own. */
export const CHECK_MAIL_SECONDS = 5

export function CheckMailPanel({ email, onContinue }) {
  const [seconds, setSeconds] = useState(CHECK_MAIL_SECONDS)
  // Counts down, then goes to Sign In by itself; the button goes there at once.
  useEffect(() => {
    if (seconds <= 0) {
      onContinue()
      return undefined
    }
    const timer = setTimeout(() => setSeconds((n) => n - 1), 1000)
    return () => clearTimeout(timer)
  }, [seconds, onContinue])
  return (
    <section className="vendor-login__card vendor-login__signup" aria-labelledby="checkmail-title">
      <div className="flex flex-col items-center text-center">
        <span className="grid size-14 place-items-center rounded-full bg-brand-50 text-brand-600"><MailCheck size={26} aria-hidden="true" /></span>
        <p className="eyebrow mt-4">Account Created</p>
        <h2 id="checkmail-title" className="mt-1 text-xl font-extrabold tracking-tight text-navy-950">Check Your Mail</h2>
        <p className="mt-2 text-[13px] leading-5 text-slate-600">We’ve emailed your login password to</p>
        <p className="mt-2 inline-flex max-w-full items-center gap-2 rounded-full border border-[#d3e7fa] bg-brand-50 px-4 py-2 text-[13px] font-bold text-navy-900">
          <span className="min-w-0 break-all">{email}</span>
        </p>
      </div>
      <ol className="mt-5 space-y-2.5 rounded-lg border border-slate-200 bg-slate-50/70 p-4 text-left" aria-label="What to Do Next">
        {['Copy your password from the email.', 'Sign in with your email and password.', 'Complete your application.'].map((step, index) => (
          <li key={step} className="flex items-start gap-3 text-xs leading-5 text-slate-700">
            <span className="mt-px grid size-5 shrink-0 place-items-center rounded-full bg-brand-600 text-[10px] font-bold text-white">{index + 1}</span>
            {step}
          </li>
        ))}
      </ol>
      <p className="mt-3 text-center text-[11px] leading-4 text-slate-500">Can take a minute and may land in spam.</p>
      <p role="status" className="mt-4 text-center text-[11px] font-semibold text-slate-500">Taking you to Sign In in {seconds}…</p>
    </section>
  )
}
