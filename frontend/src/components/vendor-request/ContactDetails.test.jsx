// @vitest-environment jsdom
import { afterEach, describe, expect, it } from 'vitest'
import { cleanup, render, screen } from '@testing-library/react'
import { useForm } from 'react-hook-form'
import ContactDetails from './ContactDetails'

afterEach(cleanup)

// The Request Customer screen's Phone Number status (2026-11-25): Verified only for the number the server has a completed verification for.
// Shown as a mark inside the box (a green tick in a circle, or an amber alert), not a chip beside it.
function Harness({ phone = '9998832823', saved = '9998832823', serverVerified }) {
  const { register, watch, setValue, formState: { errors } } = useForm({ defaultValues: { vendorEmail: 'a@x.test', vendorPhone: phone, vendorPhoneCode: '+91' } })
  return <ContactDetails register={register} errors={errors} watch={watch} setValue={setValue} verifiedPhone={{ number: saved, code: '+91' }} serverVerified={serverVerified} />
}

describe('Phone number verification status', () => {
  it('says Verified for the saved number when the server confirms it (the email shows Verified too)', () => {
    render(<Harness serverVerified />)
    expect(screen.getAllByRole('img', { name: 'Verified' })).toHaveLength(2)
    expect(screen.queryByRole('status', { name: 'Not verified' })).toBeNull()
  })

  it('cannot be edited once verified: the number is read-only and greyed, like the email', () => {
    render(<Harness serverVerified />)
    const number = screen.getByLabelText(/^Phone Number/)
    expect(number.readOnly).toBe(true)
    expect(number.className).toContain('app-field--locked')
  })

  it('stays editable while the server has no verification for it', () => {
    render(<Harness serverVerified={false} />)
    expect(screen.getByLabelText(/^Phone Number/).readOnly).toBe(false)
  })

  it('says Not verified when the server has no completed verification for the number', () => {
    render(<Harness serverVerified={false} />)
    expect(screen.getAllByRole('img', { name: 'Verified' })).toHaveLength(1)
    expect(screen.getByRole('status', { name: 'Not verified' })).toBeTruthy()
  })

  it('says Not verified for a number that was changed after it was verified', () => {
    render(<Harness phone="9876543210" serverVerified />)
    expect(screen.getByRole('status', { name: 'Not verified' })).toBeTruthy()
  })
})
