"""The Notification Center and the header bell on SAP (notification_center.py, notifications_feed.py, sap_loans read marks).

Mocked: sap_loans.rows / post / finance, sap_customers.get and sap_core.history stand in for SAP. Nothing here calls the network.
Does not import the Flask application (app.py), so it runs with --noconftest while the app is being wired.
"""
from datetime import date

import pytest
from flask import Flask, g

from portal.api.customer import notification_center, notifications_feed
from portal.integrations import sap_client
from portal.services import sap_core, sap_customers, sap_loans

TODAY = date(2026, 11, 20)


@pytest.fixture(autouse=True)
def vendor_context():
    """The readers log through flask.g (the signed-in customer), so each test runs inside a bare app context."""
    with Flask(__name__).app_context():
        g.vendor = {"vendor_id": "42", "stage": "active"}
        yield


# --- the communication list (T033) ---------------------------------------------------------------------------------------

def test_a_sap_communication_reads_as_the_list_item_in_naive_utc():
    row = {"CommId": "15", "CommType": "memo", "Subject": "Sanction memo", "SentAt": "2026-11-18T17:47:10+05:30",
           "DocKind": "sanction", "DocId": "900", "ApplicationRef": "100411", "SourceKey": "sanction:1000-12:raised:x"}
    item = notification_center._communication(notification_center._from_sap(row))
    assert item["id"] == "comm-15"
    assert item["at"] == "2026-11-18T12:17:10"
    assert item["category"] == "sanction"
    assert item["link"] == "/loans?sanction=900"
    assert item["step"] is None  # a memo carries no workflow step


def test_category_and_link_follow_the_notice_type():
    assert notification_center._category("memo", None, "drawdown") == "disbursement"
    assert notification_center._category("collateral", "collateral-repayment:1000-5:x") == "prepayment"
    assert notification_center._category("collateral", "collateral-shortfall:1000-5:x") == "limit"
    assert notification_center._category("refund", "refund-paid:1000-RF1") == "refund"
    row = {"type": "receipt", "source_key": "receipt:1000-00000042:x"}
    assert notification_center._record_link(row) == "/payments?receipt=00000042"


def test_a_html_body_is_sanitised_when_returned():
    content, fmt = notification_center._content("<p>Hi</p><script>alert(1)</script>")
    assert fmt == "html"
    assert "<script" not in content


def test_read_state_marks_are_the_customers_own(monkeypatch):
    calls = []

    def fake_rows(key, flt=None, **kwargs):
        calls.append((key, flt))
        return [{"ItemId": "comm-15"}, {"ItemId": "agr-x-v1-issued"}]

    monkeypatch.setattr(sap_loans, "rows", fake_rows)
    assert sap_loans.read_marks("42") == {"comm-15", "agr-x-v1-issued"}
    assert calls == [("comm_read", "CustomerId eq '42'")]


def test_marking_read_skips_marks_that_exist(monkeypatch):
    posted = []

    def fake_post(key, body):
        if body["ItemId"] == "comm-2":
            raise sap_client.SapError("DUPLICATE_KEY", "exists", 409)
        posted.append((key, body["ItemId"]))
        return {}

    monkeypatch.setattr(sap_loans, "post", fake_post)
    sap_loans.mark_read("42", ["comm-1", "comm-2"], "2026-11-20T10:00:00")
    assert posted == [("comm_read", "comm-1")]


# --- the bell (notifications_feed.py) ------------------------------------------------------------------------------------

def test_finance_marks_overdue_lines_and_the_next_instalment(monkeypatch):
    schedule = [
        {"dueDate": "2026-11-10", "outstanding": 1500.0, "status": "due"},
        {"dueDate": "2026-11-25", "outstanding": 900.0, "status": "due"},
        {"dueDate": "2026-12-25", "outstanding": 700.0, "status": "due"},
        {"dueDate": "2026-11-01", "outstanding": 0, "status": "paid"},
    ]
    monkeypatch.setattr(sap_loans, "finance", lambda vendor_id: {"customerNo": "1", "schedule": schedule, "payments": []})
    body = notifications_feed._finance("42", TODAY)
    assert body["summary"]["overdue"] == 1500.0
    assert body["summary"]["nextDue"] == {"date": "2026-11-25", "total": 900.0}
    items = {i["id"]: i for i in notifications_feed.finance_items(body, TODAY)}
    assert items["overdue-2026-11-10"]["kind"] == "action"


def test_a_disbursed_drawdown_is_a_bell_item_and_an_undisbursed_one_is_not():
    rows = [
        {"transactionNo": "23000068", "startDate": "2026-11-18", "amount": 1000000.0},
        {"transactionNo": "", "startDate": "2026-11-18", "amount": 5.0},
    ]
    items = notifications_feed.drawdown_items(rows, TODAY)
    assert [i["id"] for i in items] == ["disbursed-23000068"]
    assert items[0]["title"].endswith("disbursed to you")


def test_onboarding_history_gives_the_round_and_an_open_return(monkeypatch):
    monkeypatch.setattr(sap_customers, "get", lambda vendor_id: {"submission_round": 2, "submitted_at": "2026-11-15T09:00:00Z"})
    names = sap_core.P_EVENT

    def row(seq, action, role, at, round_no=None, remark=None):
        return {names["seq"]: seq, names["action"]: action, names["actor_role"]: role, names["at"]: at, names["round"]: round_no or 0,
                names["remark"]: remark or "", names["after_json"]: ""}

    history = [
        row(1, "submitted", "customer", "2026-11-10T09:00:00Z"),
        row(2, "returned", "maker", "2026-11-12T09:00:00Z", 1, "PAN unclear"),
        row(3, "resubmitted", "customer", "2026-11-14T09:00:00Z", 2),
    ]
    monkeypatch.setattr(sap_core, "history", lambda obj_type, obj_key, **kwargs: history)
    records = notifications_feed._onboarding_records("42", "maker_review")
    assert records["rejections"][0]["resubmitted_at"] == "2026-11-14T09:00:00"
    assert records["vendor"]["submission_round"] == 2


def test_a_read_failure_is_named_and_the_rest_of_the_bell_still_shows(monkeypatch):
    def broken(vendor_id, stage):
        raise sap_client.SapError("SAP_UNAVAILABLE", "down", 503)

    monkeypatch.setattr(notifications_feed, "_onboarding_records", broken)
    monkeypatch.setattr(notifications_feed, "_agreement_reader", lambda vendor_id: [])
    monkeypatch.setattr(notifications_feed, "_communications", lambda vendor_id: [])
    items, unavailable = notifications_feed._feed("42", "maker_review", TODAY)
    assert unavailable == ["onboarding"]
    assert isinstance(items, list)


def test_the_bell_keeps_at_most_max_items_actions_first(monkeypatch):
    many = [{"id": f"x{i}", "kind": "update", "on": "2026-11-19", "_at": f"2026-11-19~{i:03d}", "detail": [], "_pinned": False}
            for i in range(notifications_feed.MAX_ITEMS + 5)]
    many.append({"id": "act", "kind": "action", "on": "2026-01-01", "_at": "2026-01-01", "detail": [], "_pinned": True})
    monkeypatch.setattr(notifications_feed, "onboarding_items", lambda *args: many)
    monkeypatch.setattr(notifications_feed, "_agreement_reader", lambda vendor_id: [])
    monkeypatch.setattr(notifications_feed, "_communications", lambda vendor_id: [])
    monkeypatch.setattr(notifications_feed, "_onboarding_records", lambda vendor_id, stage: {"vendor": {}, "audit": [], "rejections": []})
    items, _ = notifications_feed._feed("42", "maker_review", TODAY)
    assert len(items) == notifications_feed.MAX_ITEMS
    assert items[0]["id"] == "act"


def test_a_stamp_from_sap_is_naive_utc_text():
    assert notifications_feed._stamp("2026-11-18T17:47:10+05:30") == "2026-11-18T12:17:10"
    assert notifications_feed._stamp(None) is None
