/*
 * LAS's own New loan application and New drawdown forms, in the portal (human, 2026-11-16: "replicate the new
 * sanction creation form and the new drawdown creation form exactly as they are in LAS, even the dropdowns;
 * the only field that differs is the customer: I am the customer, so my name passes from here. The customer
 * fills the form here, it sits with the maker, the maker passes it to the checker").
 *
 * src/las/src is LAS's code, copied as it is (forms/workflowForms.js, CollateralLines, FeeCharges,
 * DrawdownCollateral, components/Form, Modal, Combo…; regenerate the styles with scripts/las-forms-css.mjs).
 * This file is the portal's stand-in for LAS's ModalHost (its form case) and for the workspace those forms
 * read; only these differ from LAS:
 *   - the Customer: LAS's portal option (workflowForms.js portalProposal) offers only the signed-in
 *     customer's business partner, picked and fixed; LAS forces it again on save;
 *   - the save: through the portal's backend to LAS's own proposalCreate / drawdownRequest, which LAS runs
 *     for this customer (it then sits with LAS's maker, then its checker, as any application or drawdown);
 *     no "Initiate Pledging" from here: that is the maker's step in LAS;
 *   - the drawdown's end date: 36 months from the drawdown start date (human, 2026-11-16), worked out, not typed.
 */
import React, { useEffect, useMemo, useRef, useState } from 'react'
import './las-forms.css'
import './las-forms-portal.css'
import { Form } from './src/components/Form.jsx'
import { Modal } from './src/components/Modal.jsx'
import { TooltipLayer } from './src/components/Tooltip.jsx'
import { workflowForms } from './src/forms/workflowForms.js'
import { nf } from './src/forms/fields.js'
import { CALC_METHODS, FREQUENCIES, INTEREST_CATEGORIES, MONTH_END, REPAYMENT_TYPES, repaymentTypeName } from './src/pages/loans/drawdownCodes.js'
import { date } from './src/utils/format.js'
// The SAP product type of the product the customer picked (Term Loan 23A, Credit Line - Regular 23E, Tranche 23F), as LAS's own drawdown rule.
import { drawdownProductTypeOf, productOfDrawdownType } from './src/utils/productTypes.js'
import { getBusinessPartners, getCompanyCodes } from './src/api/endpoints.js'
import { getLasDrawdownContext, getMyDrawdowns, resubmitDrawdown, submitDrawdown, submitLasSanction } from '../api/vendorApi'
import { withEarlierDrawdowns } from '../utils/drawdowns'
import { OPEN_PROFILE_EVENT } from '../utils/events'
import { Bone, SkeletonFields, SkeletonRegion } from '../components/common/Skeleton'

// The company code LAS lends in: the same value as LAS's DEFAULT_COMPANY_CODE (Loans-Against-Securities src/utils/companyCode.js).
// A new loan application is always booked in it (SAP has no security deal or facility setup in any other company code).
const LENDING_COMPANY_CODE = '9990'

// The `details.code` of LAS's 409 when the customer's Demat (before a sanction) or Bank (before a drawdown) details are missing.
const DETAILS_MISSING = 'CUSTOMER_DETAILS_MISSING'

/* A drawdown's tenor in the portal (human, 2026-11-17): its end date is 36 months from its SANCTION's start date,
   capped at the sanction's own end date (LAS refuses a drawdown ending after its sanction); a day the end month lacks
   falls to its last day (29 Feb → 28 Feb). LAS works it out (src/utils/portalDrawdowns.js portalDrawdownEndDate) and
   sends it as the sanction's drawdownEndDate; this is the same rule, used only if LAS has not sent it. */
const DRAWDOWN_TENOR_MONTHS = 36
function endDateFor(start, sanctionEnd = '', months = DRAWDOWN_TENOR_MONTHS) {
  const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(String(start || '').slice(0, 10))
  if (!m) return ''
  const total = Number(m[2]) - 1 + months
  const year = Number(m[1]) + Math.floor(total / 12)
  const month = total % 12
  const last = new Date(Date.UTC(year, month + 1, 0)).getUTCDate()
  const end = `${year}-${String(month + 1).padStart(2, '0')}-${String(Math.min(Number(m[3]), last)).padStart(2, '0')}`
  const cap = String(sanctionEnd || '').slice(0, 10)
  return /^\d{4}-\d{2}-\d{2}$/.test(cap) && cap < '2999-12-31' && cap < end ? cap : end
}

/* LAS's ModalHost formSize: the sanction form's width for a data-entry form, small for a short one. */
const formSize = (modal) => {
  const inputs = modal.fields.filter((f) => f.type !== 'heading').length
  return modal.fields.some((f) => f.wide) || inputs > 3 ? 'form' : undefined
}

const SUBMIT = {
  proposalCreate: {
    label: 'Submit application',
    confirm: {
      title: 'Submit loan application',
      message: 'Your loan application goes to the LAS maker for review, then to the checker for approval. You can follow it on Application & Sanction.',
      ok: 'Submit application',
    },
  },
  drawdownRequest: { label: 'Submit drawdown request' },
}

/* Fees & Charges are the LAS maker's, never the customer's (human, 2026-11-16: "don't show fees and charges for the
   customer, show it in the maker of LAS"): the tab is left out of both forms here, and LAS ignores any fee the portal
   sends. The maker adds them in LAS (the application's Edit; the drawdown's own form). */
const withoutFees = (fields) => fields.filter((f) => f.name !== 'fees')

/*
 * The drawdown form's fields, as LAS builds them, with what the customer may not choose fixed (human, 2026-11-17):
 *   - Company code, Customer details, Sanction details: the sanction the request is on, shown as text, not dropdowns
 *     (they are still sent: LAS checks them against the customer's own sanctions);
 *   - Product category: left out of the portal's form (human, 2026-11-17); LAS takes it from the sanction;
 *   - Interest rate, Interest calc. method: the LAS maker's alone (set at Verify & forward); shown, never sent;
 *   - Drawdown end date: 36 months from the sanction's start date (LAS's figure), shown, sent, and recomputed by LAS.
 * `sanction` is the drawable sanction (LAS's form context shape) and `data` the whole context, for the names.
 */
const unpadded = (n) => String(n ?? '').trim().replace(/^0+(?=\d)/, '')
const READ_ONLY_TIP = 'Fixed for this drawdown request. It cannot be changed here.'
function portalDrawdownFields(fields, { sanction: p, data } = {}) {
  const customerName = (p?.customerId && (data?.customers || []).find((c) => c.id === p.customerId)?.name) || ''
  const fixed = {
    companyCode: { value: p?.companyCode || '', label: () => p?.companyCode || 'Not booked in SAP' },
    customerId: {
      value: p?.customerId || '',
      label: () => (p?.partner ? `${unpadded(p.partner)} – ${p.partnerDesc || customerName}` : customerName),
    },
    // The sanction number only: the customer's name is not repeated here (human, 2026-11-26).
    proposalId: { value: p?.id || '', label: () => unpadded(p?.sanctionNo) || p?.id || '' },
  }
  const calcLabel = CALC_METHODS.find((o) => o.value === String(p?.interestCalc ?? ''))?.label || ''
  return fields.filter((f) => f.name !== 'productId').map((f) => {
    if (fixed[f.name]) {
      const { value, label } = fixed[f.name]
      // The company code and the customer are not shown in the portal's popup (human, 2026-11-26): they are the customer's own and
      // fixed, but still sent with the request. The sanction is shown.
      return { ...f, type: undefined, options: undefined, then: undefined, compute: () => value || null, format: label, tip: READ_ONLY_TIP, hidden: f.name === 'proposalId' ? undefined : () => true }
    }
    if (f.name === 'rate')
      return {
        ...f,
        type: undefined,
        check: undefined,
        compute: () => (Number(p?.rate) > 0 ? Number(p.rate) : null),
        format: (n) => (n ? `${n}% p.a.` : 'Set by the LAS maker'),
        submit: false,
        tip: 'Set by the LAS maker when your request is verified. You cannot enter or change it.',
      }
    if (f.name === 'interestCalc')
      return {
        ...f,
        type: undefined,
        options: undefined,
        compute: () => calcLabel || null,
        format: (v) => v || 'Set by the LAS maker',
        submit: false,
        tip: 'Chosen by the LAS maker. You cannot select or change it.',
      }
    // The two dates take the width of the fields beside them (LAS sizes a date "sm"), so their captions stay on one
    // line and the inputs of the row line up.
    if (f.name === 'startDate') return { ...f, size: 'md' }
    if (f.name === 'endDate')
      return {
        ...f,
        type: undefined,
        size: 'md',
        check: undefined,
        // Follows the drawdown's own Start date as the customer picks it (compute gets the form's values): 36 months on, capped at the sanction's end.
        compute: (v) => endDateFor(v.startDate, p?.endDate) || null,
        format: (d) => date(d),
        tip: `${DRAWDOWN_TENOR_MONTHS} months from the drawdown's start date, or the sanction's end date if that is earlier. It updates when the start date changes and cannot be edited.`,
      }
    return f
  })
}

/* A returned request's terms as the form takes them. LAS stores a pick list's label ("Fixed", "Monthly", "ACT/365",
   "Bullet", "Yes") while the form's options are keyed by code ("1", "01", "3", "02", "01"; drawdownCodes.js), so a stored
   label would show as an empty pick and go back to LAS unchanged. Each label becomes its code; a value already a code,
   or one no list knows, is kept as it is. */
const CODED_TERMS = {
  interestCategory: INTEREST_CATEGORIES,
  frequency: FREQUENCIES,
  interestCalc: CALC_METHODS,
  repaymentType: REPAYMENT_TYPES.map((o) => ({ ...o, names: [o.label, repaymentTypeName(o.label)] })),
  monthEnd: [{ value: MONTH_END.yes, label: 'Yes' }, { value: MONTH_END.no, label: 'No' }],
}
function termsAsCodes(terms = {}) {
  const out = {}
  for (const [key, value] of Object.entries(terms)) {
    if (value === '' || value == null) continue
    const list = CODED_TERMS[key]
    const text = String(value).trim().toLowerCase()
    const hit = list?.find((o) => o.value === value || [o.label, ...(o.names || [])].some((n) => String(n).toLowerCase() === text))
    out[key] = hit ? hit.value : value
  }
  return out
}

/* What a new drawdown request opens with in the portal (human, 2026-11-19): Month end Yes, and a Product Type and
   Principal repayment type already picked, so the customer only types the amount. Each is a default the customer can
   still change. Bullet ("02") is a repayment type every product allows (config/product-types.json). A value the
   sanction already decides (an inherited Product Type) or a returned request carries is kept. */
const DRAWDOWN_DEFAULTS = { monthEnd: MONTH_END.yes, drawdownProduct: 'TERM_LOAN', repaymentType: '02' }
function withDrawdownDefaults(initial = {}) {
  const out = { ...initial }
  for (const [key, value] of Object.entries(DRAWDOWN_DEFAULTS)) if (out[key] == null || out[key] === '') out[key] = value
  return out
}

/* The New loan application's fields, as LAS builds them, with the customer's Purpose of loan (human, 2026-11-16) in
   at the bottom of the form (after the fees). SAP's application row has no field for it: LAS keeps it with
   the application's portal origin and shows it under "Applied through Portal" (portal-las-forms.mjs). */
const PURPOSE_MAX = 500
const purposeField = nf('purpose', 'Purpose of loan', {
  type: 'textarea',
  size: 'full',
  maxLength: PURPOSE_MAX,
  placeholder: 'What the loan is for, e.g. working capital for the business',
  tip: 'Tell the LAS maker what the loan is for. It is kept with your application.',
  requiredMessage: 'Enter the purpose of the loan.',
  check: (v) => {
    const text = String(v.purpose ?? '').trim()
    if (!text) return 'Enter the purpose of the loan.'
    return text.length < 3 ? 'Say a little more about what the loan is for (at least 3 characters).' : ''
  },
})
/* The Penal interest is LAS's (2026-11-17): 18% unless the LAS maker changes it in LAS (LAS
   src/utils/penalInterest.js DEFAULT_PENAL_INTEREST). The customer sees it and never edits it; LAS ignores
   any value sent from here (portal-las-forms.mjs formBody). */
const DEFAULT_PENAL_INTEREST = 18
const penalDisplay = (f) => ({
  ...f,
  type: undefined,
  check: undefined,
  default: undefined,
  placeholder: undefined,
  compute: () => `${DEFAULT_PENAL_INTEREST}%`,
  submit: false,
  tip: `Extra interest charged on overdue amounts: ${DEFAULT_PENAL_INTEREST}%, set by the lender. It cannot be edited here.`,
})
function portalSanctionFields(fields) {
  const shown = fields.map((f) => (f.name === 'penalCharges' ? penalDisplay(f) : f))
  if (!shown.some((f) => f.name === 'penalCharges') || shown.some((f) => f.name === 'purpose')) return shown
  // At the bottom of the form (human, 2026-11-26), after the fees.
  return [...shown, purposeField]
}

/* The workspace LAS's workflowForms reads (src/state/workspaceModel.js), for this customer only. */
function workspaceFor(data, form) {
  const proposals = data?.proposals || []
  return {
    data: { proposals, requests: data?.requests || [], drawingPower: data?.drawingPower || {}, products: data?.products || [], customers: data?.customers || [], collateral: [] },
    // As workspaceModel's drawableSanctions (LAS has already given only the drawable ones).
    drawableSanctions: proposals.filter((p) => p.stage >= 31 && p.stage <= 80 && !p.returned),
    customer: (id) => (data?.customers || []).find((c) => c.id === id),
    product: (id) => (data?.products || []).find((p) => p.id === id),
    security: () => undefined,
    facilityOptions: [],
    options: () => [],
    form,
    go: () => {},
    setModal: () => {},
    setTab: () => {},
  }
}

/*
 * One of LAS's two forms in its dialog.
 *   kind "sanction": LAS's New loan application (with the signed-in customer fixed)
 *   kind "drawdown": LAS's Request a drawdown, on `sanctionId` when given; `drawdown` (a returned request)
 *                    opens it filled in, and its save corrects that same request
 * onSaved(result) runs once LAS has it; onClose when it is closed without saving.
 */
// `onRefused(error)`: LAS refused the request as conflicting (409, e.g. one already pending), so the caller can reload
// what it shows; the form stays open with LAS's own message.
export function LasForm({ kind, sanctionId = '', drawdown = null, onSaved, onClose, onRefused }) {
  const [modal, setModal] = useState(null)
  const [problem, setProblem] = useState('')
  const [detailsKind, setDetailsKind] = useState('') // 'demat' | 'bank' after LAS refused for missing details
  const saving = useRef(false)
  // The sanction the drawdown is on and LAS's context, for the fixed fields (portalDrawdownFields).
  const drawdownCtx = useRef({})

  useEffect(() => {
    let live = true
    // workflowForms calls form(...) when a form is asked for: keep what it describes, to draw below.
    const form = (title, action, fields, initial = {}, extra = {}, after, columns, submit, confirm, size) =>
      live &&
      setModal({
        title,
        action,
        fields: withoutFees(action === 'drawdownRequest' ? portalDrawdownFields(fields, drawdownCtx.current) : action === 'proposalCreate' ? portalSanctionFields(fields) : fields),
        initial: action === 'drawdownRequest' ? withDrawdownDefaults(initial) : initial,
        extra,
        after,
        columns,
        submit,
        confirm,
        size,
      })
    const open = async () => {
      try {
        if (kind === 'sanction') {
          // The Customer list LAS gives holds only this customer: LAS's portal option picks and fixes it.
          const [partners, codes] = await Promise.all([getBusinessPartners(), getCompanyCodes()])
          const record = partners?.records?.[0]
          const partner = record?.partner
          if (!partner) throw new Error('Your customer record is not in SAP yet. Please try again once your onboarding is approved.')
          // LAS's list is all of SAP's company codes (0001, 0003, 1000, ... 9990), not one mapped to this customer, so the first record is
          // never right. The application is booked in the lending company code, picked from the list by that code; if the list lacks it
          // the form cannot be filled, and no other record stands in.
          const company = codes?.records?.find((c) => String(c.code).trim() === LENDING_COMPANY_CODE)
          if (!company) throw new Error('Your company code is not set up yet. Please try again shortly or contact your relationship manager.')
          workflowForms(workspaceFor(null, form)).portalProposal({
            initial: { partner, partnerName: record.name || '', customerType: record.customerType || '', companyCode: company.code, companyName: company.name || '' },
          })
        } else {
          // The customer's own drawdowns count too, so a further drawdown keeps its sanction's Product Type and offers no other (one being corrected excepted).
          const [context, mine] = await Promise.all([getLasDrawdownContext(), Promise.resolve().then(() => getMyDrawdowns()).catch(() => null)])
          // The product of each earlier drawdown SAP holds on a sanction (the portal's own list does not cover those raised in SAP): the form
          // keeps a later drawdown on that sanction to the same product, as LAS does for its own (2026-12-04).
          const sapRequests = (context?.drawdowns || []).filter((d) => d.productType && d.sanctionNo && String(d.status) !== '03').flatMap((d) => {
            const proposal = (context?.proposals || []).find((p) => String(p.sanctionNo || '').replace(/^0+(?=\d)/, '') === String(d.sanctionNo).replace(/^0+(?=\d)/, ''))
            const drawdownProduct = productOfDrawdownType(d.productType)?.key
            return proposal && drawdownProduct ? [{ id: `${d.companyCode}-${d.srNo}`, type: 'Drawdown', proposalId: proposal.id, status: 'Approved', terms: { drawdownProduct } }] : []
          })
          const withSap = sapRequests.length ? { ...context, requests: [...(context?.requests || []), ...sapRequests] } : context
          const data = withEarlierDrawdowns(withSap, mine?.drawdowns, drawdown?.id)
          const forms = workflowForms(workspaceFor(data, form))
          // The portal names a sanction "<company code>-<SrNo>", LAS's workspace "<company code>/<SrNo>".
          const wanted = String(drawdown?.sanctionId || sanctionId || '')
          const open = (data.proposals || []).filter((p) => p.stage >= 31 && p.stage <= 80 && !p.returned)
          // The request is always on one sanction (Customer, Company code and Sanction are fixed, not picked): the one
          // asked for, or the customer's only drawable one.
          const sanction = wanted ? open.find((p) => p.id === wanted || p.id.replace('/', '-') === wanted) : open.length === 1 ? open[0] : undefined
          if (!sanction)
            throw new Error(wanted ? 'This sanction cannot be drawn right now. Please refresh the page.' : 'Choose the sanction to draw on from the list of sanctions.')
          drawdownCtx.current = { sanction, data }
          forms.drawdown(sanction.id)
          // A returned request opens as it was sent, to be corrected (its own terms over the sanction's).
          if (drawdown?.terms && live)
            setModal((m) => (m ? { ...m, initial: { ...m.initial, ...termsAsCodes(drawdown.terms) } } : m))
        }
      } catch (e) {
        if (live) setProblem(e?.message || 'The form could not be opened. Please try again.')
      }
    }
    open()
    return () => {
      live = false
    }
  }, [kind, sanctionId, drawdown])

  const close = () => {
    if (!saving.current) onClose?.()
  }

  const submitForm = async (values) => {
    const body = { ...values, ...modal.extra }
    saving.current = true
    try {
      let result
      // A New loan application goes only to the sanction route. Before this branch was separate, the drawdown request ran after it too,
      // so the signed-agreement check on the drawdown route answered with its message even though the application had been sent.
      if (modal.action === 'proposalCreate') {
        result = (await submitLasSanction(body))?.application
      } else {
        // SAP's product type follows the product picked (the form's own 23A is only its starting value).
        // The sanction the form was opened on, when the form's own sanction value came through empty (it must never reach SAP blank).
        const sanctionId = body.proposalId || drawdownCtx.current?.sanction?.id || ''
        const drawdownBody = { ...body, sanctionId, productType: drawdownProductTypeOf(body.drawdownProduct) }
        if (drawdown?.id) result = (await resubmitDrawdown(drawdown.id, drawdownBody))?.drawdown
        else result = (await submitDrawdown(drawdownBody))?.drawdown
      }
      saving.current = false
      onSaved?.(result || null)
    } catch (e) {
      saving.current = false
      // LAS has no Demat / Bank details for this customer (409 CUSTOMER_DETAILS_MISSING): its words, and the relationship manager
      // line the backend adds, are the error the form shows. Not retried. The profile holds the Bank details, so offer to open them.
      const missing = e?.status === 409 && e.body?.details?.code === DETAILS_MISSING ? e.body.details : null
      setDetailsKind(missing?.kind || '')
      if (e?.status === 409) onRefused?.(e)
      throw e
    }
  }

  const openBankDetails = () => {
    close()
    window.dispatchEvent(new Event(OPEN_PROFILE_EVENT))
  }

  const sized = useMemo(() => (modal ? formSize(modal) : undefined), [modal])

  if (problem)
    return (
      <Modal title={kind === 'sanction' ? 'New Loan Application' : 'Request a drawdown'} wide="narrow" onClose={close}>
        <p role="alert" style={{ margin: 0 }}>{problem}</p>
      </Modal>
    )
  if (!modal)
    return (
      <Modal title={kind === 'sanction' ? 'New Loan Application' : 'Request a drawdown'} wide={kind === 'sanction' ? 'form' : undefined} onClose={close}>
        {/* The shape of the form while LAS is read: a few quiet blocks, no spinner and no line of text. */}
        <SkeletonRegion label="Loading the form…" className="grid gap-5 py-1">
          <Bone className="h-3 w-44" />
          <SkeletonFields count={kind === 'sanction' ? 3 : 4} className="grid gap-4 sm:grid-cols-3" />
          <Bone className="h-3 w-36" />
          <Bone className="h-24 w-full rounded-lg" />
          <SkeletonFields count={2} className="grid gap-4 sm:grid-cols-2" />
        </SkeletonRegion>
      </Modal>
    )
  const own = SUBMIT[modal.action] || {}
  return (
    <>
      <TooltipLayer />
      <Modal title={drawdown?.id ? 'Correct & resubmit drawdown' : modal.title} wide={modal.size || sized} art={/^proposal/.test(modal.action) ? 'approval' : undefined} onClose={close}>
        <Form
          fields={modal.fields}
          initial={modal.initial}
          columns={modal.columns}
          submit={drawdown?.id ? 'Resubmit drawdown request' : own.label || modal.submit}
          confirm={own.confirm}
          waiting="Waiting for LAS"
          onClose={close}
          onSubmit={submitForm}
        />
        {detailsKind === 'bank' && (
          <p style={{ margin: '12px 0 0' }}>
            <button type="button" onClick={openBankDetails}>Open Bank details</button>
          </p>
        )}
      </Modal>
    </>
  )
}
