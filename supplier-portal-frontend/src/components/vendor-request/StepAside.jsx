import { CheckCircle2 } from 'lucide-react'
import { Illustration } from '../common/Illustration'
import { FORM_STEPS } from '../../utils/constants'

// What each step asks for, beside the form on a wide screen: a LAS spot illustration, the step and a short checklist.
// Only describes the fields the step really has; hidden on narrow screens so the form keeps the whole width.
const STEP_GUIDE = {
  1: {
    art: 'customers',
    lead: 'Tell us who the account is for.',
    points: ['Contact details from your sign-up', 'Customer type, PAN, GSTIN and Aadhaar, each with its own Verify button', 'Your demat account for pledging securities'],
  },
  2: {
    art: 'onboarding',
    lead: 'Where is the customer registered?',
    points: ['The address on the official registration', 'The PIN code fills district, city and state', 'Check the filled values before you continue'],
  },
  3: {
    art: 'bank',
    lead: 'Where should we send your loan money?',
    points: ['Bank account and IFSC for disbursements', 'Type the account number twice to confirm it', 'Upload the mandatory documents'],
  },
  4: {
    art: 'approval',
    lead: 'Check everything once more.',
    points: ['Edit any section before you submit', 'Accept the declarations', 'Our team reviews your request'],
  },
}

export default function StepAside({ step, returned = false }) {
  const guide = STEP_GUIDE[step] || STEP_GUIDE[1]
  return (
    <aside className="vr-aside" aria-label="About this step">
      {/* Kept small (2026-11-17): a spot illustration, not a hero image. */}
      <Illustration name={returned ? 'search' : guide.art} size={96} />
      <p className="vr-aside-step">Step {step} of {FORM_STEPS.length}</p>
      <h2>{FORM_STEPS[step - 1]?.longTitle}</h2>
      <p className="vr-aside-lead">{returned ? 'Fix the items marked in red, then submit again.' : guide.lead}</p>
      <ul>
        {guide.points.map((point) => <li key={point}><CheckCircle2 size={13} aria-hidden="true" /> {point}</li>)}
      </ul>
    </aside>
  )
}
