// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { act, cleanup, fireEvent, render, screen, within } from '@testing-library/react'
import VendorDocumentsTab, { LAS_UNAVAILABLE } from './VendorDocumentsTab'
import * as api from '../../api/vendorApi'
import { LAS_TO_PORTAL_TYPE, PORTAL_TO_LAS_TYPE, lasTypeLabel } from '../../data/lasDocumentTypes'
import { documentTypes } from '../../data/documentTypes'

/*
 * Supporting documents in the vendor record popup: the files uploaded with the application (portal storage) and the ones LAS
 * holds for the customer in SAP DMS (GET /vendors/me/las-documents), in one list. LAS's are marked "Held by LAS", previewed
 * through their own route, offered as a download only when a browser would not show them safely, and LAS being unreachable
 * never hides the uploaded ones. Nothing here can change a LAS document.
 */
vi.mock('../../api/vendorApi', async (importOriginal) => (await import('../../test/vendorApiMock')).mockVendorApi(await importOriginal(), {
  getMyDocuments: vi.fn(),
  getMyLasDocuments: vi.fn(),
  fetchMyDocumentBlob: vi.fn(async () => new Blob(['%PDF-1.4'], { type: 'application/pdf' })),
  fetchLasDocumentBlob: vi.fn(async () => new Blob(['%PDF-1.4'], { type: 'application/pdf' })),
}))

const UPLOADED = { pan: [{ type: 'pan', original_name: 'my-pan.pdf', size: 2048, blob_name: 'vendor_84/pan_abc.pdf' }] }
const LAS = {
  onboarded: true,
  documents: [
    { id: '10000004001', docType: 'D04', typeLabel: 'Bank account proof', fileName: 'cheque.pdf', mimeType: 'application/pdf', size: 4096, version: '00', heldBy: 'LAS' },
    { id: '10000004009', docType: 'D06', typeLabel: 'Other supporting documents', fileName: 'notes.docx', mimeType: 'application/octet-stream', size: 10, version: '00', heldBy: 'LAS' },
  ],
}

async function renderTab() {
  await act(async () => { render(<VendorDocumentsTab />) })
}
const list = () => screen.getByRole('list', { name: 'Supporting Documents' })
const rows = () => within(list()).getAllByRole('button').map((b) => b.textContent)

beforeEach(() => {
  api.getMyDocuments.mockResolvedValue(UPLOADED)
  api.getMyLasDocuments.mockResolvedValue(LAS)
  if (!URL.createObjectURL) URL.createObjectURL = () => 'blob:doc'
  if (!URL.revokeObjectURL) URL.revokeObjectURL = () => {}
})
afterEach(() => { cleanup(); vi.clearAllMocks() })

describe('Supporting documents', () => {
  it('lists the uploaded files and the ones LAS holds, LAS’s marked as such', async () => {
    await renderTab()
    expect(rows()).toEqual([
      'PAN Cardmy-pan.pdf2.0 KB',
      'Bank Account Proofcheque.pdf4.0 KBHeld by LAS',
      'Other Supporting Documentsnotes.docx10 BHeld by LAS',
    ])
    expect(within(list()).getAllByText('Held by LAS')).toHaveLength(2)
    // Read only: nothing offers to replace or remove.
    expect(screen.queryByRole('button', { name: /Replace|Remove|Delete|Upload/ })).toBeNull()
  })

  it('previews an uploaded file from portal storage and a LAS file through LAS', async () => {
    await renderTab()
    expect(api.fetchMyDocumentBlob).toHaveBeenLastCalledWith('vendor_84/pan_abc.pdf')
    await act(async () => { fireEvent.click(within(list()).getByRole('button', { name: /cheque\.pdf/ })) })
    expect(api.fetchLasDocumentBlob).toHaveBeenLastCalledWith('10000004001')
    expect(screen.getAllByTitle('cheque.pdf').map((el) => el.tagName)).toContain('IFRAME')
  })

  it('a LAS file a browser would not show safely is a download only', async () => {
    await renderTab()
    api.fetchLasDocumentBlob.mockClear()
    await act(async () => { fireEvent.click(within(list()).getByRole('button', { name: /notes\.docx/ })) })
    expect(api.fetchLasDocumentBlob).not.toHaveBeenCalled()
    expect(screen.getByText('This File Can’t Be Previewed Here.')).toBeTruthy()
    await act(async () => { fireEvent.click(screen.getByRole('button', { name: 'Download' })) })
    expect(api.fetchLasDocumentBlob).toHaveBeenCalledWith('10000004009', 'attachment')
  })

  it('LAS being unreachable never hides the uploaded files', async () => {
    api.getMyLasDocuments.mockRejectedValue(new Error('Your documents can’t be loaded right now.'))
    await renderTab()
    expect(screen.getByRole('status').textContent).toBe(LAS_UNAVAILABLE)
    expect(rows()).toEqual(['PAN Cardmy-pan.pdf2.0 KB'])
  })

  it('the uploaded files failing still shows what LAS holds; both failing says so', async () => {
    api.getMyDocuments.mockRejectedValue(new Error('down'))
    await renderTab()
    expect(rows()).toHaveLength(2)
    cleanup()
    api.getMyLasDocuments.mockRejectedValue(new Error('down'))
    await renderTab()
    expect(screen.getByText('Could Not Load Supporting Documents')).toBeTruthy()
  })

  it('before onboarding (LAS holds nothing) only the uploaded files show', async () => {
    api.getMyLasDocuments.mockResolvedValue({ onboarded: false, documents: [] })
    await renderTab()
    expect(rows()).toEqual(['PAN Cardmy-pan.pdf2.0 KB'])
    expect(screen.queryByRole('status')).toBeNull()
  })
})

describe('LAS document types', () => {
  it('maps every SAP C67 type to a portal upload type and back', () => {
    expect(Object.values(LAS_TO_PORTAL_TYPE).sort()).toEqual(documentTypes.map((t) => t.key).sort())
    for (const [code, key] of Object.entries(LAS_TO_PORTAL_TYPE)) expect(PORTAL_TO_LAS_TYPE[key]).toBe(code)
    expect(lasTypeLabel('D01', 'PAN')).toBe('PAN Card')
    expect(lasTypeLabel('D99', 'Board resolution')).toBe('Board resolution')
  })
})
