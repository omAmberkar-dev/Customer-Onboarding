import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { AlertCircle, ArrowLeft, ArrowRight, Check } from 'lucide-react'
import AppShell from '../components/layout/AppShell'
import PageContainer from '../components/layout/PageContainer'
import Button from '../components/common/Button'
import Loader from '../components/common/Loader'
import Modal from '../components/common/Modal'
import FormProgress from '../components/vendor-request/FormProgress'
import StepAside, { ProgressStrip } from '../components/vendor-request/StepAside'
import { sectionDone, sectionStatus, stepSections } from '../utils/formSections'
import ContactDetails from '../components/vendor-request/ContactDetails'
import VendorInformation from '../components/vendor-request/VendorInformation'
import DematDetails from '../components/vendor-request/DematDetails'
import AddressDetails from '../components/vendor-request/AddressDetails'
import KeyIndividuals from '../components/vendor-request/KeyIndividuals'
import { missingForPeople, roleOf } from '../utils/keyIndividuals'
import BankDetails from '../components/vendor-request/BankDetails'
import ReviewRequest from '../components/vendor-request/ReviewRequest'
import ReturnedBanner from '../components/vendor-request/ReturnedBanner'
import SupportingDocuments from '../components/vendor-request/SupportingDocuments'
import DocumentPreview from '../components/vendor-request/DocumentPreview'
import { documentPreviewItems, fileKey } from '../utils/documentPreview'
import { documentTypes, slotKey, splitSlot, typeMeta } from '../data/documentTypes'
import useVendorRequest from '../hooks/useVendorRequest'
import useAuth from '../hooks/useAuth'
import useFieldRules from '../hooks/useFieldRules'
import useIdentityVerification from '../hooks/useIdentityVerification'
import useDematVerification from '../hooks/useDematVerification'
import { FORM_STEPS, PAN_TAKEN_MESSAGE, STEP_FIELDS } from '../utils/constants'
import { KEY_BY_FORM_FIELD, buildFlags, editableNamesOf, isWholeReturn, stepOfFlag } from '../utils/rejectionFields'
import { conflictMessage } from '../utils/conflictMessage'
import { STAGES } from '../utils/stages'
import { isValidPhone } from '../data/countryCodes'
import { BIRTH_MISMATCH_MESSAGE, isIndividual, mandatoryDocumentKeys, mandatoryDocumentsMessage, udyamApplies } from '../data/vendorTypes'
import { FlagsContext } from '../context/flags-context'
import useAutosave from '../hooks/useAutosave'
import { checkPanExists, deleteMyDocument, getMyDocumentsWithStatus, saveOnboardingDraft, submitOnboarding, uploadVendorDocuments } from '../api/vendorApi'
import '../components/vendor-request/vendorRequest.css'

const GST_MANAGED_FIELDS = ['vendorLegalName', 'registeredAddress1', 'registeredState', 'registeredPostalCode']
const normalise = (value) => String(value ?? '').trim()
// How each verified number is named in "Verify your ... to continue".
const VERIFY_LABELS = { PAN: 'PAN', GSTIN: 'GSTIN', AADHAAR: 'Aadhaar Number', UDYAM: 'Udyam Registration Number', BANK: 'Bank Account Number' }
const documentLabel = (key) => documentTypes.find((type) => type.key === key)?.label || key

// The vendor's onboarding application. A new vendor fills it in after signing up (progress is saved to their account
// as they go); a vendor whose application was returned sees the flagged fields highlighted, with the reasons.
// Laid out as LAS Central's Customer Creation Request (vendorRequest.css): a header, the step bar, the step's cards
// and a footer of actions.
export default function VendorRequestPage() {
  const navigate = useNavigate()
  const { profile, logout, refreshProfile } = useAuth()
  const returned = profile.stage === STAGES.returned
  const rejection = returned ? profile.rejection : null
  // Earlier returns that were corrected and resubmitted, when the server sends them (top level, or on the open return).
  const correctionHistory = returned ? [profile.correction_history, rejection?.correction_history].find(Array.isArray) || [] : []

  const form = useVendorRequest(profile)
  const { register, watch, getValues, setValue, setError, clearErrors, trigger, handleSubmit, initialValues, formState: { errors } } = form
  const fieldRules = useFieldRules()
  const flagDefs = useMemo(() => buildFlags(rejection, fieldRules), [rejection, fieldRules])
  const hasFlags = Object.keys(flagDefs.fields).length + Object.keys(flagDefs.documents).length > 0
  // No item on the return: the whole application is back, every customer-editable field and every document is open (see isWholeReturn).
  const wholeReturn = returned && isWholeReturn(rejection)
  const editableNames = useMemo(() => editableNamesOf(wholeReturn ? rejection : null), [wholeReturn, rejection])

  const [step, setStep] = useState(1)
  const [attempted, setAttempted] = useState(false)
  const [saving, setSaving] = useState(false)
  const [savedAt, setSavedAt] = useState(null)
  const [submitting, setSubmitting] = useState(false)
  const [submitError, setSubmitError] = useState('')
  const [exitOpen, setExitOpen] = useState(false)
  const [panTaken, setPanTaken] = useState(false)
  const [checkingPan, setCheckingPan] = useState(false)
  const [checkingDuplicates, setCheckingDuplicates] = useState(false)
  const [gstLockedFields, setGstLockedFields] = useState(GST_MANAGED_FIELDS)
  // The GSTIN verification lives here, not in step 1, so it is still shown as verified when you come back to that step.
  // A saved GSTIN with its details filled in was verified earlier, so it starts out verified.
  const [gstLookup, setGstLookup] = useState(() => ({
    loading: false,
    gstin: profile.gstin && profile.vendor_legal_name ? String(profile.gstin).trim().toUpperCase() : '',
    message: 'GSTIN Verified. Details Are Locked.',
  }))
  // New files picked in this session ({ [typeKey]: File[] }), and what is already uploaded for the application.
  const [documents, setDocuments] = useState({})
  const [existingDocuments, setExistingDocuments] = useState({})
  const [previewId, setPreviewId] = useState(null)
  // A picked file goes to storage straight away. `documents` then only holds the files that are not uploaded yet (uploading or failed);
  // `uploadState` is { [fileKey]: { status: 'uploading' | 'failed', error } }. Uploads of one type run one after another.
  const [uploadState, setUploadState] = useState({})
  const [uploadedTypes, setUploadedTypes] = useState([])
  const uploadChain = useRef({})
  const listSeq = useRef(0) // numbers the uploaded-list answers so a late, older one can be ignored
  const appliedSeq = useRef(0)
  const uploading = Object.values(uploadState).some((entry) => entry.status === 'uploading')
  const previewItems = useMemo(() => documentPreviewItems(documents, existingDocuments), [documents, existingDocuments])
  // Flagged items the vendor checked and says are correct as entered: form field names, and `doc:<type>` for documents.
  const [confirmed, setConfirmed] = useState(() => new Set())

  const values = watch()
  // Progress is also saved in the background a moment after the vendor stops typing. It pauses while a manual save or the submit runs.
  const autosave = useAutosave({
    value: values,
    save: saveOnboardingDraft,
    enabled: !saving && !submitting && !exitOpen,
    onSaved: () => setSavedAt(new Date()),
  })
  const identity = useIdentityVerification(values, returned ? initialValues : null, !returned)
  const demat = useDematVerification(form)
  const contactReady = isValidPhone(values.vendorPhoneCode, values.vendorPhone)

  // A registered MSME gives no CIN, whatever the customer type (2026-11-16): one left over from before the MSME status changed
  // is dropped, unless the reviewer flagged it (then the field stays and the vendor can fix it). A hidden Udyam number is not
  // validated and the backend drops it on submit (clear_hidden_msme_fields), so switching back and forth keeps what was typed.
  useEffect(() => {
    if (values.cin && udyamApplies(values.msmeStatus) && !flagDefs.fields.cin) setValue('cin', '', { shouldDirty: true })
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [values.msmeStatus])
  const currentFields = STEP_FIELDS[step - 1] || []
  const errorCount = currentFields.filter((name) => errors[name]).length
  const declarationsComplete = values.accurateDeclaration && values.termsDeclaration

  // Whether document storage is configured: without it nothing can be uploaded, so no document is held to be mandatory.
  const [storageConfigured, setStorageConfigured] = useState(true)
  // The document list (what is uploaded, and the checklist of groups for the legal entity type) is kept in memory and read lazily:
  //   - once when the form opens (a resumed or returned application already has documents, and the sections' status needs them),
  //   - in the background as soon as step 1 is saved (its people and legal entity type decide the checklist), so it is ready by the time
  //     the Documents step opens,
  //   - again when the Documents step is opened, and after a document is uploaded or removed.
  // It is NOT read again just because a field changed: the checklist held for another entity type is simply not used until its own list arrives.
  const [checklist, setChecklist] = useState(null)
  const [docState, setDocState] = useState({ blocking: false, entity: null }) // `entity`: whom the held checklist was read for; `blocking`: the Documents step waiting for its list
  const inflightLoad = useRef(null) // { entity, promise }: a read of the same list already under way is joined, not repeated
  const entityNow = () => {
    const current = getValues()
    return current.vendorType === 'Organization' && current.legalEntityType ? current.legalEntityType : ''
  }
  // Puts one answer in memory, unless a later read or a removal has already put something newer there.
  const applyDocuments = (result, entity, seq) => {
    if (seq < appliedSeq.current) return
    appliedSeq.current = seq
    setExistingDocuments(result.documents || {})
    setStorageConfigured(result.storageConfigured !== false)
    setChecklist(result.checklist || null)
    setDocState((current) => ({ ...current, entity }))
  }
  const loadDocuments = ({ force = false } = {}) => {
    const entity = entityNow()
    if (!force && inflightLoad.current?.entity === entity) return inflightLoad.current.promise
    const mine = ++listSeq.current
    const promise = Promise.resolve(getMyDocumentsWithStatus(entity))
      .then((result) => { if (result) applyDocuments(result, entity, mine) })
      .catch(() => {})
      .finally(() => {
        if (inflightLoad.current?.promise === promise) inflightLoad.current = null
      })
    inflightLoad.current = { entity, promise }
    return promise
  }
  useEffect(() => {
    loadDocuments()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])
  // The Documents step reads the list afresh each time it is opened (the people saved on step 1 each get a KYC section of their own), and shows
  // a skeleton for the list until the answer is in. A read already under way (the one started when step 1 was saved) is joined, not repeated.
  useEffect(() => {
    if (step !== 3) return
    setDocState((current) => ({ ...current, blocking: true }))
    loadDocuments().finally(() => setDocState((current) => ({ ...current, blocking: false })))
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [step])
  // The checklist belongs to one legal entity type: it is used only while the form still holds that type. Until its own list has
  // arrived there is no checklist, and the Documents step shows a skeleton instead of another type's groups.
  const entityKey = values.vendorType === 'Organization' && values.legalEntityType ? values.legalEntityType : ''
  const activeChecklist = entityKey && docState.entity === entityKey ? checklist : null
  const documentsLoading = step === 3 && docState.blocking

  // The mandatory documents (LAS, 2026-11-11 and 2026-11-15): the PAN card, and the Aadhaar card unless an Organization. Only an
  // uploaded file counts. Once the customer tried to go on without them, the slots and the alert say which are missing, until
  // they are uploaded. A draft is never held back for them.
  const requiredDocuments = storageConfigured ? mandatoryDocumentKeys(values.vendorType, values.legalEntityType) : []
  // An Organization with a legal entity type also needs that entity's own documents and each key individual's KYC (the checklist's
  // base and keyIndividuals groups; the server checks the same at submit). `missingSlots` is what the checklist still lacks.
  const entitySlots = storageConfigured && activeChecklist
    ? (activeChecklist.missingSlots || []).filter((slot) => (slot.kind === 'base' || slot.kind === 'keyIndividuals') && !slot.optional) : []
  const missingDocuments = [
    ...requiredDocuments.filter((key) => !existingDocuments[key]?.length),
    ...entitySlots.filter((slot) => slot.type).map((slot) => slotKey(slot.type, slot.holder)),
  ].filter((key, index, all) => all.indexOf(key) === index)
  const shownRequired = [...requiredDocuments, ...((storageConfigured && activeChecklist ? activeChecklist.groups || [] : [])
    .filter((group) => group.kind === 'base' && !group.optional).flatMap((group) => (group.mode === 'all' ? group.items.map((item) => slotKey(item.type, group.holder)) : [])))]
  const entityProblems = entitySlots.map((slot) => (slot.kind === 'keyIndividuals' ? `${slot.groupTitle}: ${slot.label}` : slot.label))
  const [documentsTried, setDocumentsTried] = useState(false)
  // The partners, directors, co-parceners or trustees (an Organization whose legal entity type has them): complete before moving past step 1.
  const peopleApply = values.vendorType === 'Organization' && Boolean(roleOf(values.legalEntityType))
  const peopleMissing = peopleApply ? missingForPeople(values.legalEntityType, values.keyIndividuals || []) : []
  const [peopleTried, setPeopleTried] = useState(false)
  const basicLabels = requiredDocuments.filter((key) => !existingDocuments[key]?.length && !entitySlots.some((slot) => slot.type === key && !slot.holder)).map(documentLabel)
  const documentsBlocked = missingDocuments.length > 0 || entitySlots.length > 0
  const documentsProblem = documentsBlocked ? mandatoryDocumentsMessage([...basicLabels, ...entityProblems]) : ''

  // --- Returned application: where each flagged item stands --------------------------------------------------
  const fieldChanged = (name) => (name === 'vendorPhone'
    ? normalise(values.vendorPhone) !== normalise(initialValues.vendorPhone) || values.vendorPhoneCode !== initialValues.vendorPhoneCode
    : normalise(values[name]) !== normalise(initialValues[name]))

  const flags = {}
  Object.entries(flagDefs.fields).forEach(([name, def]) => {
    flags[name] = { ...def, status: confirmed.has(name) ? 'confirmed' : fieldChanged(name) || def.fixed ? 'changed' : 'open' }
  })
  const documentFlags = {}
  Object.entries(flagDefs.documents).forEach(([type, def]) => {
    documentFlags[type] = { ...def, status: confirmed.has(`doc:${type}`) ? 'confirmed' : documents[type]?.length || uploadedTypes.includes(type) || def.fixed ? 'changed' : 'open' }
  })

  const flaggedItems = [
    ...Object.entries(flags).map(([name, flag]) => ({ key: name, name, label: flag.label, remarks: flag.remarks, status: flag.status, step: stepOfFlag(name, false), document: false })),
    ...Object.entries(documentFlags).map(([type, flag]) => ({ key: `doc:${type}`, name: type, label: documentLabel(type), remarks: flag.remarks, status: flag.status, step: stepOfFlag(type, true), document: true })),
  ].sort((a, b) => a.step - b.step)
  const unresolvedCount = flaggedItems.filter((item) => item.status === 'open').length
  const flaggedSteps = [...new Set(flaggedItems.filter((item) => item.status === 'open').map((item) => item.step))]

  const flagsContext = useMemo(() => ({
    flags,
    restrict: returned,
    editable: editableNames,
    allDocuments: wholeReturn,
    confirm: (name) => setConfirmed((current) => new Set(current).add(name)),
    unconfirm: (name) => setConfirmed((current) => { const next = new Set(current); next.delete(name); return next }),
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }), [JSON.stringify(flags), returned, editableNames, wholeReturn])

  const confirmDocument = (type) => setConfirmed((current) => new Set(current).add(`doc:${type}`))
  const unconfirmDocument = (type) => setConfirmed((current) => { const next = new Set(current); next.delete(`doc:${type}`); return next })

  // Takes the vendor to a flagged field: the right step first, then scroll to it and draw the eye with a short pulse.
  const pendingFocus = useRef(null)
  // `reveal: false` only draws the eye, leaving the screen where it is (so the Correction Required banner stays in view).
  const focusItem = useCallback((item, reveal = true) => {
    const element = document.getElementById(item.document ? `doc-${item.name}` : item.name)
    if (!element) return false
    if (reveal) {
      element.scrollIntoView({ behavior: 'smooth', block: 'center' })
      if (!item.document) element.focus({ preventScroll: true })
    }
    element.classList.add('flag-pulse')
    setTimeout(() => element.classList.remove('flag-pulse'), 1500)
    return true
  }, [])

  const goToItem = (item, reveal = true) => {
    if (item.step !== step) {
      pendingFocus.current = { item, reveal }
      setStep(item.step)
    } else {
      focusItem(item, reveal)
    }
  }

  useEffect(() => {
    if (!pendingFocus.current) return
    const { item, reveal } = pendingFocus.current
    pendingFocus.current = null
    setTimeout(() => focusItem(item, reveal), 80)
  }, [step, focusItem])

  // A returned application opens on the first step that has something flagged, scrolled to the first open item.
  const startedRef = useRef(false)
  useEffect(() => {
    if (startedRef.current || !hasFlags) return
    startedRef.current = true
    const first = flaggedItems.find((item) => item.status === 'open') || flaggedItems[0]
    if (first) goToItem(first, false)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [hasFlags])

  // --- Saving ---------------------------------------------------------------------------------------------------
  const dropPending = (type, files) => {
    const keys = files.map((file) => fileKey(type, file))
    setDocuments((current) => {
      const left = (current[type] || []).filter((file) => !files.includes(file))
      const next = { ...current }
      if (left.length > 0) next[type] = left
      else delete next[type]
      return next
    })
    setUploadState((current) => {
      const next = { ...current }
      keys.forEach((key) => delete next[key])
      return next
    })
  }

  const uploadFiles = (type, files) => {
    const keys = files.map((file) => fileKey(type, file))
    setUploadState((current) => ({ ...current, ...Object.fromEntries(keys.map((key) => [key, { status: 'uploading' }])) }))
    const multiple = typeMeta(splitSlot(type).type).max > 1
    const run = async () => {
      try {
        await uploadVendorDocuments(profile.vendor_id, { [type]: files }, { append: multiple })
      } catch {
        // The new file could not be uploaded: nothing was replaced in SAP, so the document that was there stays, and the picked file is
        // dropped from the list without an error (there is nothing extra to show).
        setUploadState((current) => Object.fromEntries(Object.entries(current).filter(([key]) => !keys.includes(key))))
        dropPending(type, files)
        return
      }
      // The row keeps showing "Uploading…" until the refreshed uploaded list is ready; then the two are swapped in ONE update
      // (these state changes are batched), so there is never a moment with neither row.
      // One read brings both the uploaded list and the checklist (what the upload satisfied), so nothing is asked twice.
      const mine = ++listSeq.current
      const entity = entityNow()
      let result = null
      for (let attempt = 0; attempt < 2 && !result; attempt += 1) result = await Promise.resolve(getMyDocumentsWithStatus(entity)).catch(() => null)
      if (result) {
        applyDocuments(result, entity, mine) // a late older answer never overwrites a newer one
      } else {
        // The file is stored but the list could not be read: show it from what we know rather than losing the row.
        const fresh = { ...existingDocuments }
        const known = files.map((file) => ({ type: splitSlot(type).type, holder: splitSlot(type).holder, original_name: file.name, size: file.size }))
        fresh[type] = multiple ? [...(existingDocuments[type] || []), ...known] : known
        if (mine >= appliedSeq.current) { appliedSeq.current = mine; setExistingDocuments(fresh) }
      }
      setUploadedTypes((current) => (current.includes(type) ? current : [...current, type]))
      dropPending(type, files)
    }
    uploadChain.current[type] = (uploadChain.current[type] || Promise.resolve()).then(run)
  }

  // A file the vendor picked (already checked for type and size by the slot): kept in the row and uploaded now.
  const pickDocuments = (type, incoming) => {
    const multiple = typeMeta(splitSlot(type).type).max > 1
    if (!multiple) setUploadState((current) => Object.fromEntries(Object.entries(current).filter(([key]) => !key.startsWith(`${type}:`))))
    setDocuments((current) => ({ ...current, [type]: multiple ? [...(current[type] || []), ...incoming] : incoming }))
    uploadFiles(type, incoming)
  }
  const removePicked = (type, file) => dropPending(type, [file])
  const retryUpload = (type, file) => uploadFiles(type, [file])

  const lockGstFields = (fields) => {
    setGstLockedFields((current) => [...new Set([...current, ...fields])])
  }

  // Saves the form (and any newly picked documents) to the vendor's account. Throws on failure.
  // Nothing is sent when nothing changed since the last save (the autosave, an earlier Continue or Save draft).
  const persist = async () => {
    const toSave = getValues()
    if (!autosave.isDirty(toSave)) return false
    await saveOnboardingDraft(toSave)
    autosave.markSaved(toSave)
    setSavedAt(new Date())
    return true
  }

  const saveAndExit = async () => {
    setSaving(true)
    try {
      await persist()
      logout()
      navigate('/', { replace: true })
    } catch (err) {
      setExitOpen(false)
      setSubmitError(conflictMessage(err, 'Unable to Save Your Progress, So You Were Not Logged Out.'))
    } finally {
      setSaving(false)
    }
  }

  // A new step starts at its top: the page on a phone, the form's own scrolling body on a large screen.
  const bodyRef = useRef(null)
  const toTop = () => {
    window.scrollTo({ top: 0, behavior: 'smooth' })
    bodyRef.current?.scrollTo?.({ top: 0, behavior: 'smooth' })
  }

  const nextStep = async () => {
    setAttempted(true)
    setSubmitError('')
    const valid = await trigger(currentFields, { shouldFocus: true })
    if (!valid) return


    if (step === 1) {
      if (peopleMissing.length) {
        setPeopleTried(true)
        setTimeout(() => document.getElementById('key-individuals')?.scrollIntoView?.({ behavior: 'smooth', block: 'center' }), 0)
        return
      }
      if (identity.pendingOn(1).length) {
        setSubmitError(`Verify your ${identity.pendingOn(1).map((service) => VERIFY_LABELS[service]).join(', ')} to continue.`)
        return
      }
      // An Individual's date of birth, when given (optional since 2026-11-17), must be the one on the Aadhaar record (LAS,
      // 2026-11-02). Not yet checked with this date: the Aadhaar is checked again, quietly, with it.
      if (identity.enabled && isIndividual(values.vendorType) && String(values.dateOfBirth || '').trim()) {
        let check = identity.birthDateCheck(values.dateOfBirth)
        if (check === 'unknown') {
          setCheckingDuplicates(true)
          try {
            const result = await identity.verify('AADHAAR', { silent: true })
            check = !result ? 'unknown' : result.birth_date_match === false ? 'mismatch' : 'checked'
          } finally {
            setCheckingDuplicates(false)
          }
        }
        if (check === 'mismatch') {
          setError('dateOfBirth', { type: 'manual', message: BIRTH_MISMATCH_MESSAGE }, { shouldFocus: true })
          return
        }
        if (check === 'unknown') {
          setSubmitError('The Date of Birth Could Not Be Checked Against the Aadhaar Record Right Now. Please Try Again.')
          return
        }
      }
      setCheckingDuplicates(true)
      try {
        const normalizedPan = values.pan.trim().toUpperCase()
        // A PAN already answered (as it was typed, or by an earlier Continue) is not asked about again while it stays the same.
        const panExists = normalizedPan === form.takenRef.current.panChecked ? form.takenRef.current.pan === normalizedPan : await checkPanExists(normalizedPan)
        setPanTaken(panExists)
        form.takenRef.current = { ...form.takenRef.current, pan: panExists ? normalizedPan : '', panChecked: normalizedPan }
        if (panExists) {
          setError('pan', { type: 'manual', message: PAN_TAKEN_MESSAGE })
          return
        }
        clearErrors('pan')
      } catch (err) {
        setSubmitError(err?.message && err.message !== 'Failed to verify PAN' ? err.message : 'PAN Availability Could Not Be Verified. Please Try Again.')
        return
      } finally {
        setCheckingDuplicates(false)
      }
    }
    if (step === 3 && documentsBlocked) {
      setDocumentsTried(true)
      setTimeout(() => document.querySelector('[data-missing]')?.scrollIntoView?.({ behavior: 'smooth', block: 'center' }), 0)
      return
    }

    // Every step saves what has been entered so far, so the vendor can leave and pick up where they stopped.
    setSaving(true)
    let saved = false
    try {
      saved = await persist()
    } catch (err) {
      setSubmitError(conflictMessage(err, 'Unable to Save Your Progress. Please Try Again.'))
      return
    } finally {
      setSaving(false)
    }
    // Step 1 decides the document list (legal entity type, people): read it into memory now, while the next step is still being shown, so it is
    // ready when the Documents step opens. Not again if nothing was saved and the list held already belongs to this entity type.
    if (step === 1 && (saved || docState.entity !== entityNow())) loadDocuments()
    setAttempted(false)
    setStep((current) => Math.min(current + 1, 4))
    toTop()
  }

  const previousStep = () => {
    setAttempted(false)
    setStep((current) => Math.max(current - 1, 1))
    toTop()
  }

  // A click on the step list: back to an earlier step freely, on to the next one through Continue's checks.
  // Any step can be opened, the next one included: nothing is held back by the checks of the steps before it. Submitting still needs everything.
  const goToStep = (target) => {
    if (target === step) return
    setAttempted(false)
    setStep(target)
    toTop()
  }

  // Everything the request needs before it can be sent: every section of the customer, address and people, and the documents.
  const outstandingSections = [...stepSections(1, values), ...stepSections(3, values)]
    .filter((section) => !sectionDone(sectionStatus(section.key, values, { documentsMissing: missingDocuments })))
  const readyToSubmit = outstandingSections.length === 0

  const submitRequest = handleSubmit(async (data) => {
    if (!declarationsComplete || unresolvedCount > 0 || !readyToSubmit) return
    if (identity.blocked) {
      setSubmitError(`Go Back and Verify the ${identity.pending.map((service) => VERIFY_LABELS[service]).join(', ')} You Entered.`)
      return
    }
    if (peopleMissing.length) {
      setPeopleTried(true)
      setStep(1)
      toTop()
      return
    }
    if (documentsBlocked) {
      setDocumentsTried(true)
      setStep(3)
      toTop()
      return
    }
    setSubmitting(true)
    setSubmitError('')
    try {
      // Documents already went up when they were picked; a file that failed stays marked in its row until the vendor retries it.
      const confirmedKeys = [...confirmed].map((key) => (key.startsWith('doc:') ? `doc_${key.slice(4)}` : KEY_BY_FORM_FIELD[key])).filter(Boolean)
      await submitOnboarding(data, confirmedKeys)
      await refreshProfile()
      navigate('/application-status', { replace: true, state: { submitted: true } })
    } catch (err) {
      setSubmitError(conflictMessage(err, 'Failed to Submit Your Application. Please Try Again.'))
      setSubmitting(false)
    }
  }, () => setAttempted(true))

  const renderStep = () => {
    const props = { register, errors, watch, setValue, setError, clearErrors, lockedFields: gstLockedFields, takenRef: form.takenRef }
    if (step === 1) {
      return (
        <div className="vr-stack">
          <ContactDetails {...props} verifiedPhone={{ number: initialValues.vendorPhone, code: initialValues.vendorPhoneCode }} serverVerified={profile.phone_verified} />
          <VendorInformation
            {...props}
            disabled={!contactReady}
            gstLookup={gstLookup}
            setGstLookup={setGstLookup}
            onPanTakenChange={setPanTaken}
            onPanCheckingChange={setCheckingPan}
            onGstLookupSuccess={lockGstFields}
            identity={identity}
          />
          <AddressDetails {...props} />
          {peopleApply && (
            <KeyIndividuals
              entityType={values.legalEntityType}
              people={values.keyIndividuals || []}
              onChange={(next) => setValue('keyIndividuals', next, { shouldDirty: true })}
              tried={peopleTried}
            />
          )}
        </div>
      )
    }
    if (step === 2) {
      return (
        <div className="vr-stack">
          <BankDetails {...props} identity={identity} lockedFields={['ifsc', 'bankName', 'branchName', 'accountHolderName']} />
          <DematDetails {...props} disabled={!contactReady} demat={demat} />
        </div>
      )
    }
    if (step === 3) {
      return (
        <div className="vr-stack">
          <SupportingDocuments
            documents={documents}
            onPick={pickDocuments}
            onRemovePicked={removePicked}
            onRetry={retryUpload}
            uploadState={uploadState}
            uploading={uploading}
            existing={existingDocuments}
            onDeleteExisting={async (type, file) => {
              const mine = ++listSeq.current
              const left = await deleteMyDocument(type, file.blob_name)
              if (mine >= appliedSeq.current) { appliedSeq.current = mine; setExistingDocuments(left) }
              loadDocuments({ force: true }) // the checklist changes with what is uploaded: the row is gone at once, the groups follow
            }}
            onPreview={setPreviewId}
            flags={documentFlags}
            onConfirm={confirmDocument}
            onUnconfirm={unconfirmDocument}
            required={shownRequired}
            checklist={activeChecklist}
            loading={documentsLoading}
            people={values.keyIndividuals}
            missing={documentsTried ? missingDocuments : []}
          />
        </div>
      )
    }
    return (
      <ReviewRequest
        values={values}
        documents={documents}
        existingDocuments={existingDocuments}
        onPreview={setPreviewId}
        register={register}
        setValue={setValue}
        errors={errors}
        onEdit={(target) => setStep(target)}
        onBack={previousStep}
        submitting={submitting || uploading}
        declarationsComplete={declarationsComplete}
        readyToSubmit={readyToSubmit}
        isResubmission={returned}
        unresolvedCount={unresolvedCount}
        requiredDocuments={requiredDocuments}
      />
    )
  }

  const heading = returned ? 'Correct Your Application' : 'Request Customer Account'

  return (
    <FlagsContext.Provider value={flagsContext}>
      <AppShell backTo="/" onBack={() => setExitOpen(true)}>
        <PageContainer wide className="vendor-workspace h-full">
          <section className="vendor-workspace__card vr-screen" aria-label={heading}>
            <header className="vr-head">
              <div className="min-w-0">
                <h1>{heading}</h1>
                <p>{FORM_STEPS[step - 1].longTitle} · Fields Marked With an Asterisk Are Required.</p>
              </div>
              {autosave.status === 'error' ? (
                <p className="vr-saved warn" role="status">Couldn&apos;t Save Your Progress Yet, Trying Again…</p>
              ) : savedAt && (
                <p className="vr-saved" role="status">
                  <Check size={13} /> Progress Saved at {savedAt.toLocaleTimeString('en-IN', { hour: 'numeric', minute: '2-digit', timeZone: 'Asia/Kolkata' })}
                </p>
              )}
                <ProgressStrip step={step} values={values} documentsMissing={[...basicLabels, ...entityProblems]} documentsDone={Math.max(0, new Set([...shownRequired, ...missingDocuments]).size - missingDocuments.length)} />
            </header>

            <FormProgress currentStep={step} flaggedSteps={flaggedSteps} onSelect={goToStep} />
            <div className="vr-layout">
            <StepAside step={step} flaggedSteps={flaggedSteps} onSelect={goToStep} values={values} documentsMissing={[...basicLabels, ...entityProblems]} documentsDone={Math.max(0, new Set([...shownRequired, ...missingDocuments]).size - missingDocuments.length)} />
            <form className="vr-form" onSubmit={submitRequest} noValidate>
              <div ref={bodyRef} className="vr-body">
                {rejection &&<ReturnedBanner rules={fieldRules} rejection={rejection} whole={wholeReturn} items={flaggedItems} onGo={(item) => goToItem(item)} history={correctionHistory} />}
                {attempted && errorCount > 0 && (
                  <div role="alert" className="vr-alert">
                    <AlertCircle size={16} />
                    <span><b>Please Review This Step.</b> {errorCount} {errorCount === 1 ? 'field needs' : 'fields need'} your attention before you continue.</span>
                  </div>
                )}
                {submitError && (
                  <div role="alert" className="vr-alert">
                    <AlertCircle size={16} />
                    <span><b>Something Went Wrong.</b> {submitError}</span>
                  </div>
                )}
                {documentsTried && documentsProblem && step >= 3 && (
                  <div role="alert" className="vr-alert">
                    <AlertCircle size={16} />
                    <span><b>Mandatory Documents Missing.</b> {documentsProblem}</span>
                  </div>
                )}

                {renderStep()}
              </div>

              {step !== 4 && (
                <footer className="vr-foot">
                  <div className="vr-foot-actions">
                    {step > 1 && <Button type="button" variant="secondary" className="vr-btn" onClick={previousStep}><ArrowLeft size={16} /> Back</Button>}
                    <Button
                      type="button"
                      className="vr-btn"
                      onClick={nextStep}
                      disabled={saving || uploading || checkingDuplicates || checkingPan || panTaken || (step === 1 && (identity.pendingOn(1).length > 0 || demat.loading))}
                    >
                      {saving || checkingDuplicates || checkingPan ? <><Loader /> {saving ? 'Saving...' : 'Checking...'}</> : <>{step === 3 ? 'Review Request' : 'Continue'} <ArrowRight size={16} /></>}
                    </Button>
                  </div>
                </footer>
              )}
            </form>
            {/* Container B: the static illustration. Its own column on the right, outside the form's scrolling area, so it never moves
                with the form. Decorative: pointer-events none; hidden below 1101px. */}
            {/* The cutout (person, desk, laptop, chair, plants; no backdrop). On the documents step it folds away to nothing, so the list and
                the preview take the whole width there (.vr-art.is-collapsed). The full picture with its backdrop is public/vr-office-illustration.png. */}
            <div className={`vr-art${step === 3 ? ' is-collapsed' : ''}`} aria-hidden="true">
              <img src="/vr-office-cutout.png" alt="" draggable={false} />
            </div>

            </div>
          </section>
        </PageContainer>
        <Modal
          open={exitOpen}
          onClose={() => setExitOpen(false)}
          onConfirm={saveAndExit}
          busy={saving}
          busyLabel="Saving…"
          title="Save and Log Out?"
          description="Your Progress Is Saved to Your Account. Log in Again Any Time to Pick Up Where You Left Off."
          cancelLabel="Keep Editing"
          confirmLabel="Save and Log Out"
          confirmVariant="primary"
        />
        <DocumentPreview items={previewItems} activeId={previewId} onChange={setPreviewId} onClose={() => setPreviewId(null)} />
      </AppShell>
    </FlagsContext.Provider>
  )
}
