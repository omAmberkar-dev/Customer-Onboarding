import { useEffect, useState } from 'react'
import { AlertCircle, MonitorSmartphone } from 'lucide-react'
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

export default function SessionActiveNotice({ info, email, password, onSignedIn }) {
  const [step, setStep] = useState('notice') // notice -> code
  const [verificationId, setVerificationId] = useState('')
  const [hint, setHint] = useState(info.phone_hint || '')
  const [otp, setOtp] = useState('')
  const [busy, setBusy] = useState(false)
  const [message, setMessage] = useState('')
  const [wait, setWait] = useState(0) // seconds before another code may be asked for

  useEffect(() => {
    if (wait <= 0) return undefined
    const timer = setTimeout(() => setWait((n) => n - 1), 1000)
    return () => clearTimeout(timer)
  }, [wait])

  const details = deviceText(info.device, info.since)

  const send = async () => {
    setBusy(true)
    setMessage('')
    try {
      const body = await sendSessionTakeoverCode(email, password)
      setVerificationId(body.verification_id)
      setHint(body.phone_hint || hint)
      setWait(body.resend_after_seconds || 60)
      setStep('code')
    } catch (error) {
      setMessage(error.message)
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

  return (
    <div className="vendor-login__error" role="alert" title={details}>
      <p className="flex items-center gap-1.5 font-bold" aria-describedby="session-device">
        <AlertCircle size={14} aria-hidden="true" /> {info.error || 'Another session is already signed in to this account.'}
      </p>
      <p id="session-device" className="mt-1 flex items-center gap-1.5 font-medium">
        <MonitorSmartphone size={14} aria-hidden="true" /> {details}
      </p>

      {step === 'notice' && (
        info.can_sign_out_other ? (
          <>
            <p className="mt-1.5 font-medium">To use this device instead, sign the other one out. We will send a code to WhatsApp{hint ? ` (${hint})` : ''}.</p>
            <button type="button" onClick={send} disabled={busy} className="mt-2 font-bold underline underline-offset-2">
              {busy ? 'Sending…' : 'Sign out the other device'}
            </button>
          </>
        ) : (
          <p className="mt-1.5 font-medium">Sign out there, or wait for it to time out after 30 minutes without use.</p>
        )
      )}

      {step === 'code' && (
        // A div, not a form: this sits inside the sign-in form, and a nested form is ignored by the browser, so its button would submit the sign-in.
        <div className="mt-2 grid gap-2">
          <label className="grid gap-1 font-medium">
            Code sent to WhatsApp{hint ? ` (${hint})` : ''}
            <input value={otp} onChange={(e) => setOtp(e.target.value.replace(/\D/g, '').slice(0, 6))} inputMode="numeric" autoComplete="one-time-code" maxLength={6}
              className="h-9 rounded-md border border-current/30 bg-white px-2 text-sm tracking-[0.3em] text-navy-950" aria-label="WhatsApp code" />
          </label>
          <div className="flex flex-wrap items-center gap-3">
            <button type="button" onClick={confirm} disabled={busy} className="font-bold underline underline-offset-2">{busy ? 'Checking…' : 'Verify and sign in'}</button>
            <button type="button" onClick={send} disabled={busy || wait > 0} className="font-semibold underline underline-offset-2 disabled:no-underline disabled:opacity-60">
              {wait > 0 ? `Send again in ${wait}s` : 'Send again'}
            </button>
          </div>
        </div>
      )}
      {message && <p className="mt-1.5 font-semibold">{message}</p>}
    </div>
  )
}
