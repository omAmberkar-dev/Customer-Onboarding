// Finds the record a Facility (Sanction) Number or an Application Number names, among what LAS holds for the customer.
const sameNo = (a, b) => a !== undefined && a !== null && a !== '' && String(a) === String(b)

// The application, its sanction and the facility figures, found by whichever number was clicked.
export function matchRecord({ applications = [], sanctions = [], facilities = [] }, { applicationId, sanctionNo }) {
  const app = applications.find((a) => sameNo(applicationId, a.id)) || applications.find((a) => sameNo(sanctionNo, a.sanctionNo)) || null
  const no = sanctionNo || app?.sanctionNo || ''
  const sanction = sanctions.find((s) => sameNo(app?.id, s.id)) || sanctions.find((s) => sameNo(applicationId, s.id))
    || sanctions.find((s) => sameNo(no, s.sanctionNo)) || null
  const facility = facilities.find((f) => sameNo(sanction?.sanctionNo || no, f.sanctionNo)) || null
  return { app, sanction, facility }
}

