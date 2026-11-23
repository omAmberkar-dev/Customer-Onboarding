// The Dashboard's invoice tiles (2026-11-23), counted live from the invoices LAS issued to this customer (the Invoice screen's own list,
// GET /vendors/me/loans/invoices), never from the portal's old uploaded-invoice table, which is always empty now.
//
// They are the three figures LAS's own Invoicing report shows over its list (InvoiceReportTab.jsx): Total Invoices, Total Invoice Amount and
// Flows (the dues and fees behind the invoices), so the customer and the bank read the same numbers. `amount` is each invoice's own total as
// LAS worked it out (invoiceReport.js totalOf); `flows` is the number of flows LAS counted in each.
//
// A figure is null when its source could not be read, so its tile says Unavailable instead of a 0 that would pass for "none":
//   * the list could not be read at all (failed, `invoicesAvailable: false`, no list): every figure is null;
//   * invoices in more than one currency have no single amount;
//   * an invoice from an older LAS carries no `flows`: the flow count is then unknown, not 0.
export function invoiceTiles(data, failed = false) {
  const list = Array.isArray(data?.invoices) ? data.invoices : null
  if (failed || !list || data?.invoicesAvailable === false) return { total: null, amount: null, currency: 'INR', flows: null }
  const currencies = [...new Set(list.map((i) => i.currency || 'INR'))]
  const cents = list.reduce((sum, i) => sum + Math.round((Number(i.amount) || 0) * 100), 0)
  return {
    total: list.length,
    amount: currencies.length > 1 ? null : cents / 100,
    currency: currencies[0] || 'INR',
    flows: list.every((i) => Number.isInteger(i.flows)) ? list.reduce((sum, i) => sum + i.flows, 0) : null,
  }
}
