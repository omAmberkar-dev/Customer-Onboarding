// Demat account details: all optional, but any of the three IDs needs its depository. The IDs are alphanumeric, kept without
// spaces and in capitals, at the lengths SAP keeps (the backend's demat.py applies the same rules on submit).
export const DEPOSITORIES = ['CDSL', 'NSDL']
export const DEMAT_ID_FIELDS = ['dematId', 'dpId', 'boId']

export const dematText = (value) => String(value ?? '').replace(/\s/g, '').toUpperCase()

export const DEMAT_RULES = {
  dematId: [/^[A-Z0-9]{8,16}$/, 'Enter a Valid Demat ID: 8–16 Letters or Digits'],
  dpId: [/^[A-Z0-9]{8}$/, 'Enter a Valid DP ID: 8 Letters or Digits, E.g. IN300214 or 12081600'],
  boId: [/^[A-Z0-9]{16}$/, 'Enter a Valid BO ID: 16 Letters or Digits'],
}

