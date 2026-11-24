// @vitest-environment jsdom
import { afterEach, describe, expect, it } from 'vitest'
import { cleanup, render, screen, within } from '@testing-library/react'
import SupportingDocuments from './SupportingDocuments'

const CHECKLIST = {
  groups: [
    { id: 'entity', kind: 'base', title: 'Partnership Documents', holder: '', mode: 'all', items: [{ type: 'pan', label: 'PAN card of the partnership firm' }, { type: 'partnership_deed', label: 'Partnership deed' }], types: ['pan', 'partnership_deed'] },
    { id: 'signatory', kind: 'signatory', title: 'Authorised Signatory KYC', holder: 'signatory', mode: 'coverage', mandatory: 'pan', types: ['pan', 'aadhaar', 'passport'] },
    { id: 'banking', kind: 'banking', title: 'Banking and Tax', holder: '', mode: 'all', items: [{ type: 'bank', label: 'Bank account proof' }], types: ['bank'] },
    { id: 'fieldInvestigation', kind: 'fieldInvestigation', title: 'Field Investigation', holder: '', mode: 'all', items: [{ type: 'field_investigation_report', label: 'Field investigation report' }], types: ['field_investigation_report'] },
  ],
}
afterEach(cleanup)
const noop = () => {}
const show = (props = {}) => render(<SupportingDocuments documents={{}} onPick={noop} onRemovePicked={noop} onRetry={noop} {...props} />)

describe('documents grouped by section', () => {
  it('lists a section per group with its documents, the signatory KYC on its own', () => {
    show({ checklist: CHECKLIST })
    const table = screen.getByRole('table', { name: /documents to collect/i })
    for (const title of ['Partnership Documents', 'Authorised Signatory KYC', 'Banking and Tax', 'Field Investigation']) expect(within(table).getByText(title)).toBeTruthy()
    expect(within(table).getByText('Partnership deed')).toBeTruthy()
    expect(within(table).getByText('Passport')).toBeTruthy()
    // PAN appears for the firm and for the signatory: two rows.
    expect(within(table).getAllByText(/PAN card/)).toHaveLength(2)
  })

  it('marks what a group needs, but not the bank’s own field investigation report', () => {
    show({ checklist: CHECKLIST })
    const row = (name) => screen.getAllByRole('row').find((r) => within(r).queryByText(name))
    expect(within(row('Partnership deed')).getByLabelText('Mandatory')).toBeTruthy()
    expect(within(row('Field investigation report')).queryByLabelText('Mandatory')).toBeNull()
  })

  it('keeps the flat list of six types without a checklist', () => {
    show({})
    expect(screen.getAllByText('Aadhaar Card').length).toBeGreaterThan(0)
    expect(screen.queryByText('Partnership Documents')).toBeNull()
  })
})

describe('a section for each key individual', () => {
  it('lists each person’s KYC on its own, held by that person', () => {
    const checklist = { groups: [{ id: 'ki:ABCDE1234F', kind: 'keyIndividuals', title: 'Partner 1 KYC', holder: 'ki:ABCDE1234F', mode: 'coverage', mandatory: 'pan', types: ['pan', 'aadhaar'] }] }
    show({ checklist, existing: { 'pan@ki:ABCDE1234F': [{ original_name: 'partner-pan.pdf', blob_name: 'vendor_1/pan_x.pdf' }] } })
    expect(screen.getAllByText('Partner 1 KYC').length).toBeGreaterThan(0)
    expect(screen.getAllByText('partner-pan.pdf').length).toBeGreaterThan(0)
  })
})
