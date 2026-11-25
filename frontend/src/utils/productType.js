import { PRODUCT_TYPES, productByKey } from '../las/src/utils/productTypes'

// The loan product as the customer reads it (2026-11-25). SAP keeps an older sanction's product as the code "LAS", which LAS's own product list
// reads as Term Loan (config/product-types.json: legacyLoanTypes), so "LAS" is never shown as a product type: it reads "Term Loan". A new
// sanction's code (20A / 20B / 20C), a product key (TERM_LOAN) or its label all give the product's label; anything else is shown as it came.
const same = (a, b) => String(a ?? '').trim().toLowerCase() === String(b ?? '').trim().toLowerCase()

export function productLabelOf(value) {
  const raw = typeof value === 'string' ? value.trim() : String(value?.code ?? '').trim()
  const label = typeof value === 'object' && value ? String(value.label ?? '').trim() : ''
  // A description LAS gave that is more than the code itself is kept; a bare code (or a label that is only the code) is read as a product.
  const names = label && !same(label, raw) ? [label] : [raw, label]
  const hit = PRODUCT_TYPES.find((p) => [p.loanType, ...(p.legacyLoanTypes || []), p.key, p.label].some((name) => name && names.some((v) => v && same(v, name))))
  return hit ? hit.label : label || raw
}

// The Product Type a drawdown was requested with: LAS sends the chosen product's key in the request's terms (drawdownProduct).
export const drawdownProductLabel = (drawdown) => {
  const chosen = drawdown?.terms?.drawdownProduct
  return chosen ? productByKey(chosen)?.label || productLabelOf(chosen) : ''
}
