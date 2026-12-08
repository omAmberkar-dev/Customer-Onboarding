import { createContext, useContext } from 'react'

// The fields a maker/checker sent back, for the form to highlight. `flags` is { [formFieldName]: flag } where a flag
// is { label, reasons, status } and status is 'open' (still to deal with), 'changed' (the vendor edited it) or
// 'confirmed' (the vendor checked it and says it is right as entered).
// `restrict` is true while the application is returned by LAS: then ONLY the flagged fields (LAS's Required Changes) can be edited and every other
// field is read-only, empty or not (2026-11-25). Outside a returned application it is false and nothing here changes.
// A return with no items sends the WHOLE application back (2026-12-07): `editable` is then the Set of form field names the customer may edit (LAS's
// customer-editable list, T040) and `allDocuments` is true; `restrict` stays true so every other field is read-only. Both are empty otherwise.
export const FlagsContext = createContext({ flags: {}, restrict: false, editable: null, allDocuments: false, confirm: () => {}, unconfirm: () => {} })

export const useFlags = () => useContext(FlagsContext)
export const useFlag = (name) => useContext(FlagsContext).flags[name] || null
// Whether a field is read-only: its own `locked` (verified, GST-managed, ...), or a returned application's field that LAS did not ask to correct.
export const useLocked = (name, locked = false) => {
  const { flags, restrict, editable } = useContext(FlagsContext)
  return Boolean(locked) || (Boolean(restrict) && !flags[name] && !editable?.has(name))
}
export const flagClass = (flag) => (flag?.status === 'open' ? 'app-field--flagged' : '')
