import { PRODUCT_TYPES, productByKey, productOfDrawdownType } from '../las/src/utils/productTypes'

// The loan product as the customer reads it. A sanction's Product Type is "LAS" by default (human, 2026-11-26: it is shown as LAS wherever it
// appears), so the code LAS, bare, is shown as LAS. A new sanction's code (20A / 20B / 20C), a product key (TERM_LOAN) or its label all give the
// product's label (a drawdown's chosen product is shown as chosen); a description LAS gave beyond the code is kept; anything else is shown as it came.
const same = (a, b) => String(a ?? '').trim().toLowerCase() === String(b ?? '').trim().toLowerCase()

export function productLabelOf(value) {
  const raw = typeof value === 'string' ? value.trim() : String(value?.code ?? '').trim()
  const label = typeof value === 'object' && value ? String(value.label ?? '').trim() : ''
  if (same(raw, 'LAS') && (!label || same(label, 'LAS'))) return 'LAS'
  // A description LAS gave that is more than the code itself is kept; a bare code (or a label that is only the code) is read as a product.
  const names = label && !same(label, raw) ? [label] : [raw, label]
  const hit = PRODUCT_TYPES.find((p) => [p.loanType, ...(p.legacyLoanTypes || []), p.key, p.label].some((name) => name && names.some((v) => v && same(v, name))))
  return hit ? hit.label : label || raw
}

// A sanction's Product Type: SAP holds it as LAS, so LAS is the default (human, 2026-11-26): none sent, or the Term Loan product LAS's list
// maps the old LAS code to, reads LAS. Any other product (a Credit Line, say) is shown by its name.
export function sanctionProductLabel(value) {
  const label = productLabelOf(value)
  return !label || same(label, 'Term Loan') ? 'LAS' : label
}

// The Product Type a drawdown was requested with: LAS sends the chosen product's key in the request's terms (drawdownProduct).
// Without it (the list of drawdowns), the request's own SAP product type code (23A / 23E / 23F) says which product the customer chose.
export const drawdownProductLabel = (drawdown) => {
  const chosen = drawdown?.terms?.drawdownProduct
  if (chosen) return productByKey(chosen)?.label || productLabelOf(chosen)
  const code = drawdown?.productType
  return code ? productOfDrawdownType(code)?.label || '' : ''
}
