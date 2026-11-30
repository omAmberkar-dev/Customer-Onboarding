"""The finance figures worked out from SAP rows (sap_loans.finance_figures / due_status / flow_kind), after LAS's customer-finance.mjs. No network."""
from portal.services import sap_loans

TODAY = "2026-12-01"


def sanction(**over):
    return {"id": "9990-1", "srNo": "1", "sanctionNo": "100143", "status": "02", "currency": "INR", "maxLoanAmount": 1000000.0,
            "proposalDate": "2026-11-01", "startDate": "2026-11-02", "endDate": "2027-11-01", **over}


def drawdown(**over):
    return {"id": "9990-5", "srNo": "5", "transactionNo": "23000068", "sanctionNo": "100143", "status": "02", "statusText": "Approved",
            "amount": 400000.0, "currency": "INR", "startDate": "2026-11-05", "endDate": "2027-02-05", "interestRate": 9.0, **over}


def line(kind, due, amount, paid=0.0, disbursement="23000068", sanction_no="100143"):
    return {"sanctionNo": sanction_no, "disbursementNo": disbursement, "kind": kind, "dueDate": due, "amount": amount, "paid": paid,
            "outstanding": amount - paid}


def test_flow_kinds_follow_las():
    assert sap_loans.flow_kind("1200") == "interest"
    assert {sap_loans.flow_kind(code) for code in ("1110", "1130", "1140", "1120")} == {"principal"}
    assert sap_loans.flow_kind("1106") == "fee" and sap_loans.flow_kind("") == "fee"


def test_due_status():
    status = lambda due, outstanding, paid=0: sap_loans.due_status({"dueDate": due, "outstanding": outstanding, "paid": paid}, TODAY)
    assert status("2026-11-30", 0) == "paid"
    assert status("2026-11-30", 10) == "overdue"
    assert status("2026-12-05", 10) == "due"           # within 7 days
    assert status("2027-01-01", 10, paid=3) == "partially_paid"
    assert status("2027-01-01", 10) == "upcoming"


def test_the_summary_adds_up_from_the_rows():
    schedule = [line("interest", "2026-11-30", 1000.0, paid=400.0), line("interest", "2026-12-31", 1100.0), line("principal", "2027-02-05", 400000.0)]
    payments = [{"status": "confirmed", "amount": 400.0}, {"status": "pending", "amount": 50.0}]
    transactions = [
        {"date": "2026-11-05", "type": "disbursement", "inflow": 400000.0, "outflow": 0, "status": "posted"},
        {"date": "2026-11-30", "type": "payment", "inflow": 0, "outflow": 400.0, "status": "posted"},
        {"date": "2026-12-01", "type": "payment", "inflow": 0, "outflow": 50.0, "status": "pending"},
    ]
    out = sap_loans.finance_figures([sanction()], [drawdown(), drawdown(id="9990-6", srNo="6", transactionNo=None, status="01", amount=100000.0)],
                                    schedule, payments, transactions, TODAY)
    f, s = out["facilities"][0], out["summary"]
    assert (f["sanctionedAmount"], f["utilised"], f["available"], f["drawdowns"]) == (1000000.0, 400000.0, 500000.0, 2)
    assert f["outstandingPrincipal"] == 400000.0 and f["status"] == "active"
    assert (s["sanctioned"], s["utilised"], s["available"], s["disbursed"]) == (1000000.0, 400000.0, 500000.0, 400000.0)
    assert (s["inflows"], s["outflows"], s["net"], s["pendingPayments"]) == (400000.0, 400.0, 399600.0, 50.0)
    assert s["overdue"] == 600.0                          # 1000 due 30 Nov, 400 paid
    assert s["outstanding"] == 400000.0 + 600.0           # principal in full, interest once due
    assert s["nextDue"] == {"date": "2026-12-31", "principal": 0.0, "interest": 1100.0, "charges": 0.0, "total": 1100.0}
    assert s["monthly"] == [{"month": "2026-11", "inflow": 400000.0, "outflow": 400.0, "net": 399600.0}]
    assert [d["status"] for d in out["drawdowns"]] == ["disbursed", "pending_approval"]


def test_a_disbursed_drawdown_without_a_scheduled_principal_has_an_unknown_outstanding():
    out = sap_loans.finance_figures([sanction()], [drawdown()], [], [], [], TODAY)
    assert out["facilities"][0]["outstandingPrincipal"] is None


def test_only_approved_sanctions_are_facilities():
    out = sap_loans.finance_figures([sanction(status="01"), sanction(id="9990-2", sanctionNo="100144", status="03")], [], [], [], [], TODAY)
    assert out["facilities"] == [] and out["summary"]["sanctioned"] == 0 and out["summary"]["nextDue"] is None


def test_the_disbursement_flow_is_never_a_due(monkeypatch):
    rows = {"sanction": [], "drawdown": [], "receipt": [],
            "due": [{"Zflow": "1106", "Zamt": "4064000", "ZaAmt": "0", "ZdueDate": "2026-11-30", "ZdisburseRfha": "1"},
                    {"Zflow": "1200", "Zamt": "100", "ZaAmt": "0", "ZdueDate": "2027-01-31", "ZdisburseRfha": "1", "Zsno": "1"}]}
    monkeypatch.setattr(sap_loans, "customer", lambda vid: {"business_partner": "7", "vendor_legal_name": "X"})
    monkeypatch.setattr(sap_loans, "rows", lambda key, *a, **k: rows[key])
    monkeypatch.setattr(sap_loans, "customer_filter", lambda key, me: "")
    body = sap_loans.finance("CR1")
    assert [line["kind"] for line in body["schedule"]] == ["interest"]


def test_a_sanction_carries_the_names_the_dashboard_table_reads():
    item = sap_loans.sanction_item({"CompanyCode": "9990", "SrNo": "10000265", "SanctionNo": "100143", "Status": "02", "ProposalDate": "2026-11-01",
                                    "MaxLoanAmount": "1500000"})
    assert (item["requestNo"], item["appliedOn"], item["limit"]) == ("10000265", "2026-11-01", 1500000.0)
