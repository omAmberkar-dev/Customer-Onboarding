// Key individuals (partners, directors, co-parceners, trustees) of an Organization: who they are by legal entity type, the blank row, what is
// still missing (the same sentences as the backend key_individuals.requirements) and the wire shape. Mirrors backend/portal/services/key_individuals.py.
export const MAX_INDIVIDUALS = 20
const ROLES = {
  Partnership: ['Partner', 'Partners'], LLP: ['Partner', 'Partners'],
  'Private limited company': ['Director', 'Directors'], 'Public limited company': ['Director', 'Directors'],
  HUF: ['Co-Parcener', 'Co-Parceners'], Trust: ['Trustee', 'Trustees'],
}
export const roleOf = (entityType) => {
  const role = ROLES[String(entityType ?? '').trim()]
  return role ? { singular: role[0], plural: role[1] } : null
}

export const PAN_PATTERN = /^[A-Z]{5}\d{4}[A-Z]$/
export const blankPerson = () => ({
  pan: '', name: '', aadhaar: '', mobile: '', verifiedPan: '', attestation: '',
  address: { addressLine1: '', addressLine2: '', addressLine3: '', district: '', city: '', state: '', pinCode: '' },
})

const digits = (value) => String(value ?? '').replace(/\D/g, '')
// Whether the person's PAN is verified: the one verified is the one typed (an edit loses it).
export const isVerified = (person) => Boolean(person.pan) && person.verifiedPan === person.pan.trim().toUpperCase()

export function missingForPeople(entityType, people) {
  const role = roleOf(entityType)
  if (!role) return []
  if (!people?.length) return [`At least one ${role.singular} is required`]
  const problems = []
  people.forEach((person, index) => {
    const who = `${role.singular} ${index + 1}`
    const checks = [
      ['PAN', person.pan], ['Name', person.name], ['Mobile Number', person.mobile], ['Address Line 1', person.address.addressLine1],
      ['City', person.address.city], ['State', person.address.state], ['Pin Code', person.address.pinCode],
    ]
    checks.forEach(([label, value]) => { if (!String(value ?? '').trim()) problems.push(`${who}: ${label}`) })
    if (String(person.pan).trim() && !isVerified(person)) problems.push(`${who}: PAN is not verified`)
  })
  return problems
}

// The API people as the form rows (the stored PAN verification stays valid for the same PAN).
export const peopleFromApi = (list) => (Array.isArray(list) ? list : []).map((item) => ({
  ...blankPerson(),
  pan: item.pan || '', name: item.name || '', aadhaar: item.aadhaar || '', mobile: String(item.mobile || '').replace(/^\+91/, ''),
  verifiedPan: item.panVerified ? item.pan || '' : '',
  address: { ...blankPerson().address, ...(item.address || {}) },
}))

// The rows as the API takes them: the attestation only for the PAN it proved; verified is never sent.
export const peopleToApi = (people) => (people || []).map((person) => {
  const pan = String(person.pan || '').trim().toUpperCase()
  const mobile = digits(person.mobile)
  return {
    pan, name: person.name, aadhaar: person.aadhaar || '', mobile: mobile ? `+91${mobile.slice(-10)}` : '', address: person.address,
    ...(person.attestation && person.verifiedPan === pan ? { attestation: person.attestation } : {}),
  }
})
