// Where a vendor is in the lifecycle (the backend's `stage`, derived from vendor.status) decides what they can use.
export const STAGES = {
  draft: 'draft', // signed up, application not submitted yet
  returned: 'returned', // sent back by the maker or checker with reasons to fix
  makerReview: 'maker_review',
  checkerReview: 'checker_review',
  agreement: 'agreement', // LAS Central issued the agreement: the customer reviews and signs it (every page leads to /agreement)
  agreementSigned: 'agreement_signed', // signed and sent to LAS
  approved: 'approved', // the LAS checker approved onboarding: the agreement is being prepared
  rejected: 'rejected', // final rejection
  changeRequested: 'change_requested', // asked to change details; waiting for the reviewer to send the application back
  active: 'active', // approved and live: invoices and change requests
}

// Stages in which the vendor edits the onboarding form.
export const FORM_STAGES = [STAGES.draft, STAGES.returned]
// Stages in which the vendor can follow the progress of their application. A returned one also shows there ("Correction
// Required", with the reviewer's remarks); its home is still the form, as FORM_STAGES is checked first.
export const WAITING_STAGES = [STAGES.makerReview, STAGES.checkerReview, STAGES.agreementSigned, STAGES.approved, STAGES.rejected, STAGES.changeRequested, STAGES.returned]

// Stages whose home is /agreement: being prepared, waiting for the signature, signed.
export const AGREEMENT_STAGES = [STAGES.approved, STAGES.agreement, STAGES.agreementSigned]

export function homeForStage(stage) {
  if (stage === STAGES.active) return '/home'
  if (AGREEMENT_STAGES.includes(stage)) return '/agreement'
  if (FORM_STAGES.includes(stage)) return '/request-vendor'
  if (WAITING_STAGES.includes(stage)) return '/application-status'
  return '/'
}
