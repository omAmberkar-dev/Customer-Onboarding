// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest'
import { cleanup, fireEvent, render, screen, within } from '@testing-library/react'
import StepAside from './StepAside'

afterEach(cleanup)
const VALUES = { vendorEmail: 'a@x.test', vendorPhone: '9998832823', vendorType: 'Organization', legalEntityType: 'Partnership', vendorLegalName: 'Osprey', gstin: '27AABCO1234F1Z5', pan: 'AABCO1234F', yearEstablished: '2014', msmeStatus: 'Not registered', cin: 'U74999MH2014PTC123456', registeredAddress1: '', keyIndividuals: [] }

describe('the Application Progress panel', () => {
  it('lists each step’s sections under it, with what is still to fill on the current step', () => {
    render(<StepAside step={1} values={VALUES} onSelect={() => {}} />)
    const step1 = screen.getByRole('list', { name: 'Customer checklist' })
    expect(within(step1).getByRole('button', { name: 'Contact Details: Complete' })).toBeTruthy()
    expect(within(step1).getByRole('button', { name: /^Registered Address: \d+ to fill$/ })).toBeTruthy()
    expect(within(step1).getByRole('button', { name: /^Partners:/ })).toBeTruthy()
    expect(within(step1).getByText(/Address, District/)).toBeTruthy()
    // The bank step's sections are listed too, as optional ones, but only the current step's can be jumped to.
    const step2 = screen.getByRole('list', { name: 'Bank checklist' })
    expect(within(step2).getByRole('button', { name: 'Bank Details: Optional' }).disabled).toBe(true)
  })

  it('has no separate Checklist box any more, and a section of the current step jumps to its place', () => {
    const jump = vi.fn()
    const target = document.createElement('div')
    target.id = 'registered-address'
    target.scrollIntoView = jump
    document.body.append(target)
    render(<StepAside step={1} values={VALUES} onSelect={() => {}} />)
    expect(screen.queryByRole('complementary', { name: 'Checklist' })).toBeNull()
    fireEvent.click(screen.getByRole('button', { name: /^Registered Address:/ }))
    expect(jump).toHaveBeenCalled()
    target.remove()
  })
})
