"""The customer's cashflow lines, as LAS's Cashflow table shows them (LAS src/pages/collections/FlowTable.jsx, 2026-12-04).

One line per SAP TreasuryFlow of each of the customer's TRM deals (their drawdowns' transaction numbers), read from the same
service LAS reads (ZFS_SD_TRMFLOWPOST, TreasuryFlow, read only). Paid and Balance come from the customer's SAP dues (T008) for the
same deal, flow type and due date. Nothing is stored here: every read is from SAP.

Rules copied from LAS:
  * flow types with a priority are shown; a prepayment (1108) is shown as money received; every other flow type is left out
  * status, in order: Prepayment, Paid, Partly Paid, Not Invoiced (posting status not 2), Pending (due date passed, unpaid), Invoiced
  * posting text: 1 Flagged for posting, 2 Posting carried out
  * sorted by due date, then priority, then deal number
"""
import logging
from datetime import date

from portal.integrations import sap_client
from portal.services import sap_loans

log = logging.getLogger(__name__)

FLOW_SERVICE = "zfs_sd_trmflowpost"
FLOW_BINDING = "zfs_sb_trmflowpost_o4_api"
FLOW_ENTITY = "TreasuryFlow"
FLOW_SELECT = ",".join([
    "CompanyCode", "FinancialTransaction", "FinancialInstrumentActivity", "FinTransFlowNumber", "FinancialInstrumentProductType",
    "FinTransFlowType", "FinTransFlowPaytAmt", "FinTransFlowPaytAmtCrcy", "FinTransFlowPaytAmtDirection", "FinTransFlowPaymentDate",
    "FinTransFlowPaymentDueDate", "FinTransFlowPostingStatus", "FinTransFlowPostingRelease", "FinTransFlowCreationDate", "FinTransFlowCreationTime",
])
# LAS's CASHFLOW_TYPES (FlowTable.jsx): the flow types shown, with their description and allocation priority.
FLOW_TYPES = {
    "1110": ("Principal Repayment", 4), "1120": ("Final Repayment", 4), "1130": ("Instalment Repayment", 4),
    "1140": ("Annuity Repayment", 4), "1200": ("Loan Interest Due", 2), "1901": ("Loan: Processing Fees", 1),
}
PREPAYMENT_FLOW = "1108"
POSTING_TEXT = {"1": "Flagged for posting", "2": "Posting carried out"}
INVOICED = "2"


def _text(value):
    return str(value if value is not None else "").strip()


def _deals(me):
    """The TRM deals of this customer, as {(company code, deal): drawdown info}: the transaction numbers of their drawdowns
    (a drawdown not yet made has none). The info is what LAS's pop-up heads each drawdown with: sanction, amount, start date."""
    rows = sap_loans.rows("drawdown", sap_loans.customer_filter("drawdown", me), top=500)
    out = {}
    for r in rows:
        deal = _text(r.get("TransactionNo"))
        if not deal:
            continue
        company = _text(r.get("CompanyCode"))
        out[(company, deal)] = {
            "companyCode": company, "drawdown": deal, "sanctionNo": _text(r.get("SanctionNo")),
            "amount": float(r.get("DrawdownAmount") or 0), "currency": _text(r.get("Currency")) or "INR", "startDate": _text(r.get("StartDate"))[:10],
        }
    return dict(sorted(out.items()))


def _paise(value):
    """LAS's paise(): whole paise, so amounts are compared exactly."""
    return round(float(value or 0) * 100)


def _day(value):
    return _text(value)[:10]


def _dues(me):
    """This customer's SAP dues (T008 rows, as LAS's readCompanyDues reads them)."""
    return sap_loans.rows("due", sap_loans.customer_filter("due", me), top=2000)


def _due_of(flow, dues):
    """LAS's dueOfFlow: the T008 row of this flow (same deal, flow type, company code, and pay or due date). When SAP holds several
    of one flow type on the same date, the row of this very flow (by its creation date and time), else the latest one."""
    same = [
        r for r in dues
        if _text(r.get("ZdisburseRfha")).lstrip("0") == _text(flow["deal"]).lstrip("0")
        and _text(r.get("Zflow")) == _text(flow["flowType"])
        and (not flow["companyCode"] or _text(r.get("Zbukrs")) == _text(flow["companyCode"]))
        and ((_day(r.get("ZpayDate")) and _day(r.get("ZpayDate")) == _day(flow["paymentDate"])) or (_day(r.get("ZdueDate")) and _day(r.get("ZdueDate")) == _day(flow["dueDate"])))
    ]
    if len(same) < 2:
        return same[0] if same else None
    created = lambda r: f"{_text(r.get('ZcDate'))}{_text(r.get('ZcTime'))}"
    exact = next((r for r in same if _day(r.get("ZcDate")).replace("-", "") == flow["createdOn"].replace("-", "") and _text(r.get("ZcTime")).replace(":", "") == flow["createdAt"].replace(":", "")), None)
    return exact or max(same, key=created)


def _payment(flow, dues):
    """LAS's flowPayment on a flow: settlement, paid and balance (in rupees). Dues not readable (dues None) claims nothing."""
    if dues is None:
        return None, None, None
    due = _due_of(flow, dues)
    amount = abs(_paise(flow["amount"]))
    if not due or not _paise(due.get("Zamt")) > 0:
        settlement = "unpaid"
    else:
        allocated = _paise(due.get("ZaAmt"))
        balance_p = allocated - _paise(due.get("Zamt"))
        balance_p = max(0, balance_p) if due.get("ZaFull") is True else min(0, balance_p)
        remaining = max(0, -balance_p)
        settlement = "paid" if remaining == 0 else ("partial" if allocated > 0 else "unpaid")
    if settlement == "paid":
        return settlement, amount / 100, 0.0
    if settlement == "partial":
        paid = min(max(0, _paise(due.get("ZaAmt"))), amount)
        return settlement, paid / 100, (amount - paid) / 100
    return settlement, 0.0, amount / 100


def _flows(company, deal):
    """One deal's TreasuryFlow rows (LAS's DEAL_FLOW_SELECT), read from SAP. A deal SAP cannot read raises SapError."""
    rows, _ = sap_client.query(FLOW_SERVICE, FLOW_ENTITY, binding=FLOW_BINDING, select=FLOW_SELECT, top=500,
                               filter=f"CompanyCode eq {sap_client.odata_string(company)} and FinancialTransaction eq {sap_client.odata_string(deal)}")
    return rows


def _status(flow_type, posting, due, settlement, today):
    """LAS's flowStatus (FlowTable.jsx): the furthest stage the line has reached, by the settlement LAS's rule gives."""
    if flow_type == PREPAYMENT_FLOW:
        return "Prepayment"
    if settlement == "paid":
        return "Paid"
    if settlement == "partial":
        return "Partly Paid"
    if posting != INVOICED:
        return "Not Invoiced"
    return "Pending" if due and due < today.isoformat() else "Invoiced"


def lines_for(me, today=None):
    """(lines, unavailable, drawdowns): the customer's cashflow lines in LAS's order, the drawdowns they belong to, and the deals SAP
    could not read."""
    today = today or date.today()
    dues = _dues(me)
    lines, unavailable = [], []
    deals = _deals(me)
    for company, deal in deals:
        try:
            flows = _flows(company, deal)
        except sap_client.SapError as err:
            log.warning("CASHFLOW_DEAL_UNREADABLE deal=%s: %s", deal, err.code)
            unavailable.append(f"{company}/{deal}")
            continue
        for f in flows:
            flow_type = _text(f.get("FinTransFlowType"))
            is_prepayment = flow_type == PREPAYMENT_FLOW
            if flow_type not in FLOW_TYPES and not is_prepayment:
                continue
            due = _text(f.get("FinTransFlowPaymentDueDate") or f.get("FinTransFlowPaymentDate"))[:10]
            posting = _text(f.get("FinTransFlowPostingStatus"))
            amount = f.get("FinTransFlowPaytAmt")
            signed = (-1 if _text(f.get("FinTransFlowPaytAmtDirection")) == "-" else 1) * abs(float(amount or 0))
            flow = {"deal": deal, "companyCode": company, "flowType": flow_type, "amount": signed, "paymentDate": _text(f.get("FinTransFlowPaymentDate"))[:10],
                    "dueDate": due, "createdOn": _text(f.get("FinTransFlowCreationDate"))[:10], "createdAt": _text(f.get("FinTransFlowCreationTime"))}
            # A prepayment is money the customer has paid: its amount shows as Amount and as Paid (2026-12-04).
            settlement, paid, balance = (None, abs(signed), None) if is_prepayment else _payment(flow, dues)
            description, priority = ("Prepayment", None) if is_prepayment else FLOW_TYPES[flow_type]
            lines.append({
                "companyCode": company, "drawdown": deal, "flowNumber": _text(f.get("FinTransFlowNumber")), "dueDate": due, "flowType": flow_type,
                "description": description, "amount": signed, "currency": _text(f.get("FinTransFlowPaytAmtCrcy")) or "INR",
                "paid": paid, "balance": balance, "priority": priority,
                "posting": " · ".join(x for x in [POSTING_TEXT.get(posting, posting), f"Act. {_text(f.get('FinancialInstrumentActivity'))}" if _text(f.get("FinancialInstrumentActivity")) else ""] if x),
                "status": _status(flow_type, posting, due, settlement, today),
            })
    lines.sort(key=lambda x: (x["dueDate"], x["priority"] if x["priority"] is not None else 99, int(x["drawdown"]) if x["drawdown"].isdigit() else 0, x["drawdown"]))
    return lines, unavailable, list(deals.values())


def totals(lines, today=None):
    """LAS's summary tiles: lines, net amount, paid, balance, overdue, and the next due line still open."""
    today = (today or date.today()).isoformat()
    # Total Paid: what the customer has paid on their dues, plus any prepayment they have made (money received, 2026-12-04).
    paid = [x["paid"] for x in lines if x["paid"] is not None]
    balance = [x["balance"] for x in lines if x["balance"] is not None]
    overdue = [x for x in lines if x["status"] == "Pending"]
    nxt = next((x for x in lines if x["flowType"] != PREPAYMENT_FLOW and (x["balance"] is None or x["balance"] > 0) and x["dueDate"] >= today), None)
    return {
        "lines": len(lines), "net": round(sum(x["amount"] for x in lines if x["amount"] is not None), 2),
        "paid": round(sum(paid), 2) if paid else None, "balance": round(sum(balance), 2) if balance else None,
        "overdueLines": len(overdue), "overdueAmount": round(sum((x["balance"] if x["balance"] is not None else abs(x["amount"] or 0)) for x in overdue), 2),
        "next": {"dueDate": nxt["dueDate"], "amount": nxt["balance"] if nxt["balance"] is not None else abs(nxt["amount"] or 0)} if nxt else None,
    }
