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


def test_a_repaid_loan_stays_a_facility_with_nothing_available():
    repaid = sanction(id="9990-2", sanctionNo="100144", status="02")
    drawn = drawdown(id="9990-7", srNo="7", transactionNo="23000070", sanctionNo="100144", amount=250000.0)
    out = sap_loans.finance_figures([repaid], [drawn], [], [], [], TODAY, closed={"100144"})
    f = out["facilities"][0]
    assert (f["status"], f["sanctionedAmount"], f["utilised"], f["available"]) == ("repaid", 1000000.0, 250000.0, 0.0)


def test_closed_sanctions_come_from_approved_closure_rows(monkeypatch):
    rows = {"closure_req": [{"ClosureReqId": "CL-1", "Status": "INITIATED", "SanctionNo": "100143"},
                            {"ClosureReqId": "CL-2", "Status": "INITIATED", "SanctionNo": "100144"},
                            {"ClosureReqId": "CL-3", "Status": "DECLINED", "SanctionNo": "100145"}],
            "closure": [{"CustReqId": "CL-1", "Zstatus": "05"}, {"CustReqId": "CL-2", "Zstatus": "01"}]}
    def fake_rows(key, flt=None, **k):
        if key == "closure_req":
            return rows["closure_req"]
        wanted = flt.split("'")[1]  # "CustReqId eq 'CL-1'"
        return [c for c in rows["closure"] if c["CustReqId"] == wanted]

    monkeypatch.setattr(sap_loans, "rows", fake_rows)
    monkeypatch.setattr(sap_loans, "customer_filter", lambda key, me: "")
    assert sap_loans.closed_sanction_numbers({"business_partner": "7"}) == {"100143"}


def test_the_disbursement_flow_is_never_a_due(monkeypatch):
    rows = {"sanction": [], "drawdown": [], "receipt": [], "closure_req": [],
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


def test_a_sanction_carries_its_agreement_and_pledge_dates_for_the_tracker():
    base = {"CompanyCode": "9990", "SrNo": "1", "Status": "01", "SancStage": "10", "CheckerApprovedOn": "2026-12-01"}
    waiting = sap_loans.sanction_item(base)
    assert waiting["checkerApprovedOn"] == "2026-12-01" and waiting["agreementSignedOn"] is None and waiting["pledge"]["state"] == "not_started"
    signed = sap_loans.sanction_item({**base, "AgreementSignedOn": "2026-12-02"})
    assert signed["pledge"] == {"state": "initiated", "initiatedOn": "2026-12-02", "pledgedOn": "", "lines": []}
    done = sap_loans.sanction_item({**base, "AgreementSignedOn": "2026-12-02", "PledgedOn": "2026-12-03", "TpiStatus": ""})
    assert done["pledge"]["state"] == "pledged" and done["pledge"]["pledgedOn"] == "2026-12-03"   # TpiStatus is blank on pledged sanctions


def test_the_journey_reads_a_signed_copy_in_t015_as_the_agreement_signed(monkeypatch):
    sanction = {"CompanyCode": "9990", "SrNo": "10000299", "Status": "01", "SancStage": "10", "CheckerApprovedOn": "2026-12-01"}
    docs = [{"Comments": "type=D04 v1 sha256=x", "DocDate": "2026-12-01"}, {"Comments": "type=D05 v1 sha256=y", "DocDate": "2026-12-02"}]
    monkeypatch.setattr(sap_loans, "customer", lambda vid: {"business_partner": "7", "vendor_legal_name": "X"})
    monkeypatch.setattr(sap_loans, "customer_filter", lambda key, me: "")
    monkeypatch.setattr(sap_loans, "rows", lambda key, *a, **k: {"sanction": [sanction], "sanction_doc": docs}.get(key, []))
    out = sap_loans.journey("CR1", "active")["sanctions"][0]
    assert out["agreementSignedOn"] == "2026-12-02" and out["pledge"]["state"] == "not_started"   # signed, but SAP has not sent the securities yet
    monkeypatch.setattr(sap_loans, "rows", lambda key, *a, **k: {"sanction": [sanction], "sanction_doc": docs[:1]}.get(key, []))
    assert sap_loans.journey("CR1", "active")["sanctions"][0]["agreementSignedOn"] is None   # only an offered copy: still to be signed


def test_the_journey_gives_drawdowns_in_las_words(monkeypatch):
    drawdowns = [{"CompanyCode": "9990", "SrNo": "1", "Status": "01"},
                 {"CompanyCode": "9990", "SrNo": "2", "Status": "02", "TransactionNo": "80000031"},
                 {"CompanyCode": "9990", "SrNo": "3", "Status": "02", "TransactionNo": "80000032"},
                 {"CompanyCode": "9990", "SrNo": "4", "Status": "02"},
                 {"CompanyCode": "9990", "SrNo": "5", "Status": "03"}]
    dues = [{"Zflow": "1110", "Zamt": "100", "ZaAmt": "100", "ZdisburseRfha": "80000032"},          # paid in full: settled
            {"Zflow": "1110", "Zamt": "500", "ZaAmt": "0", "ZdisburseRfha": "80000031"}]            # still owing: disbursed
    monkeypatch.setattr(sap_loans, "customer", lambda vid: {"business_partner": "7", "vendor_legal_name": "X"})
    monkeypatch.setattr(sap_loans, "customer_filter", lambda key, me: "")
    monkeypatch.setattr(sap_loans, "rows", lambda key, *a, **k: {"drawdown": drawdowns, "due": dues}.get(key, []))
    out = sap_loans.journey("CR1", "active")["drawdowns"]
    assert [d["status"] for d in out] == ["requested", "disbursed", "settled", "approved", "not_approved"]
    assert out[1]["statusCode"] == "02"
