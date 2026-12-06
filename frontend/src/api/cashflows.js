import { lasRead } from './client'

// The customer's cashflow lines, as LAS's Cashflow table shows them: { lines, totals, unavailable } (backend cashflows route).
export const getMyCashflows = () => lasRead('/vendors/me/cashflows', "Your cashflows can't be loaded right now. Please try again in a little while.")
