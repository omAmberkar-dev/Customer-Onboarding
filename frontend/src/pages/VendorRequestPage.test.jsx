// @vitest-environment jsdom
import { afterEach, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest'
import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import AppRoutes from '../routes/AppRoutes'
import * as api from '../api/vendorApi'

/*
 * The customer request form (/request-vendor) in its LAS layout, through the real route: the step's cards, the step bar
 * and footer, a returned application in correction mode (banner, remarks, flagged fields, values kept, Resubmit for
 * review, earlier corrections), and that what the form hands the API on submit is unchanged. Every backend call is a
 * stub; only the pure mapping of a stored record onto the form's values (toFormValues) runs as written.
 */
vi.mock('../api/vendorApi', async (importOriginal) => {
  const actual = await importOriginal()
  return Object.fromEntries(Object.entries(actual).map(([name, value]) => [name, typeof value === 'function' && name !== 'toFormValues' ? vi.fn() : value]))
})

// Isolated test data in the shape of GET /vendors/me: a customer with every required detail saved.
const SAVED = {
  vendor_id: 84, email: 'neekhat@example.test', contact_no: '+919876543210',
  vendor_legal_name: 'Osprey Security Solutions Private Limited', vendor_type: 'Organization', legal_entity_type: 'Sole proprietorship', year_established: '2014', currency: 'INR',
  registration_number: 'U74999MH2014PTC123456', msme_status: 'Not registered', udyam_number: null, assigned_rm: null,
  gstin: '27AABCO1234F1Z5', pan: 'AABCO1234F', aadhaar_no: null, cin: 'U74999MH2014PTC123456',
  demat_id: null, dp_id: null, bo_id: null, depository: null,
  street: '12 Marine Drive', city: 'Mumbai', district: 'Mumbai', region: 'Maharashtra', postal_code: '400020',
  account_holder_name: 'Osprey Security Solutions', bank_name: 'HDFC Bank', branch_name: 'Fort', bank_account_no: '123456789012', ifsc_code: 'HDFC0001234',
}
const DRAFT = { ...SAVED, stage: 'draft', rejection: null }
const PAN_CARD = { type: 'pan', original_name: 'pan.pdf', blob_name: 'vendor_84/pan_a.pdf', size: 10 }
// An Organization's GST registration certificate is mandatory too (2026-11-25).
const GST_CARD = { type: 'gstin', original_name: 'gst.pdf', blob_name: 'vendor_84/gstin_a.pdf', size: 10 }
const AADHAAR_CARD = { type: 'aadhaar', original_name: 'aadhaar.pdf', blob_name: 'vendor_84/aadhaar_a.pdf', size: 10 }
// An Individual (LAS, 2026-11-02): an Aadhaar number and a date of birth instead of a year of establishment.
const PERSON = { ...DRAFT, vendor_type: 'Individual', year_established: null, aadhaar_no: '234567890123', date_of_birth: '1990-04-12' }
const REJECTION = {
  rejection_id: 7, round_no: 2, rejected_by_role: 'checker', rejected_at: '2026-11-03T10:00:00',
  overall_remark: 'The bank details do not match the cancelled cheque.',
  items: [
    { item_id: 1, field_key: 'vendor_legal_name', field_label: 'Legal Name', remark: 'Does not match PAN: Check the spelling', fixed: false },
    { item_id: 2, field_key: 'ifsc_code', field_label: 'IFSC code', remark: 'Does not match bank proof: Cheque shows HDFC0000060', fixed: false },
    { item_id: 3, field_key: 'other', field_label: 'Other', remark: 'Upload a clearer PAN card', fixed: false },
  ],
}
const RETURNED = { ...SAVED, stage: 'returned', rejection: REJECTION }
const HISTORY = [
  {
    rejection_id: 5, round_no: 1, rejected_by_role: 'maker', rejected_at: '2026-10-20T10:00:00', resubmitted_at: '2026-10-22T09:00:00',
    overall_remark: 'Please add the GSTIN.', items: [{ item_id: 9, field_key: 'gstin', field_label: 'GSTIN', remark: 'Missing', fixed: true }],
  },
]

// What the form holds for SAVED: the values handed to saveOnboardingDraft / submitOnboarding. The form has no
// registration number field any more, so it is not handed on; the backend writes only the fields it is sent
// (onboarding._onboarding_values), so a saved registration number is kept, not cleared.
const FORM_VALUES = {
  vendorEmail: 'neekhat@example.test', vendorPhoneCode: '+91', vendorPhone: '9876543210',
  vendorLegalName: 'Osprey Security Solutions Private Limited', vendorType: 'Organization', legalEntityType: 'Sole proprietorship', keyIndividuals: [], dateOfBirth: '', yearEstablished: '2014', currency: 'INR',
  msmeStatus: 'Not registered', udyamNumber: '', assignedRm: '',
  gstin: '27AABCO1234F1Z5', pan: 'AABCO1234F', aadhaar: '', cin: 'U74999MH2014PTC123456',
  dematId: '', dpId: '', boId: '', depository: '',
  registeredAddress1: '12 Marine Drive', registeredCity: 'Mumbai', registeredDistrict: 'Mumbai', registeredState: 'Maharashtra', registeredPostalCode: '400020',
  accountHolderName: 'Osprey Security Solutions', bankName: 'HDFC Bank', branchName: 'Fort', accountNumber: '123456789012', confirmAccountNumber: '123456789012', ifsc: 'HDFC0001234',
}

// Under a full parallel run the form's checks (PAN availability, saving) can take longer than Testing Library's 1 s default.
const SLOW = { timeout: 8000 }

async function renderForm(profile) {
  api.getVendorProfile.mockResolvedValue(profile)
  sessionStorage.setItem('vendor-onboarding-auth', JSON.stringify({ email: profile.email, vendor_id: profile.vendor_id, token: 't' }))
  await act(async () => { render(<MemoryRouter initialEntries={['/request-vendor']}><AppRoutes /></MemoryRouter>) })
  await screen.findByRole('list', { name: /^Step \d of 4$/ }, SLOW)
}
const stepBar = () => screen.getByRole('list', { name: /^Step \d of 4$/ })
const currentStep = () => within(stepBar()).getAllByRole('listitem').find((item) => item.getAttribute('aria-current') === 'step')
const button = (name) => screen.getByRole('button', { name })
const footer = () => within(document.querySelector('.vr-foot'))
async function click(element) { await act(async () => { fireEvent.click(element) }) }
// Continue from the current step, once the form allows it, and wait for the next step to show.
async function continueTo(title) {
  // While the PAN's availability is checked the button says so, so it is looked for until it reads Continue.
  const next = await screen.findByRole('button', { name: /^(Continue|Review Request)/ }, SLOW)
  await waitFor(() => expect(next.disabled).toBe(false), SLOW)
  await click(next)
  await waitFor(() => expect(currentStep().textContent).toContain(title), SLOW)
}
// Picks an option in one of the form's dropdowns (SelectMenu).
async function choose(label, option) {
  await click(screen.getByRole('combobox', { name: label }))
  await click(screen.getByRole('option', { name: option }))
}
// Ticks both declarations; the terms are accepted from inside the policy, after reading to its end.
async function acceptDeclarations() {
  await click(screen.getByRole('checkbox', { name: /Provided Information Is Accurate/ }))
  await click(screen.getByRole('checkbox', { name: /I Agree to the/ }))
  const dialog = screen.getByRole('dialog', { name: 'Terms and Policies' })
  await act(async () => { fireEvent.scroll(dialog.querySelector('[tabindex="0"]')) })
  await click(within(dialog).getByRole('button', { name: /Yes, I Agree/ }))
}

beforeAll(() => {
  Element.prototype.scrollIntoView = vi.fn()
  window.scrollTo = vi.fn()
})
beforeEach(() => {
  api.getMyDocuments.mockResolvedValue({})
  // The PAN card is uploaded (mandatory for every customer); an Organization needs no Aadhaar card.
  api.getMyDocumentsWithStatus.mockResolvedValue({ documents: { pan: [PAN_CARD], gstin: [GST_CARD] }, storageConfigured: true })
  api.saveOnboardingDraft.mockResolvedValue({})
  api.submitOnboarding.mockResolvedValue({})
  api.checkPanExists.mockResolvedValue(false)
  api.verifyIdentity.mockResolvedValue({ verified: true, message: 'Verified.' })
  api.lookupPincode.mockResolvedValue(null)
  api.getMyNotifications.mockResolvedValue({ items: [], unread: 0, readState: true, unavailable: [] })
  api.getRenewal.mockResolvedValue(null)
  api.getMyAgreements.mockResolvedValue([])
  // LoginPage asks for a security code on opening (an effect): answered, so a page that shows it never throws.
  api.getLoginCaptcha.mockResolvedValue({ captcha_id: 'captcha-1', image: '' })
  // A document previewed is fetched as a file (usePreviewFile), answered here too.
  api.fetchMyDocumentBlob.mockResolvedValue(new Blob(['%PDF'], { type: 'application/pdf' }))
})
afterEach(() => { cleanup(); sessionStorage.clear(); vi.clearAllMocks() })

describe('Customer request form', () => {
  it('lays out step 1 as LAS does: the step bar, the titled cards and the footer actions', async () => {
    await renderForm(DRAFT)
    expect(screen.getByRole('heading', { level: 1, name: 'Request Customer Account' })).toBeTruthy()
    expect(within(stepBar()).getAllByRole('listitem').map((item) => item.textContent)).toEqual(['1Customer', '2Bank', '3Documents', '4Review'])
    expect(currentStep().textContent).toContain('Customer')
    for (const name of ['Contact Details', 'Customer Information', 'Registered Address']) {
      expect(screen.getByRole('region', { name })).toBeTruthy()
    }
    expect(within(screen.getByRole('region', { name: 'Customer Information' })).getByLabelText(/^Customer Legal Name/).value).toBe(FORM_VALUES.vendorLegalName)
    expect(button('Save Draft')).toBeTruthy()
    expect(await screen.findByRole('button', { name: /^Continue/ }, SLOW)).toBeTruthy()
    expect(footer().queryByRole('button', { name: /Back/ })).toBeNull()
    expect(screen.queryByRole('region', { name: 'Correction Required' })).toBeNull()
  })

  it('shows each step’s cards in turn, and hands the API the same values on save and submit', async () => {
    await renderForm(DRAFT)
    // The address is part of the customer details, on the first step.
    expect(screen.getByRole('region', { name: 'Registered Address' })).toBeTruthy()
    await continueTo('Bank')
    expect(api.checkPanExists).toHaveBeenCalledWith('AABCO1234F')
    // Nothing was changed since the draft was loaded, so Continue sends nothing (a changed form is saved: see the tests on saving below).
    expect(api.saveOnboardingDraft).not.toHaveBeenCalled()
    expect(footer().getByRole('button', { name: /Back/ })).toBeTruthy()
    expect(screen.getByRole('region', { name: 'Bank Details' })).toBeTruthy()
    expect(screen.getByRole('region', { name: 'Demat Account Details' })).toBeTruthy()
    await continueTo('Documents')
    expect(screen.getByRole('region', { name: 'Upload Supporting Documents' })).toBeTruthy()
    await continueTo('Review')
    for (const name of ['Customer Details', 'Bank Details', 'Demat Account Details', 'Supporting Documents', 'Confirm Declarations']) {
      expect(screen.getByRole('region', { name })).toBeTruthy()
    }
    // The review step keeps its actions with the declarations, as LAS's does.
    expect(screen.queryByRole('button', { name: 'Save Draft' })).toBeNull()
    const send = button(/Send Request/)
    expect(send.disabled).toBe(true)
    await acceptDeclarations()
    expect(send.disabled).toBe(false)
    await click(send)
    await waitFor(() => expect(api.submitOnboarding).toHaveBeenCalledTimes(1), SLOW)
    expect(api.submitOnboarding).toHaveBeenCalledWith({ ...FORM_VALUES, accurateDeclaration: true, termsDeclaration: true }, [])
  })
})

describe('Correction mode (a returned application)', () => {
  it('says Correction Required with the checker’s remark and every item, and highlights the flagged fields', async () => {
    await renderForm(RETURNED)
    expect(screen.getByRole('heading', { level: 1, name: 'Correct Your Application' })).toBeTruthy()
    const banner = screen.getByRole('region', { name: 'Correction Required' })
    expect(within(banner).getByRole('heading', { name: 'Correction Required' })).toBeTruthy()
    expect(within(banner).getByText(/Returned by the checker on 3 Nov 2026 · Round 2/)).toBeTruthy()
    expect(within(banner).getByText('The bank details do not match the cancelled cheque.')).toBeTruthy()
    const items = within(within(banner).getByRole('list', { name: 'Items to Correct' })).getAllByRole('listitem')
    expect(items.map((item) => item.textContent)).toEqual([
      expect.stringContaining('Legal NameDoes not match PAN: Check the spelling'),
      expect.stringContaining('IFSC codeDoes not match bank proof: Cheque shows HDFC0000060'),
      expect.stringContaining('OtherUpload a clearer PAN card'),
    ])
    expect(within(banner).getByText(/2 of 2 still to fix/)).toBeTruthy()
    // No earlier returns were sent, so none are shown.
    expect(within(banner).queryByText(/Earlier corrections/)).toBeNull()

    // It opens on the first step with something flagged; the flagged field is marked and keeps what was entered.
    expect(currentStep().textContent).toContain('Customer')
    const legalName = screen.getByLabelText(/^Customer Legal Name/)
    expect(legalName.value).toBe(FORM_VALUES.vendorLegalName)
    expect(legalName.className).toContain('app-field--flagged')
    expect(screen.getByLabelText(/^MSME Status/).className).not.toContain('app-field--flagged')
    // Only what LAS's Required Changes name can be edited (2026-11-25): the flagged field is open, every other one is read-only.
    expect(screen.getByLabelText(/^MSME Status/).className).toContain('app-field--locked')
    expect(screen.getAllByText('Needs your attention')).toHaveLength(1)
    expect(within(stepBar()).getAllByRole('listitem').filter((item) => item.className.includes('flagged')).map((item) => item.textContent))
      .toEqual(['1Customerhas items to correct', '2Bankhas items to correct'])

    // Fix takes the customer to the field's step, where it is marked too and still holds its value.
    await click(within(banner).getByRole('button', { name: 'Fix IFSC code' }))
    await waitFor(() => expect(currentStep().textContent).toContain('Bank'), SLOW)
    const ifsc = screen.getByLabelText(/^IFSC Code/)
    expect(ifsc.value).toBe('HDFC0001234')
    expect(ifsc.className).toContain('app-field--flagged')
    expect(ifsc.readOnly).toBe(false) // the field LAS asked about is editable ...
    expect(screen.getByLabelText(/Account Holder Name/).className).toContain('app-field--locked') // ... the ones it did not are read-only
    expect(screen.getByLabelText(/Account Holder Name/).value).toBe('Osprey Security Solutions')
  })

  it('lists earlier corrections collapsed when the server sends them', async () => {
    await renderForm({ ...RETURNED, correction_history: HISTORY })
    const banner = screen.getByRole('region', { name: 'Correction Required' })
    const history = within(banner).getByText(/Earlier corrections \(1\)/).closest('details')
    expect(history.open).toBe(false)
    expect(within(history).getByText(/Returned by the maker on 20 Oct 2026 · Round 1/)).toBeTruthy()
    expect(within(history).getByText('Resubmitted on 22 Oct 2026')).toBeTruthy()
    expect(within(history).getByText('“Please add the GSTIN.”')).toBeTruthy()
    expect(within(history).getByText('GSTIN — Missing')).toBeTruthy()
  })

  it('resubmits for review once every item is fixed or confirmed, with the same payload and confirmed fields', async () => {
    await renderForm(RETURNED)
    // The legal name is confirmed as entered; the IFSC is corrected.
    await click(button('This is correct as entered'))
    expect(screen.getByText(/Marked as correct as entered/)).toBeTruthy()
    await continueTo('Bank')
    await act(async () => { fireEvent.change(screen.getByLabelText(/^IFSC Code/), { target: { value: 'HDFC0000060' } }) })
    expect(screen.getByText(/Updated. It will be checked again/)).toBeTruthy()
    await continueTo('Documents')
    await continueTo('Review')
    expect(screen.queryByRole('button', { name: /Send Request/ })).toBeNull()
    const resubmit = button(/Resubmit to LAS/)
    await acceptDeclarations()
    expect(resubmit.disabled).toBe(false)
    await click(resubmit)
    await waitFor(() => expect(api.submitOnboarding).toHaveBeenCalledTimes(1), SLOW)
    expect(api.submitOnboarding).toHaveBeenCalledWith(
      { ...FORM_VALUES, ifsc: 'HDFC0000060', accurateDeclaration: true, termsDeclaration: true },
      ['vendor_legal_name'],
    )
  })

  it('keeps Resubmit for review closed while a flagged item is still open', async () => {
    await renderForm(RETURNED)
    await continueTo('Bank')
    await continueTo('Documents')
    await continueTo('Review')
    await acceptDeclarations()
    expect(button(/Resubmit to LAS/).disabled).toBe(true)
    expect(screen.getByText(/2 items sent back by our team are still waiting/)).toBeTruthy()
    // The values still to correct are marked on the review too.
    const review = screen.getByRole('region', { name: 'Customer Details' })
    expect(within(review).getByText('Legal Name').closest('div').className).toContain('flagged')
    expect(within(review).getByText('MSME Status').closest('div').className).not.toContain('flagged')
    // The hidden Transaction Currency is neither asked for nor listed.
    expect(screen.queryByLabelText(/Transaction Currency/)).toBeNull()
    expect(within(review).queryByText('Currency')).toBeNull()
  })
})

// A return with no items sends the whole application back: every detail the customer normally edits is open, documents included.
describe('Whole-application return (a round with no items)', () => {
  const WHOLE = {
    rejection_id: 8, round_no: 3, rejected_by_role: 'checker', rejected_at: '2026-11-05T10:00:00', whole_application: true, items: [],
    overall_remark: 'Several details look inconsistent. Please review everything.',
    editable_fields: [
      { field_key: 'district', field_label: 'District', section: 'Customer' },
      { field_key: 'vendor_legal_name', field_label: 'Legal Name', section: 'Customer' },
      { field_key: 'ifsc_code', field_label: 'IFSC code', section: 'Bank' },
    ],
  }
  const WHOLE_RETURNED = { ...SAVED, stage: 'returned', rejection: WHOLE }

  it('shows the remark, who returned it and when, and says the whole application can be edited', async () => {
    await renderForm(WHOLE_RETURNED)
    const banner = screen.getByRole('region', { name: 'Correction Required' })
    expect(within(banner).getByText(/Returned by the checker on 5 Nov 2026 · Round 3/)).toBeTruthy()
    expect(within(banner).getByText('Several details look inconsistent. Please review everything.')).toBeTruthy()
    expect(within(banner).getByText(/Your whole application was returned/)).toBeTruthy()
    expect(within(banner).queryByRole('list', { name: 'Items to Correct' })).toBeNull()
  })

  it('opens every editable field and keeps the others read-only', async () => {
    await renderForm(WHOLE_RETURNED)
    expect(screen.getByLabelText(/^District/).className).not.toContain('app-field--locked')
    // The legal name is filled from the GSTIN (GST_MANAGED_FIELDS), so it stays read-only even though it is listed: it is not a field the customer normally edits.
    expect(screen.getByLabelText(/^Customer Legal Name/).className).toContain('app-field--locked')
    // City is not among the fields the customer may edit, so it stays read-only.
    expect(screen.getByLabelText(/^City/).className).toContain('app-field--locked')
  })

  it('resubmits without any flagged item to fix, and still lists the earlier corrections', async () => {
    await renderForm({ ...WHOLE_RETURNED, correction_history: HISTORY })
    expect(within(screen.getByRole('region', { name: 'Correction Required' })).getByText(/Earlier corrections \(1\)/)).toBeTruthy()
    await continueTo('Bank')
    await continueTo('Documents')
    await continueTo('Review')
    await acceptDeclarations()
    const resubmit = button(/Resubmit to LAS/)
    expect(resubmit.disabled).toBe(false)
    await click(resubmit)
    await waitFor(() => expect(api.submitOnboarding).toHaveBeenCalledTimes(1), SLOW)
  })
})

describe('LAS’s current customer-type and document rules', () => {
  it('asks an Organization for its GSTIN and year of establishment, and holds the request back without the PAN card', async () => {
    api.getMyDocumentsWithStatus.mockResolvedValue({ documents: {}, storageConfigured: true })
    await renderForm(DRAFT)
    const info = within(screen.getByRole('region', { name: 'Customer Information' }))
    expect(info.getByText('GSTIN').parentElement.textContent).toContain('*')
    // The year is chosen from a picker, never typed: its box is a button showing the year.
    expect(info.getByLabelText(/^Year of Establishment/).textContent).toContain('2014')
    expect(info.queryByLabelText(/^Date of Birth/)).toBeNull()
    await continueTo('Bank')
    await continueTo('Documents')
    const docs = screen.getByRole('region', { name: 'Upload Supporting Documents' })
    // The mandatory types are marked * in the list (PAN and GST certificate, for an Organization).
    expect(within(docs).getAllByLabelText('Mandatory')).toHaveLength(2)
    expect(within(docs).getAllByLabelText('Mandatory').map((m) => m.closest('[role="row"]').textContent).join('|')).toMatch(/PAN Card.*GST Registration Certificate/)
    await click(button(/^Review Request/))
    expect(currentStep().textContent).toContain('Documents')
    expect(screen.getByText('Attach the PAN Card and the GST Registration Certificate to continue: they are mandatory.')).toBeTruthy()
    expect(within(docs).getByText('The PAN Card is mandatory. Attach it to continue.')).toBeTruthy()
    // No Aadhaar card is asked of an Organization.
    expect(within(docs).queryByText(/Aadhaar Card is mandatory/)).toBeNull()
    expect(api.submitOnboarding).not.toHaveBeenCalled()
  })

  it('asks an Individual for a date of birth and the Aadhaar card too, and sends the date of birth', async () => {
    api.getMyDocumentsWithStatus.mockResolvedValue({ documents: { pan: [PAN_CARD], gstin: [GST_CARD] }, storageConfigured: true })
    await renderForm(PERSON)
    const info = within(screen.getByRole('region', { name: 'Customer Information' }))
    expect(info.getByLabelText(/^Date of Birth/).value).toBe('1990-04-12')
    expect(info.queryByLabelText(/^Year of Establishment/)).toBeNull()
    await continueTo('Bank')
    expect(api.verifyIdentity).toHaveBeenCalledWith('AADHAAR', '234567890123', expect.objectContaining({ date_of_birth: '1990-04-12' }))
    expect(api.saveOnboardingDraft).not.toHaveBeenCalled() // nothing changed since it was loaded
    await continueTo('Documents')
    await click(button(/^Review Request/))
    expect(screen.getByText('Attach the Aadhaar Card to continue: it is mandatory.')).toBeTruthy()
    expect(currentStep().textContent).toContain('Documents')
  })

  it('lets an Individual with the PAN card and the Aadhaar card through to the review, showing the date of birth', async () => {
    api.getMyDocumentsWithStatus.mockResolvedValue({ documents: { pan: [PAN_CARD], aadhaar: [AADHAAR_CARD] }, storageConfigured: true })
    await renderForm(PERSON)
    await continueTo('Bank')
    await continueTo('Documents')
    await continueTo('Review')
    const review = within(screen.getByRole('region', { name: 'Customer Details' }))
    expect(review.getByText('Date of Birth')).toBeTruthy()
    expect(review.queryByText('Year of Establishment')).toBeNull()
  })

  it('keeps an Individual on the first step while the date of birth does not match the Aadhaar record', async () => {
    api.verifyIdentity.mockImplementation(async (service) => (service === 'AADHAAR' ? { verified: true, message: 'Verified.', birth_date_match: false } : { verified: true, message: 'Verified.' }))
    await renderForm(PERSON)
    const next = await screen.findByRole('button', { name: /^Continue/ }, SLOW)
    await waitFor(() => expect(next.disabled).toBe(false), SLOW)
    await click(next)
    expect(await screen.findByText('The date of birth does not match the Aadhaar record', {}, SLOW)).toBeTruthy()
    expect(currentStep().textContent).toContain('Customer')
    expect(api.saveOnboardingDraft).not.toHaveBeenCalled()
  })

  it('shows only the field the MSME status calls for, an Organization included (2026-11-16)', async () => {
    await renderForm(DRAFT)
    const info = within(screen.getByRole('region', { name: 'Customer Information' }))
    const cin = () => info.queryByLabelText(/^CIN/)
    const udyam = () => info.queryByLabelText(/^MSME \/ Udyam Registration Number/)
    // Not registered: the CIN only, required.
    expect(cin().getAttribute('aria-required')).toBe('true')
    expect(udyam()).toBeNull()
    // Registered: the Udyam number only, required, and no CIN, even for an Organization.
    await choose(/^MSME Status/, 'Registered')
    expect(cin()).toBeNull()
    expect(udyam().getAttribute('aria-required')).toBe('true')
    await click(await screen.findByRole('button', { name: /^Continue/ }, SLOW))
    expect(await screen.findByText('Udyam registration number is required', {}, SLOW)).toBeTruthy()
    expect(currentStep().textContent).toContain('Customer')
    await act(async () => { fireEvent.change(udyam(), { target: { value: 'UDYAM-MH-12-1234567' } }) })
    await continueTo('Bank')
    // The CIN left from before is dropped, not sent.
    expect(api.saveOnboardingDraft).toHaveBeenLastCalledWith(expect.objectContaining({ msmeStatus: 'Registered', udyamNumber: 'UDYAM-MH-12-1234567', cin: '' }))
    // Not applicable: back to the CIN only, required again.
    await click(footer().getByRole('button', { name: /Back/ }))
    await choose(/^MSME Status/, 'Not applicable')
    const info2 = within(screen.getByRole('region', { name: 'Customer Information' }))
    expect(info2.queryByLabelText(/^MSME \/ Udyam Registration Number/)).toBeNull()
    expect(info2.getByLabelText(/^CIN/).getAttribute('aria-required')).toBe('true')
    await click(await screen.findByRole('button', { name: /^Continue/ }, SLOW))
    expect(await screen.findByText('CIN is required', {}, SLOW)).toBeTruthy()
    expect(currentStep().textContent).toContain('Customer')
  })

  it('lets a registered MSME Organization submit without a CIN', async () => {
    await renderForm({ ...DRAFT, msme_status: 'Registered', udyam_number: 'UDYAM-MH-12-1234567', cin: null })
    expect(within(screen.getByRole('region', { name: 'Customer Information' })).queryByLabelText(/^CIN/)).toBeNull()
    await continueTo('Bank')
    await continueTo('Documents')
    await continueTo('Review')
    const review = within(screen.getByRole('region', { name: 'Customer Details' }))
    expect(review.getByText('Udyam No.')).toBeTruthy()
    expect(review.queryByText('CIN')).toBeNull()
    await acceptDeclarations()
    await click(button(/Send Request/))
    await waitFor(() => expect(api.submitOnboarding).toHaveBeenCalledTimes(1), SLOW)
    expect(api.submitOnboarding).toHaveBeenCalledWith(expect.objectContaining({ vendorType: 'Organization', msmeStatus: 'Registered', udyamNumber: 'UDYAM-MH-12-1234567', cin: '' }), [])
  })

  it('makes the Aadhaar card mandatory again when an Organization switches to Individual', async () => {
    await renderForm(DRAFT)
    const info = within(screen.getByRole('region', { name: 'Customer Information' }))
    await choose(/^Customer Type/, 'Individual')
    await act(async () => { fireEvent.change(info.getByLabelText(/^Aadhaar Number/), { target: { value: '2345 6789 0123' } }) })
    await act(async () => { fireEvent.change(info.getByLabelText(/^Date of Birth/), { target: { value: '1990-04-12' } }) })
    // No Verify button: the Aadhaar number is checked on its own once it is complete.
    expect(screen.queryByRole('button', { name: /^Verify/ })).toBeNull()
    await waitFor(() => expect(api.verifyIdentity).toHaveBeenCalledWith('AADHAAR', '234567890123', expect.anything()), SLOW)
    await continueTo('Bank')
    await continueTo('Documents')
    const docs = screen.getByRole('region', { name: 'Upload Supporting Documents' })
    await click(button(/^Review Request/))
    expect(currentStep().textContent).toContain('Documents')
    expect(screen.getByText('Attach the Aadhaar Card to continue: it is mandatory.')).toBeTruthy()
    // The slot's own note shows for the type selected in the list: the Aadhaar card is selected to see it.
    await click(within(docs).getAllByRole('row').find((row) => row.textContent.includes('Aadhaar Card')))
    expect(within(docs).getByText('The Aadhaar Card is mandatory. Attach it to continue.')).toBeTruthy()
    expect(api.submitOnboarding).not.toHaveBeenCalled()
  })

  it('does not hold the request back for documents when document storage is not configured', async () => {
    api.getMyDocumentsWithStatus.mockResolvedValue({ documents: {}, storageConfigured: false })
    await renderForm(DRAFT)
    await continueTo('Bank')
    await continueTo('Documents')
    await continueTo('Review')
  })
})

describe('saving and reading the documents lazily', () => {
  const editDistrict = async (value) => {
    const district = within(screen.getByRole('region', { name: 'Registered Address' })).getByLabelText(/^District/)
    await act(async () => { fireEvent.change(district, { target: { value } }) })
  }

  it('saves on Continue only what changed, and reads the document list into memory as soon as step 1 is saved', async () => {
    await renderForm(DRAFT)
    await waitFor(() => expect(api.getMyDocumentsWithStatus).toHaveBeenCalledTimes(1)) // once, when the form opens
    await editDistrict('Thane')
    await continueTo('Bank')
    expect(api.saveOnboardingDraft).toHaveBeenCalledTimes(1)
    expect(api.saveOnboardingDraft).toHaveBeenLastCalledWith(expect.objectContaining({ registeredDistrict: 'Thane' }))
    // The list was asked for again right after the save (for the entity type the form holds), not on every keystroke.
    await waitFor(() => expect(api.getMyDocumentsWithStatus).toHaveBeenCalledTimes(2))
    expect(api.getMyDocumentsWithStatus).toHaveBeenLastCalledWith('Sole proprietorship')
    // Back and on again with nothing changed: no second save.
    await click(footer().getByRole('button', { name: /Back/ }))
    await continueTo('Bank')
    expect(api.saveOnboardingDraft).toHaveBeenCalledTimes(1)
    // PAN availability is not asked again for the same PAN.
    expect(api.checkPanExists).toHaveBeenCalledTimes(1)
  })

  it('reads the list again when the Documents step opens, with a skeleton until it arrives', async () => {
    await renderForm(DRAFT)
    await continueTo('Bank')
    let answer
    api.getMyDocumentsWithStatus.mockReturnValueOnce(new Promise((resolve) => { answer = resolve }))
    const before = api.getMyDocumentsWithStatus.mock.calls.length
    await continueTo('Documents')
    expect(api.getMyDocumentsWithStatus.mock.calls.length).toBe(before + 1)
    expect(screen.getByText('Loading the documents to collect…')).toBeTruthy()
    expect(screen.queryByRole('table', { name: 'Documents to Collect' })).toBeNull()
    await act(async () => { answer({ documents: { pan: [PAN_CARD] }, storageConfigured: true }) })
    expect(screen.queryByText('Loading the documents to collect…')).toBeNull()
    expect(screen.getByRole('table', { name: 'Documents to Collect' })).toBeTruthy()
  })
})