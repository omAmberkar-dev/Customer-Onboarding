import { useEffect, useRef, useState } from 'react'
import { AlertTriangle, ArrowLeft, ArrowRight, BadgeCheck, Eye, MessageCircle, PenLine, ShieldCheck, UserRound } from 'lucide-react'
import Button from '../common/Button'
import Loader from '../common/Loader'
import AgreementPdfViewer from './AgreementPdfViewer'
import AgreementViewDialog from './AgreementViewDialog'
import SignatureInput from './SignatureInput'
import { agreementSource } from './agreementSource'
import { SIGNING_REASONS, STALE_CODES, signingMessage } from './signingErrors'
import { STEPS, clearProof, displayedStep, formatCountdown, loadProof, proofValid, saveProof, secondsLeft } from './signingState'
import { SMALL_BUTTON, CHECK_ROW, formatDate } from './agreementUtils'
import { previewSignedAgreement, savePdf, sendSigningOtp, signAgreement, verifySigningOtp } from '../../api/vendorApi'

const card = 'rounded-lg border border-[#dce5ef] bg-[#f7fafd] px-3.5 py-3'

function Banner({ tone = 'red', children }) {
  const tones = { red: 'border-red-200 bg-red-50 text-red-800', amber: 'border-amber-200 bg-amber-50 text-amber-900', blue: 'border-[#b7d4f5] bg-[#e8f1fc] text-[#0f56c7]' }
  return (
    <p role={tone === 'red' ? 'alert' : 'status'} className={`flex items-start gap-2 rounded-lg border px-3 py-2 text-[13px] font-semibold leading-5 ${tones[tone]}`}>
      <AlertTriangle size={15} className="mt-0.5 shrink-0" aria-hidden="true" /> <span>{children}</span>
    </p>
  )
}

// The signatory exactly as LAS Central issued the agreement: read-only (a wrong detail is fixed by a re-issue, via support).
function SignerCard({ signatory }) {
  const rows = [['Name', signatory?.name], ['Designation', signatory?.designation], ['Mobile (WhatsApp)', signatory?.mobile_masked]]
  return (
    <section className={card} aria-label="Signatory">
      <p className="flex items-center gap-1.5 text-[12px] font-bold uppercase tracking-[0.06em] text-slate-500"><UserRound size={14} aria-hidden="true" /> Signatory</p>
      <dl className="mt-2 grid gap-x-5 gap-y-1.5 sm:grid-cols-3">
        {rows.map(([term, value]) => (
          <div key={term} className="min-w-0">
            <dt className="text-[11px] font-bold uppercase tracking-[0.06em] text-slate-500">{term}</dt>
            <dd className="break-words text-[14px] font-semibold text-navy-900">{value || '—'}</dd>
          </div>
        ))}
      </dl>
    </section>
  )
}

function StepList({ shown }) {
  const index = STEPS.findIndex((item) => item.key === shown)
  return (
    <ol className="flex flex-wrap items-center gap-2" aria-label="Signing Steps">
      {STEPS.map((item, position) => (
        <li key={item.key} className="flex items-center gap-2" aria-current={item.key === shown ? 'step' : undefined}>
          <span className={`grid size-6 shrink-0 place-items-center rounded-full text-[11px] font-bold ${position < index ? 'bg-emerald-100 text-emerald-700' : position === index ? 'bg-brand-600 text-white' : 'border border-slate-300 bg-white text-slate-500'}`}>
            {position < index ? <BadgeCheck size={14} aria-hidden="true" /> : position + 1}
          </span>
          <span className={`text-[13px] font-semibold ${position === index ? 'text-navy-900' : 'text-slate-500'}`}>{item.title}</span>
          {position < STEPS.length - 1 && <span className="mx-1 h-px w-6 bg-slate-300" aria-hidden="true" />}
        </li>
      ))}
    </ol>
  )
}

// Review -> Verify (WhatsApp code) -> Sign for one agreement LAS Central issued. Render it with key={agreement.id}, so a
// different agreement starts clean. The step on screen is derived: Sign without a valid code proof shows Verify again (the
// signature drawn so far is kept). `onSigned(agreement | null)` runs on success (null: it was already signed, reload);
// `onStale()` when the agreement on screen was replaced. `clock` is for tests.
export default function SigningWizard({ agreement, onSigned, onStale, clock = Date.now }) {
  const id = agreement.id
  const signing = agreement.signing || {}
  const signatory = signing.signatory || {}
  const codeLength = signing.otp?.length || 6

  const [now, setNow] = useState(() => clock())
  const [proof, setProof] = useState(() => loadProof(id, clock()))
  const [step, setStep] = useState(() => (proof ? 'sign' : 'review'))
  const [reachedSign, setReachedSign] = useState(Boolean(proof))
  const [otp, setOtp] = useState(null) // { token, sentTo, expiresAt, resendAt }
  const [code, setCode] = useState('')
  const [busy, setBusy] = useState('')
  const [verifyError, setVerifyError] = useState('')
  const [notice, setNotice] = useState('') // why Verify is shown again (proof reset by the server)
  const [signature, setSignature] = useState(null)
  const [confirmed, setConfirmed] = useState(false)
  const [signError, setSignError] = useState('')
  const [preview, setPreview] = useState('') // blob: URL of the stamped preview
  const codeRef = useRef(null)

  useEffect(() => {
    const timer = setInterval(() => setNow(clock()), 1000)
    return () => clearInterval(timer)
  }, [clock])
  useEffect(() => () => { if (preview) URL.revokeObjectURL(preview) }, [preview])

  const shown = displayedStep(step, proof, now)
  const verified = proofValid(proof, now)
  const lapsed = step === 'sign' && !verified
  useEffect(() => { if (proof && !verified) clearProof(id) }, [proof, verified, id])

  const canStart = agreement.can_sign && signing.available
  const otpLeft = otp ? secondsLeft(otp.expiresAt, now) : 0
  const resendLeft = otp ? secondsLeft(otp.resendAt, now) : 0
  const proofLeft = verified ? secondsLeft(proof.expiresAt, now) : 0

  const resetProof = () => { setProof(null); clearProof(id) }

  const sendCode = async () => {
    setBusy('send')
    setVerifyError('')
    try {
      const reply = await sendSigningOtp(id)
      const at = clock()
      setOtp({
        token: reply.otp_token,
        sentTo: reply.sent_to || signatory.mobile_masked,
        expiresAt: at + (reply.expires_in_seconds || 600) * 1000,
        resendAt: at + (reply.resend_after_seconds || 60) * 1000,
      })
      setCode('')
      setNow(at)
      setTimeout(() => codeRef.current?.focus(), 0)
    } catch (error) {
      if (error.code === 'otp_resend_wait' && otp) {
        setOtp({ ...otp, resendAt: clock() + (Number(error.body?.retry_after_seconds) || 0) * 1000 })
      }
      if (STALE_CODES.includes(error.code)) { onStale(); return }
      setVerifyError(signingMessage(error))
    } finally {
      setBusy('')
    }
  }

  const verifyCode = async (event) => {
    event.preventDefault()
    if (!otp || code.length !== codeLength) return
    setBusy('verify')
    setVerifyError('')
    try {
      const reply = await verifySigningOtp(id, { otp: code, otpToken: otp.token })
      const at = clock()
      const next = { token: reply.proof_token, expiresAt: at + (reply.valid_for_seconds || 900) * 1000 }
      saveProof(id, next)
      setProof(next)
      setNow(at)
      setOtp(null)
      setCode('')
      setNotice('')
      setStep('sign')
      setReachedSign(true)
    } catch (error) {
      if (STALE_CODES.includes(error.code)) { onStale(); return }
      setVerifyError(signingMessage(error))
      if (error.code === 'otp_expired' || error.code === 'otp_attempts_exceeded') setOtp((current) => (current ? { ...current, expiresAt: 0 } : current))
      setCode('')
      setTimeout(() => codeRef.current?.focus(), 0)
    } finally {
      setBusy('')
    }
  }

  const failSign = (error) => {
    if (error.code === 'agreement_already_signed') { clearProof(id); onSigned(null); return }
    if (STALE_CODES.includes(error.code)) { clearProof(id); onStale(); return }
    if (error.code === 'otp_required') {
      resetProof()
      setNotice(signingMessage(error))
      return
    }
    setSignError(signingMessage(error))
  }

  const showPreview = async () => {
    if (!signature) return
    setBusy('preview')
    setSignError('')
    try {
      const blob = await previewSignedAgreement(id, { signature: signature.dataUrl, method: signature.method })
      setPreview(URL.createObjectURL(blob))
    } catch (error) {
      failSign(error)
    } finally {
      setBusy('')
    }
  }

  const sign = async () => {
    if (!signature || !confirmed || !verified) return
    setBusy('sign')
    setSignError('')
    try {
      const updated = await signAgreement(id, { signature: signature.dataUrl, method: signature.method, proofToken: proof.token })
      clearProof(id)
      setPreview('')
      onSigned(updated || null)
    } catch (error) {
      setPreview('')
      failSign(error)
    } finally {
      setBusy('')
    }
  }

  const ready = Boolean(signature) && confirmed && verified
  const signButton = (
    <Button className={SMALL_BUTTON} onClick={sign} disabled={!ready || busy !== ''}>
      {busy === 'sign' ? <Loader /> : <PenLine size={15} />} Sign Agreement
    </Button>
  )

  return (
    <div className="flex min-h-0 flex-1 flex-col gap-3">
      <StepList shown={shown} />

      {shown === 'review' && (
        <section className="flex min-h-0 flex-1 flex-col gap-3" aria-label="Review">
          <SignerCard signatory={signatory} />
          {!canStart && <Banner tone="amber">{SIGNING_REASONS[signing.reason] || 'This Agreement Cannot Be Signed Online Right Now. Please Contact Support.'}</Banner>}
          <AgreementPdfViewer
            source={agreementSource(agreement)}
            className="min-h-[420px] flex-1 p-2! sm:p-4!"
            actions={<Button className={SMALL_BUTTON} onClick={() => setStep('verify')} disabled={!canStart}>Continue to Verify <ArrowRight size={15} /></Button>}
          />
        </section>
      )}

      {shown === 'verify' && (
        <section className="flex flex-col gap-3" aria-label="Verify">
          {lapsed && <Banner tone="amber">{notice || 'Your Verification Has Expired. Verify Your Mobile Number Again to Sign; Your Signature Is Kept.'}</Banner>}
          <SignerCard signatory={signatory} />
          <div className={card}>
            <p className="flex items-center gap-1.5 text-[14px] font-bold text-navy-900"><MessageCircle size={16} aria-hidden="true" /> Verify By WhatsApp</p>
            <p className="mt-1 text-[13px] leading-5 text-slate-600">We will send a {codeLength}-digit code by WhatsApp to the signatory’s mobile {signatory.mobile_masked}.</p>
            {otp && otpLeft > 0 ? (
              <form className="mt-3 flex flex-col gap-2" onSubmit={verifyCode}>
                <p role="status" className="text-[13px] font-semibold text-emerald-700">Code sent to {otp.sentTo}. It expires in {formatCountdown(otpLeft)}.</p>
                <label htmlFor="signing-otp" className="text-[14px] font-semibold text-navy-900">Verification Code</label>
                <div className="flex flex-wrap items-center gap-2">
                  <input
                    id="signing-otp"
                    ref={codeRef}
                    className="app-field min-h-8! h-8 w-32! max-w-full! px-3! text-center! border! border-[#c5d5e5]! bg-white! py-1! text-[14px]! tracking-[0.3em]"
                    inputMode="numeric"
                    autoComplete="one-time-code"
                    maxLength={codeLength}
                    value={code}
                    onChange={(event) => setCode(event.target.value.replace(/\D/g, '').slice(0, codeLength))}
                    aria-invalid={Boolean(verifyError) || undefined}
                    aria-describedby={verifyError ? 'signing-otp-error' : undefined}
                    disabled={busy !== ''}
                  />
                  <Button type="submit" className={SMALL_BUTTON} disabled={code.length !== codeLength || busy !== ''}>{busy === 'verify' ? <Loader /> : <ShieldCheck size={15} />} Verify Code</Button>
                  <Button variant="secondary" className={SMALL_BUTTON} onClick={sendCode} disabled={resendLeft > 0 || busy !== ''}>
                    {resendLeft > 0 ? `Resend Code in ${formatCountdown(resendLeft)}` : 'Resend Code'}
                  </Button>
                </div>
              </form>
            ) : (
              <div className="mt-3">
                {otp && <p className="mb-2 text-[13px] font-semibold text-slate-600">That Code Has Expired. Request a New One.</p>}
                <Button className={SMALL_BUTTON} onClick={sendCode} disabled={busy !== '' || (otp && resendLeft > 0)}>{busy === 'send' ? <Loader /> : <MessageCircle size={15} />} {otp ? 'Send New Code' : 'Send Code'}</Button>
              </div>
            )}
            {verifyError && <p id="signing-otp-error" role="alert" className="mt-2 text-[13px] font-medium text-red-600">{verifyError}</p>}
          </div>
          <div className="flex justify-start">
            <Button variant="secondary" className={SMALL_BUTTON} onClick={() => setStep('review')} disabled={busy !== ''}><ArrowLeft size={15} /> Back</Button>
          </div>
        </section>
      )}

      {/* Kept mounted once reached, so the signature survives a trip back to Verify. */}
      {reachedSign && (
        <section className={`flex flex-col gap-3 ${shown === 'sign' ? '' : 'hidden'}`} aria-label="Sign" hidden={shown !== 'sign'}>
          <p role="status" className="flex items-center gap-1.5 text-[13px] font-semibold text-emerald-700"><ShieldCheck size={15} aria-hidden="true" /> Mobile verified. Sign within {formatCountdown(proofLeft)}.</p>
          <SignerCard signatory={signatory} />
          <div className={card}>
            <p className="mb-2 text-[14px] font-bold text-navy-900">Your Signature</p>
            <SignatureInput defaultText={signatory.name} onChange={setSignature} />
          </div>
          <label className={CHECK_ROW}>
            <input type="checkbox" className="mt-0.5 size-4.5 shrink-0 accent-brand-600" checked={confirmed} onChange={(event) => setConfirmed(event.target.checked)} />
            <span className="text-[14px] font-semibold leading-5 text-navy-900">
              I, {signatory.name || 'the signatory'}{signatory.designation ? `, ${signatory.designation}` : ''}, confirm that these details are correct, that I have read agreement {agreement.reference}, and that I agree to sign it electronically.
            </span>
          </label>
          {signError && <p role="alert" className="text-[13px] font-medium text-red-600">{signError}</p>}
          <div className="flex flex-wrap items-center justify-between gap-2">
            <Button variant="secondary" className={SMALL_BUTTON} onClick={() => setStep('verify')} disabled={busy !== ''}><ArrowLeft size={15} /> Back</Button>
            <div className="flex flex-wrap gap-2">
              <Button variant="secondary" className={SMALL_BUTTON} onClick={showPreview} disabled={!signature || busy !== ''}>{busy === 'preview' ? <Loader /> : <Eye size={15} />} Preview Signed Copy</Button>
              {signButton}
            </div>
          </div>
        </section>
      )}

      <AgreementViewDialog
        open={Boolean(preview)}
        eyebrow="Preview, Not Signed Yet"
        title={`${agreement.reference} (Preview)`}
        url={preview}
        onDownload={async () => { const response = await fetch(preview); savePdf(await response.blob(), `${agreement.reference}-preview.pdf`) }}
        onClose={() => setPreview('')}
        footer={(
          <>
            <p className="mr-auto text-[13px] text-slate-600">{agreement.issued_at ? `Issued ${formatDate(agreement.issued_at)}. ` : ''}Nothing is signed until you click Sign Agreement.</p>
            <Button variant="secondary" className={SMALL_BUTTON} onClick={() => setPreview('')}>Close</Button>
            {signButton}
          </>
        )}
      />
    </div>
  )
}
