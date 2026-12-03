// @vitest-environment jsdom
import { useState } from 'react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import KeyIndividuals from './KeyIndividuals'
import { verifyIdentity } from '../../api/verification'
import { missingForPeople, peopleToApi, blankPerson } from '../../utils/keyIndividuals'

vi.mock('../../api/verification', () => ({
  verifyIdentity: vi.fn(async () => ({ verified: true, attestation: 'signed', prefill: { name: 'Asha Rao', mobile: '+919876543210' } })),
}))
afterEach(cleanup)

function Harness({ entityType = 'HUF' }) {
  const [people, setPeople] = useState([])
  return <><KeyIndividuals entityType={entityType} people={people} onChange={setPeople} tried /><output data-testid="count">{people.length}</output></>
}

describe('key individuals', () => {
  it('shows nothing for an entity type without them', () => {
    render(<Harness entityType="Sole proprietorship" />)
    expect(screen.queryByRole('button', { name: /add/i })).toBeNull()
  })

  it('names the role by entity type, adds and removes people, and lists what is missing', () => {
    render(<Harness entityType="HUF" />)
    expect(screen.getByText('Co-Parceners')).toBeTruthy()
    expect(screen.getByText(/At least one Co-Parcener is required/)).toBeTruthy()
    fireEvent.click(screen.getByRole('button', { name: /add co-parcener/i }))
    expect(screen.getByRole('region', { name: 'Co-Parcener 1' })).toBeTruthy()
    expect(screen.getByText('Co-Parcener 1: PAN')).toBeTruthy()
    fireEvent.click(screen.getByRole('button', { name: 'Remove Co-Parcener 1' }))
    expect(screen.getByTestId('count').textContent).toBe('0')
  })

  it('verifies a PAN on its own, fills the empty name and mobile, and loses it when the PAN is edited (then checks the new one)', async () => {
    render(<Harness entityType="Trust" />)
    fireEvent.click(screen.getByRole('button', { name: /add trustee/i }))
    // No Verify button: the check starts once the PAN is complete.
    expect(screen.queryByRole('button', { name: /^Verify/ })).toBeNull()
    fireEvent.change(screen.getByLabelText('Trustee 1 PAN'), { target: { value: 'abcde1234f' } })
    await waitFor(() => expect(screen.getByRole('img', { name: 'Verified' })).toBeTruthy())
    expect(screen.getByLabelText('Trustee 1 Name').value).toBe('Asha Rao')
    expect(screen.getByLabelText('Trustee 1 Mobile').value).toBe('9876543210')
    fireEvent.change(screen.getByLabelText('Trustee 1 PAN'), { target: { value: 'ABCDE1234G' } })
    expect(screen.queryByRole('img', { name: 'Verified' })).toBeNull()
    await waitFor(() => expect(verifyIdentity).toHaveBeenLastCalledWith('PAN', 'ABCDE1234G', expect.anything()))
  })

  it('does not check a PAN that is still being typed', async () => {
    verifyIdentity.mockClear()
    render(<Harness entityType="Trust" />)
    fireEvent.click(screen.getByRole('button', { name: /add trustee/i }))
    fireEvent.change(screen.getByLabelText('Trustee 1 PAN'), { target: { value: 'ABCDE12' } })
    await new Promise((resolve) => setTimeout(resolve, 400))
    expect(verifyIdentity).not.toHaveBeenCalled()
  })
})

describe('key individuals rules', () => {
  it('sends the attestation only for the PAN it proved, and the mobile with +91', () => {
    const person = { ...blankPerson(), pan: 'ABCDE1234F', verifiedPan: 'ABCDE1234F', attestation: 'signed', mobile: '9876543210' }
    expect(peopleToApi([person])[0]).toMatchObject({ pan: 'ABCDE1234F', mobile: '+919876543210', attestation: 'signed' })
    expect(peopleToApi([{ ...person, pan: 'ABCDE1234G' }])[0].attestation).toBeUndefined()
  })
  it('asks for nothing of an entity type without key individuals', () => {
    expect(missingForPeople('Other', [])).toEqual([])
  })
})
