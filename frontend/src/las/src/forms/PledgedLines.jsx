/*
 * The portal's stand-in for LAS's forms/PledgedLines.jsx. LAS uses it only in its "Add collateral" form
 * (workflowForms.js addCollateral), which the portal never opens; the real one draws LAS's tables and SAP
 * deal pop-ups, which the portal does not carry. It is here so workflowForms.js stays LAS's own file.
 */
export function PledgedLines() {
  return null
}

export function SanctionFees() {
  return null
}
