import { describe, expect, it } from 'vitest'
import { conflictMessage, CONFLICT_MESSAGES } from './conflictMessage'
import { buildFlags, isEditableKey } from './rejectionFields'

describe('conflictMessage', () => {
  it('words each known 409 code, and only on a 409', () => {
    for (const code of Object.keys(CONFLICT_MESSAGES)) {
      expect(conflictMessage({ status: 409, code, message: 'raw' }, 'x')).toBe(CONFLICT_MESSAGES[code])
    }
    expect(conflictMessage({ status: 422, code: 'STALE_VERSION', message: 'raw' }, 'x')).toBe('raw')
  })

  it('keeps the server message for an unknown code, then the fallback', () => {
    expect(conflictMessage({ status: 409, code: 'OTHER', message: 'raw' }, 'x')).toBe('raw')
    expect(conflictMessage(null, 'fallback')).toBe('fallback')
  })
})

describe('field rules', () => {
  const rules = [
    { field_key: 'email', locked_for_customer: true, editable_by_customer: false },
    { field_key: 'gstin', locked_for_customer: false, editable_by_customer: true },
  ]
  it('treats everything as editable until the rules arrive, and unlisted keys as editable', () => {
    expect(isEditableKey('email', null)).toBe(true)
    expect(isEditableKey('city', rules)).toBe(true)
    expect(isEditableKey('gstin', rules)).toBe(true)
    expect(isEditableKey('email', rules)).toBe(false)
  })
  it('does not highlight a flagged field the rules lock', () => {
    const { fields } = buildFlags({ items: [{ field_key: 'vendor_legal_name', field_label: 'Legal Name', remark: 'x' }] }, [{ field_key: 'vendor_legal_name', locked_for_customer: true }])
    expect(fields).toEqual({})
  })
})

describe('buildFlags with free-text remarks', () => {
  it('merges remarks per field and counts a confirmed-unchanged item as dealt with', () => {
    const { fields } = buildFlags({ items: [
      { field_key: 'pan', field_label: 'PAN', remark: 'Typo', fixed: false, confirmed_unchanged: true },
      { field_key: 'pan', field_label: 'PAN', remark: 'Check the card', fixed: true },
    ] })
    const flag = Object.values(fields)[0]
    expect(flag.remarks).toEqual(['Typo', 'Check the card'])
    expect(flag.fixed).toBe(true)
  })
})
