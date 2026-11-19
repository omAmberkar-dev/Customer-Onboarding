// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { act, cleanup, fireEvent, render, screen, within } from '@testing-library/react'
import KycDocuments, { LAS_UNAVAILABLE } from './KycDocuments'
import { CHIPS, changeChip, documentRows } from './documentRows'
import * as api from '../../api/vendorApi'

/*
 * The KYC section of the Documents page: the documents LAS holds (In LAS, or Change pending while a request replaces one),
 * the uploaded ones LAS has not taken in yet (Pending transfer), the customer's document requests (Change pending /
 * Returned with our team's remark / Rejected / In LAS), view and download through the right route for each, and Request
 * document change (add, or Replace a LAS document) — refused in words after disbursement.
 */
vi.mock('../../api/vendorApi', async (importOriginal) => (await import('../../test/vendorApiMock')).mockVendorApi(await importOriginal(), {
  getMyDocuments: vi.fn(),
  getMyLasDocuments: vi.fn(),
  getMyDocumentTransfers: vi.fn(),
  getMyDocumentChanges: vi.fn(),
  requestDocumentChange: vi.fn(),
  fetchLasDocumentBlob: vi.fn(async () => new Blob(['%PDF'], { type: 'application/pdf' })),
  fetchMyDocumentBlob: vi.fn(async () => new Blob(['%PDF'], { type: 'application/pdf' })),
  fetchDocumentChangeBlob: vi.fn(async () => new Blob(['%PDF'], { type: 'application/pdf' })),
}))

const UPLOADED = {
  pan: [{ type: 'pan', original_name: 'pan.pdf', size: 1024, blob_name: 'vendor_84/pan_a1.pdf' }],
  bank: [{ type: 'bank', original_name: 'cheque.pdf', size: 2048, blob_name: 'vendor_84/bank_b2.pdf' }],
}
const LAS = { onboarded: true, documents: [
  { id: '10000004001', docType: 'D01', typeLabel: 'PAN', fileName: 'pan.pdf', mimeType: 'application/pdf', size: 1024 },
  { id: '10000004005', docType: 'D06', typeLabel: 'Other', fileName: 'board.docx', mimeType: 'application/octet-stream', size: 10 },
] }
const TRANSFERS = { available: true, transfers: { 'vendor_84/pan_a1.pdf': { status: 'transferred' }, 'vendor_84/bank_b2.pdf': { status: 'failed' } } }
const REQUESTS = [
  { id: 7, kind: 'replace', doc_type: 'other', type_label: 'Other supporting document', replaces: '10000004005', original_name: 'board-v2.pdf', status: 'sent for approval', requested_at: '2026-11-15 10:00:00' },
  { id: 6, kind: 'add', doc_type: 'cin', type_label: 'CIN / certificate of incorporation', replaces: null, original_name: 'cin.pdf', status: 'returned', remark: 'The scan is cut off.', requested_at: '2026-11-10 10:00:00' },
  { id: 5, kind: 'add', doc_type: 'gstin', type_label: 'GST registration certificate', replaces: null, original_name: 'gst.pdf', status: 'rejected', remark: 'Not a GST certificate.', requested_at: '2026-11-01 10:00:00' },
]

async function renderSection() {
  await act(async () => { render(<KycDocuments />) })
}
const docs = () => within(screen.getByRole('list', { name: 'KYC Documents' })).getAllByRole('listitem')
const summary = (item) => [item.querySelector('b').textContent, within(item).getByText(/^(Pending transfer|In LAS|Change pending|Returned|Rejected)$/).textContent]

beforeEach(() => {
  api.getMyDocuments.mockResolvedValue(UPLOADED)
  api.getMyLasDocuments.mockResolvedValue(LAS)
  api.getMyDocumentTransfers.mockResolvedValue(TRANSFERS)
  api.getMyDocumentChanges.mockResolvedValue({ requests: REQUESTS, allowed: true, reason: '' })
  if (!URL.createObjectURL) URL.createObjectURL = () => 'blob:doc'
  if (!URL.revokeObjectURL) URL.revokeObjectURL = () => {}
  window.open = vi.fn()
})
afterEach(() => { cleanup(); vi.clearAllMocks() })

describe('KYC documents', () => {
  it('lists LAS’s documents and the uploads not yet transferred, each with its status', async () => {
    await renderSection()
    expect(docs().map(summary)).toEqual([
      ['PAN Card', 'In LAS'],                     // LAS's (its transferred upload is not listed twice)
      ['Other Supporting Documents', 'Change pending'], // a request replaces it
      ['Bank Account Proof', 'Pending transfer'], // its transfer failed: still with the portal
    ])
    const requests = within(screen.getByRole('list', { name: 'Document Requests' })).getAllByRole('listitem')
    expect(requests.map((r) => [r.querySelector('b').textContent, within(r).getByText(/^(Change pending|Returned|Rejected|In LAS)$/).textContent])).toEqual([
      ['Replace Other supporting document', 'Change pending'],
      ['Add CIN / certificate of incorporation', 'Returned'],
      ['Add GST registration certificate', 'Rejected'],
    ])
    expect(screen.getByText('Our team: The scan is cut off.')).toBeTruthy()
  })

  it('views and downloads each file through its own route; a file a browser would not show is download only', async () => {
    await renderSection()
    await act(async () => { fireEvent.click(screen.getByRole('button', { name: 'View PAN Card pan.pdf' })) })
    expect(api.fetchLasDocumentBlob).toHaveBeenLastCalledWith('10000004001', 'inline')
    expect(window.open).toHaveBeenCalled()
    await act(async () => { fireEvent.click(screen.getByRole('button', { name: 'Download Bank Account Proof cheque.pdf' })) })
    expect(api.fetchMyDocumentBlob).toHaveBeenLastCalledWith('vendor_84/bank_b2.pdf')
    expect(screen.queryByRole('button', { name: /View Other Supporting Documents board.docx/ })).toBeNull()
    await act(async () => { fireEvent.click(screen.getByRole('button', { name: 'Download Other Supporting Documents board.docx' })) })
    expect(api.fetchLasDocumentBlob).toHaveBeenLastCalledWith('10000004005', 'attachment')
    await act(async () => { fireEvent.click(screen.getByRole('button', { name: 'View CIN / certificate of incorporation cin.pdf' })) })
    expect(api.fetchDocumentChangeBlob).toHaveBeenLastCalledWith(6)
  })

  it('Replace sends the new file for review against that LAS document, then reloads', async () => {
    api.requestDocumentChange.mockResolvedValue({ id: 8, status: 'update requested' })
    await renderSection()
    // A document with a change pending offers no second Replace.
    expect(screen.queryByRole('button', { name: /Replace Other Supporting Documents/ })).toBeNull()
    await act(async () => { fireEvent.click(screen.getByRole('button', { name: 'Replace PAN Card pan.pdf' })) })
    const dialog = screen.getByRole('dialog', { name: 'Request Document Change' })
    expect(within(dialog).getByRole('combobox', { name: 'Document type' }).value).toBe('pan')
    expect(within(dialog).getByRole('combobox', { name: 'Replaces' }).value).toBe('10000004001')
    // Send without a file: said in words, nothing sent.
    await act(async () => { fireEvent.click(within(dialog).getByRole('button', { name: /Send for review/ })) })
    expect(within(dialog).getByRole('alert').textContent).toBe('Attach the File.')
    const input = dialog.querySelector('input[type="file"]')
    await act(async () => { fireEvent.change(input, { target: { files: [new File(['x'], 'pan.exe', { type: 'application/octet-stream' })] } }) })
    expect(within(dialog).getByRole('alert').textContent).toMatch(/Only PDF, JPG or PNG/)
    const file = new File(['%PDF-1.4'], 'new-pan.pdf', { type: 'application/pdf' })
    await act(async () => { fireEvent.change(input, { target: { files: [file] } }) })
    fireEvent.change(within(dialog).getByRole('textbox', { name: /Note/ }), { target: { value: ' Clearer scan ' } })
    await act(async () => { fireEvent.click(within(dialog).getByRole('button', { name: /Send for review/ })) })
    expect(api.requestDocumentChange).toHaveBeenCalledWith({ docType: 'pan', file, replaces: '10000004001', note: 'Clearer scan' })
    expect(screen.queryByRole('dialog')).toBeNull()
    expect(api.getMyDocumentChanges).toHaveBeenCalledTimes(2)
  })

  it('shows the backend’s refusal in the form', async () => {
    api.requestDocumentChange.mockRejectedValue(new Error('new-pan.pdf is already one of your documents. Attach a different file.'))
    await renderSection()
    await act(async () => { fireEvent.click(screen.getByRole('button', { name: /Request document change/ })) })
    const dialog = screen.getByRole('dialog')
    fireEvent.change(within(dialog).getByRole('combobox', { name: 'Document type' }), { target: { value: 'aadhaar' } })
    expect(within(dialog).queryByRole('combobox', { name: 'Replaces' })).toBeNull() // LAS holds no Aadhaar card
    await act(async () => { fireEvent.change(dialog.querySelector('input[type="file"]'), { target: { files: [new File(['%PDF'], 'new-pan.pdf', { type: 'application/pdf' })] } }) })
    await act(async () => { fireEvent.click(within(dialog).getByRole('button', { name: /Send for review/ })) })
    expect(within(dialog).getByRole('alert').textContent).toMatch(/already one of your documents/)
    expect(screen.getByRole('dialog')).toBeTruthy()
  })

  it('after disbursement no change can be requested, and says why', async () => {
    api.getMyDocumentChanges.mockResolvedValue({ requests: [], allowed: false, reason: 'Your details can’t be changed after your loan has been disbursed.' })
    await renderSection()
    expect(screen.getByRole('button', { name: /Request document change/ }).disabled).toBe(true)
    expect(screen.getByText(/after your loan has been disbursed/)).toBeTruthy()
    expect(screen.queryByRole('button', { name: /^Replace / })).toBeNull()
  })

  it('LAS being unreachable keeps the uploads on screen, all as LAS has not confirmed them', async () => {
    api.getMyLasDocuments.mockRejectedValue(new Error('down'))
    await renderSection()
    expect(screen.getByText(LAS_UNAVAILABLE)).toBeTruthy()
    expect(docs().map(summary)).toEqual([['PAN Card', 'In LAS'], ['Bank Account Proof', 'Pending transfer']])
  })
})

describe('documentRows / changeChip', () => {
  it('an upload with no transfer row is pending transfer; an approved request is In LAS', () => {
    const rows = documentRows({ uploaded: { pan: UPLOADED.pan }, las: [], transfers: {}, requests: [] })
    expect(rows.map((r) => r.chip)).toEqual([CHIPS.pendingTransfer])
    expect(changeChip({ status: 'approved' })).toBe(CHIPS.inLas)
    expect(changeChip({ status: 'update requested' })).toBe(CHIPS.changePending)
  })
})
