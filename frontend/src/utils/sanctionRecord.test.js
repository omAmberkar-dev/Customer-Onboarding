import { describe, expect, it } from 'vitest'
import { matchRecord } from './sanctionRecord'

const applications = [{ id: '9990-1', sanctionNo: '' }, { id: '9990-2', sanctionNo: '100146' }]
const sanctions = [{ id: '9990-1', sanctionNo: '' }, { id: '9990-2', sanctionNo: '100146' }, { id: '9990-3', sanctionNo: '100200' }]
const facilities = [{ id: 'f2', sanctionNo: '100146' }, { id: 'f3', sanctionNo: '100200' }]

describe('the record a number names', () => {
  it('an Application Number gives that application, its sanction and its facility', () => {
    const r = matchRecord({ applications, sanctions, facilities }, { applicationId: '9990-2' })
    expect([r.app.id, r.sanction.id, r.facility.id]).toEqual(['9990-2', '9990-2', 'f2'])
  })

  it('a Facility Number gives its application too, found by the sanction number', () => {
    const r = matchRecord({ applications, sanctions, facilities }, { sanctionNo: '100146' })
    expect([r.app.id, r.sanction.id, r.facility.id]).toEqual(['9990-2', '9990-2', 'f2'])
  })

  it('a sanction with no application of the customer’s own still opens, and a number nobody holds opens nothing', () => {
    const r = matchRecord({ applications, sanctions, facilities }, { sanctionNo: '100200' })
    expect([r.app, r.sanction.id, r.facility.id]).toEqual([null, '9990-3', 'f3'])
    expect(matchRecord({ applications, sanctions, facilities }, { applicationId: 'nope' })).toEqual({ app: null, sanction: null, facility: null })
    // An application with no sanction number yet never matches an empty number.
    expect(matchRecord({ applications, sanctions, facilities }, { sanctionNo: '' }).app).toBeNull()
  })
})
