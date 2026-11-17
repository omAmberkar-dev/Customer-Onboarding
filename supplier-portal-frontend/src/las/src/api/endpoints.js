/*
 * The portal's stand-in for LAS's src/api/endpoints.js (human, 2026-11-16: LAS's own New loan application
 * and New drawdown forms in the portal). The copied forms (src/las/src/forms) import these names exactly as
 * LAS's do; each call goes to the portal's backend (las_forms.py), which asks LAS's own handler for this
 * customer (LAS: controllers/customer-portal-las-forms.controller.mjs). The answers are LAS's own shapes.
 *
 * Only what the two forms call is here. As LAS's requestLookup (src/api/client.js), a pick list read once is
 * reused in this tab for a while, and a failed read is never kept.
 */
import { getLasLookup } from '../../../api/vendorApi.js'

const MIN = 60 * 1000
const kept = new Map()
function lookup(path, ttl) {
  const now = Date.now()
  const hit = kept.get(path)
  if (hit && now - hit.at < ttl) return hit.promise
  // A list the server could not answer just now (503: the database or LAS briefly unreachable, 2026-11-17) is asked
  // once more a moment later before the form shows it as unavailable.
  const promise = getLasLookup(path).catch((err) =>
    err?.status === 503 ? new Promise((resolve) => setTimeout(resolve, 1500)).then(() => getLasLookup(path)) : Promise.reject(err),
  )
  kept.set(path, { at: now, promise })
  promise.catch(() => {
    if (kept.get(path)?.promise === promise) kept.delete(path)
  })
  return promise
}

// SAP pick lists for the loan application, as LAS reads them (the customer list holds only this customer).
export const getCompanyCodes = () => lookup('sap/company-codes', 30 * MIN)
export const getBusinessPartners = () => lookup('sap/business-partners', 5 * MIN)
export const getProductTypes = () => lookup('sap/product-types', 30 * MIN)
export const getSanctionCollateralTypes = () => lookup('sap/sanction-collateral-types', 30 * MIN)
export const getFeeFlowTypes = () => getLasLookup('sap/fee-flow-types')
export const getCollateralMaster = () => lookup('sap/collateral-master', 2 * MIN)
// FSDB market prices by ISIN (`date`: as of that day, else today's), and the exchange tickers.
export const getFsdbRates = (isins, { refresh = false, date = '' } = {}) =>
  getLasLookup('fsdb/rates', [...isins.map((i) => ['isin', i]), ...(refresh ? [['refresh', '1']] : []), ...(date ? [['date', date]] : [])])
export const getFsdbTickers = (isins) => getLasLookup('fsdb/tickers', isins.map((i) => ['isin', i]))
