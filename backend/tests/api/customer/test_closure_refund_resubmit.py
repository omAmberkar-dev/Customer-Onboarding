"""A closure or refund request LAS returned to the customer, corrected and sent again (LAS Central contract, 2026-12-07): the SAME request is updated
in SAP and its open round closed last. SAP is a recording fake; nothing leaves the process."""
import pytest
from flask import Flask, g

from portal.api.customer import customer_loan_closure as closure
from portal.api.customer import customer_refund_requests as refund
from portal.integrations import sap_client
from portal.services import rejections, sap_loans

ROUND = {"round_no": 1, "etag": 'W/"9"', "overall_remark": "Fix it", "whole_application": True}


class Recorder:
    def __init__(self):
        self.calls = []

    def note(self, *call):
        self.calls.append(call)
        return {}

    def names(self):
        return [call[0] for call in self.calls]


@pytest.fixture
def rec(monkeypatch):
    r = Recorder()
    monkeypatch.setattr(sap_loans, "patch", lambda key, path, body, etag: r.note("patch", key, path, body, etag))
    monkeypatch.setattr(sap_loans, "post", lambda key, body: r.note("post", key, body))
    monkeypatch.setattr(sap_loans, "delete", lambda key, path, etag: r.note("delete", key, path, etag))
    monkeypatch.setattr(rejections, "resubmit_round", lambda *a: r.note("resubmit", *a))
    monkeypatch.setattr(closure.sap_core, "audit", lambda *a, **k: None)
    monkeypatch.setattr(refund.sap_core, "audit", lambda *a, **k: None)
    monkeypatch.setattr(sap_loans, "customer", lambda vid: {"vendor_id": vid, "business_partner": "700000800", "vendor_legal_name": "Acme"})
    return r


def call(view, request_id, body):
    while hasattr(view, "__wrapped__"):
        view = view.__wrapped__
    with Flask(__name__).test_request_context(json=body):
        g.vendor = {"vendor_id": "CR1"}
        response = view(request_id)
        out, status = response if isinstance(response, tuple) else (response, 200)
        return out.get_json(), status


def rows_of(monkeypatch, **by_key):
    monkeypatch.setattr(sap_loans, "rows", lambda key, flt=None, **k: by_key.get(key, []))


# ---- closure -------------------------------------------------------------------------------------------------------------------------

CLOSURE = {"ClosureReqId": "CL-1", "CustomerId": "CR1", "SanctionNo": "S1", "CompanyCode": "9990", "SrNo": "5", "Status": "RETURNED", "Note": "old",
           "@odata.etag": 'W/"3"'}


def test_closure_resubmit_updates_the_same_request_and_closes_the_round_last(monkeypatch, rec):
    rows_of(monkeypatch, closure_req=[CLOSURE])
    monkeypatch.setattr(rejections, "open_round", lambda t, k: ROUND if (t, k) == ("CLOSURE_REQ", "CL-1") else None)
    body, status = call(closure.resubmit_closure_request, "CL-1", {"note": "  paid   off "})
    assert status == 200 and body["request"]["note"] == "paid off"
    assert rec.names() == ["patch", "resubmit"]                                            # the record first, the round's resubmit last
    assert rec.calls[0][3:] == ({"Note": "paid off", "Status": "REQUESTED"}, 'W/"3"')
    assert rec.calls[1][1:] == ("CLOSURE_REQ", "CL-1", 1, 'W/"9"')


def test_closure_without_an_open_round_or_not_the_customers_changes_nothing(monkeypatch, rec):
    rows_of(monkeypatch, closure_req=[CLOSURE])
    monkeypatch.setattr(rejections, "open_round", lambda t, k: None)
    assert call(closure.resubmit_closure_request, "CL-1", {"note": "x"})[1] == 409
    rows_of(monkeypatch, closure_req=[])                                                    # not found for this customer
    monkeypatch.setattr(rejections, "open_round", lambda t, k: pytest.fail("no round is read for a request that is not theirs"))
    assert call(closure.resubmit_closure_request, "CL-1", {"note": "x"})[1] == 409
    assert rec.calls == []


def test_closure_note_is_checked_like_a_new_request(monkeypatch, rec):
    body, status = call(closure.resubmit_closure_request, "CL-1", {"note": "x" * 201})
    assert status == 400 and "200" in body["error"] and rec.calls == []


# ---- refund --------------------------------------------------------------------------------------------------------------------------

REQUEST = {"RefundReqId": "RF-1", "CustomerId": "CR1", "Status": "Returned", "Amount": "10", "@odata.etag": 'W/"4"'}
RECEIPT = {"receiptId": "9990-7", "available": 500.0, "amount": 500.0, "paymentDate": "2026-12-01", "sanctionNo": "S1", "disbursementNo": "D1", "reference": "UTR1"}


def refund_setup(monkeypatch, lines, offered):
    asked = {}
    rows_of(monkeypatch, refund_req=[REQUEST], refund_line=lines)
    monkeypatch.setattr(rejections, "open_round", lambda t, k: ROUND if (t, k) == ("REFUND_REQ", "RF-1") else None)
    monkeypatch.setattr(refund, "_options", lambda customer, vid, exclude=None: asked.update(exclude=exclude) or (offered, []))
    return asked


def test_refund_resubmit_rewrites_the_lines_updates_the_header_and_closes_the_round_last(monkeypatch, rec):
    old = [{"LineNo": "001", "@odata.etag": 'W/"a"'}, {"LineNo": "002", "@odata.etag": 'W/"b"'}, {"LineNo": "003", "@odata.etag": 'W/"c"'}]
    asked = refund_setup(monkeypatch, old, [RECEIPT, {**RECEIPT, "receiptId": "9990-8"}])
    body, status = call(refund.resubmit_refund_request, "RF-1", {"lines": [{"receiptId": "9990-7", "amount": 100}, {"receiptId": "9990-8", "amount": 50.5}], "note": "ok"})
    assert status == 200 and body["request"]["amount"] == 150.5 and body["request"]["status"] == "Requested"
    assert asked["exclude"] == "RF-1"                                                       # its own receipts do not count against it
    assert rec.names() == ["patch", "patch", "delete", "patch", "resubmit"]               # lines 1 and 2 updated, line 3 deleted, header, then the round
    assert "LineNo='001'" in rec.calls[0][2] and "LineNo='002'" in rec.calls[1][2] and "LineNo='003'" in rec.calls[2][2]
    assert rec.calls[3][3] == {"Amount": 150.5, "Note": "ok", "Status": "Requested"} and rec.calls[3][4] == 'W/"4"'
    assert rec.calls[4][1:] == ("REFUND_REQ", "RF-1", 1, 'W/"9"')


def test_refund_resubmit_adds_a_line_that_did_not_exist(monkeypatch, rec):
    refund_setup(monkeypatch, [{"LineNo": "001", "@odata.etag": 'W/"a"'}], [RECEIPT, {**RECEIPT, "receiptId": "9990-8"}])
    call(refund.resubmit_refund_request, "RF-1", {"lines": [{"receiptId": "9990-7", "amount": 1}, {"receiptId": "9990-8", "amount": 2}]})
    assert rec.names() == ["patch", "post", "patch", "resubmit"] and rec.calls[1][2]["RefundReqId"] == "RF-1" and rec.calls[1][2]["LineNo"] == "002"


def test_refund_resubmit_refuses_before_writing_anything(monkeypatch, rec):
    refund_setup(monkeypatch, [], [RECEIPT])
    assert call(refund.resubmit_refund_request, "RF-1", {"lines": [{"receiptId": "9990-9", "amount": 1}]})[1] == 409          # a receipt not offered
    assert call(refund.resubmit_refund_request, "RF-1", {"lines": [{"receiptId": "9990-7", "amount": 501}]})[1] == 409        # more than it has left
    assert call(refund.resubmit_refund_request, "RF-1", {"lines": []})[1] == 400                                              # shape checks as for a new request
    assert rec.calls == []


def test_refund_without_an_open_round_changes_nothing(monkeypatch, rec):
    rows_of(monkeypatch, refund_req=[REQUEST])
    monkeypatch.setattr(rejections, "open_round", lambda t, k: None)
    assert call(refund.resubmit_refund_request, "RF-1", {"lines": [{"receiptId": "9990-7", "amount": 1}]})[1] == 409
    assert rec.calls == []


def test_a_sap_refusal_is_passed_on_in_its_own_words(monkeypatch, rec):
    rows_of(monkeypatch, closure_req=[CLOSURE])
    monkeypatch.setattr(rejections, "open_round", lambda t, k: ROUND)

    def refuse(*a):
        raise sap_client.SapError("ROUND_CLOSED", "This return is already closed.", 409)

    monkeypatch.setattr(rejections, "resubmit_round", refuse)
    body, status = call(closure.resubmit_closure_request, "CL-1", {"note": "x"})
    assert status == 409 and "closed" in body["error"].lower()


def test_only_a_request_in_status_returned_can_be_resubmitted(monkeypatch, rec):
    monkeypatch.setattr(rejections, "open_round", lambda t, k: ROUND)          # even with an open round
    rows_of(monkeypatch, closure_req=[{**CLOSURE, "Status": "REQUESTED"}], refund_req=[{**REQUEST, "Status": "Requested"}])
    assert call(closure.resubmit_closure_request, "CL-1", {"note": "x"})[1] == 409
    assert call(refund.resubmit_refund_request, "RF-1", {"lines": [{"receiptId": "9990-7", "amount": 1}]})[1] == 409
    assert rec.calls == []


def test_a_returned_refund_in_the_list_carries_its_lines_and_note(monkeypatch, rec):
    rows_of(monkeypatch, refund_req=[{**REQUEST, "Note": "n"}, {**REQUEST, "RefundReqId": "RF-2"}],
            refund_line=[{"RefundReqId": "RF-1", "LineNo": "002", "ReceiptCompanyCode": "9990", "ReceiptSrNo": "8", "RefundAmount": "5"},
                         {"RefundReqId": "RF-1", "LineNo": "001", "ReceiptCompanyCode": "9990", "ReceiptSrNo": "7", "RefundAmount": "10"}])
    monkeypatch.setattr(rejections, "open_rounds", lambda t, keys: {"RF-1": {**ROUND, "returned_by": "maker"}})
    monkeypatch.setattr(rejections, "pushback_view", lambda r: {"whole": True})
    app = Flask(__name__)
    view = refund.my_refund_requests
    while hasattr(view, "__wrapped__"):
        view = view.__wrapped__
    with app.test_request_context():
        g.vendor = {"vendor_id": "CR1"}
        items = {i["id"]: i for i in view()[0].get_json()["requests"]}
    assert items["RF-1"]["note"] == "n" and items["RF-1"]["lines"] == [{"receiptId": "9990-7", "amount": 10.0}, {"receiptId": "9990-8", "amount": 5.0}]
    assert "lines" not in items["RF-2"]


def test_amounts_are_sent_to_sap_as_numbers_not_strings():
    lines, _ = refund._lines_for({"lines": [{"receiptId": "9990-7", "amount": 100.0}]}, {"9990-7": RECEIPT})
    assert all(isinstance(lines[0][k], float) for k in ("ReceiptAmount", "KeptForDues", "RefundAmount"))


def test_lines_are_matched_by_number_when_sap_returns_them_without_leading_zeros(monkeypatch, rec):
    refund_setup(monkeypatch, [{"LineNo": "1", "@odata.etag": 'W/"a"'}], [RECEIPT])
    call(refund.resubmit_refund_request, "RF-1", {"lines": [{"receiptId": "9990-7", "amount": 100}]})
    assert rec.names() == ["patch", "patch", "resubmit"]                       # line 1 is updated, never posted again
    assert "LineNo='1'" in rec.calls[0][2]                                       # addressed with the key as SAP returned it
