import { useCallback, useEffect, useRef, useState } from 'react'
import { AlertCircle, MonitorSmartphone, X } from 'lucide-react'
import { confirmSessionTakeover, sendSessionTakeoverCode } from '../../api/vendorApi'

// Shown on the sign-in when another device already holds the account (first come, first served). Hovering the message names the device
// that holds it (mobile or desktop, its system and browser, and since when). Signing that device out needs a code sent to WhatsApp on the
// account's registered mobile, so nobody who only knows the password can push the owner out.
const when = (epochSeconds) => (epochSeconds ? new Date(epochSeconds * 1000).toLocaleString('en-IN', { day: 'numeric', month: 'short', hour: 'numeric', minute: '2-digit' }) : '')

function deviceText(device = {}, since) {
  const parts = [device.kind, device.os, device.browser].filter(Boolean)
  const at = when(since)
  return `${parts.length ? parts.join(' · ') : 'Another device'}${at ? `, signed in ${at}` : ''}`
}

export default function SessionActiveNotice({ info, email, password, onSignedIn, onCodeStep }) {
  const [step, setStep] = useState('notice') // notice -> code
  const [verificationId, setVerificationId] = useState('')
  const [hint, setHint] = useState(info.phone_hint || '')
  const [otp, setOtp] = useState('')
  const [busy, setBusy] = useState(false)
  const [message, setMessage] = useState('')
  const [wait, setWait] = useState(0) // seconds before another code may be asked for
  const [left, setLeft] = useState(null) // WhatsApp codes still allowed in this takeover window (null until one is sent)

  useEffect(() => {
    if (wait <= 0) return undefined
    const timer = setTimeout(() => setWait((n) => n - 1), 1000)
    return () => clearTimeout(timer)
  }, [wait])

  // While the code is being entered, the sign-in page's own button becomes "Verify and Sign In" (it is not shown in this notice). The page
  // gets a stable verify function and only the values it draws from, so this does not re-render in a loop.
  const verifyRef = useRef(null)
  const verify = useCallback(() => verifyRef.current?.(), [])
  useEffect(() => {
    onCodeStep?.(step === 'code' ? { ready: otp.length === 6, busy, verify } : null)
  }, [step, otp, busy, onCodeStep, verify])
  useEffect(() => () => onCodeStep?.(null), [onCodeStep])

  const details = deviceText(info.device, info.since)

  const send = async () => {
    setBusy(true)
    setMessage('')
    try {
      const body = await sendSessionTakeoverCode(email, password)
      setVerificationId(body.verification_id)
      setHint(body.phone_hint || hint)
      setWait(body.resend_after_seconds || 60)
      setLeft(body.attempts_left ?? null)
      setStep('code')
    } catch (error) {
      setMessage(error.message)
      if (error.body?.attempts_left !== undefined) setLeft(error.body.attempts_left)
      if (error.body?.retry_after) setWait(error.body.retry_after)
    } finally {
      setBusy(false)
    }
  }

  const confirm = async () => {
    if (!/^[0-9]{6}$/.test(otp.trim())) { setMessage('Enter the 6-digit code.'); return }
    setBusy(true)
    setMessage('')
    try {
      const session = await confirmSessionTakeover(email, password, verificationId, otp.trim())
      await onSignedIn(session)
    } catch (error) {
      setMessage(error.message)
    } finally {
      setBusy(false)
    }
  }
  useEffect(() => {
    verifyRef.current = confirm
  })

  return (
    <div className="vendor-login__error flex flex-col gap-2" role="alert" title={details}>
      <p className="flex items-center gap-1.5 font-bold" aria-describedby="session-device">
        <AlertCircle size={14} aria-hidden="true" /> {info.error || 'Another session is already signed in to this account.'}
      </p>
      <p id="session-device" className="flex items-center gap-1.5 font-medium">
        <MonitorSmartphone size={14} aria-hidden="true" /> {details}
      </p>

      {step === 'notice' && (
        info.can_sign_out_other ? (
          <>
            <p className="font-medium">To use this device instead, sign the other one out. We will send a code to WhatsApp{hint ? ` (${hint})` : ''}.</p>
            <button type="button" onClick={send} disabled={busy} className="font-bold underline underline-offset-2">
              {busy ? 'Sending…' : 'Sign Out the Other Device'}
            </button>
          </>
        ) : (
          <p className="font-medium">Sign out there, or wait for it to time out after 30 minutes without use.</p>
        )
      )}

      {step === 'code' && (
        // A div, not a form: this sits inside the sign-in form, and a nested form is ignored by the browser, so its button would submit the sign-in.
        <div className="grid justify-items-center gap-3 text-center">
          <div className="flex flex-wrap items-center justify-center gap-x-3 gap-y-1">
            <p className="font-medium">Code sent to WhatsApp{hint ? ` (${hint})` : ''}</p>
            <button type="button" onClick={send} disabled={busy || wait > 0 || left === 0} className="font-semibold underline underline-offset-2 disabled:no-underline disabled:opacity-60">
              {wait > 0 ? `Send Again in ${wait}s` : 'Send Again'}
            </button>
          </div>
          {left === 1 && <p className="font-semibold">Only one attempt left.</p>}
          <div className="relative w-[9.5rem]">
            <input value={otp} onChange={(e) => setOtp(e.target.value.replace(/\D/g, '').slice(0, 6))} inputMode="numeric" autoComplete="one-time-code" maxLength={6}
              className="h-9 w-full rounded-md border border-current/30 bg-white pl-2 pr-7 text-center text-sm tracking-[0.3em] text-navy-950" aria-label="WhatsApp code" />
            {otp && (
              <button type="button" onClick={() => setOtp('')} aria-label="Clear code" className="absolute right-1 top-1/2 grid size-6 -translate-y-1/2 place-items-center rounded text-navy-950/70 hover:text-navy-950">
                <X size={13} aria-hidden="true" />
              </button>
            )}
          </div>
        </div>
      )}
      {message && <p className="font-semibold">{message}</p>}
    </div>
  )
}
