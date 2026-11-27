"""Change requests (T044/T045), e-mail groups (T036-T038), the disbursement lock and the event consumer, against a scripted fake of sap_client.
Every SAP property name in the fake rows and in the assertions comes from the module's P_* dict (PROVISIONAL names), never typed out here, so
renaming a property is a one-place change in the module. Nothing touches the network."""
import json

import pytest

from portal.integrations import sap_client
from portal.services import email_groups, event_consumer, sap_core, update_requests

H = update_requests.P_HEADER
V = update_requests.P_VALUE
D = update_requests.P_DRAWDOWN
G = email_groups.P_GROUP
M = email_groups.P_MEMBER
R = email_groups.P_RECIPIENT
E = sap_core.P_EVENT
NAV = update_requests.NAV_VALUES
ACTIVE = "X"


def row(names, **values):
    """A SAP row for the given portal keys, with the SAP property names of `names`."""
    return {names[key]: value for key, value in values.items()}


HEADER = {"@odata.etag": 'W/"3"', **row(H, change_req_id="UR0000001", customer_id="CR1", kind="PROFILE", status="FORWARDED",
                                        requested_by_user="a@b.co", requested_at="2026-11-26T10:00:00Z", maker_user="maker1", checker_user="")}
VALUE_ROW = {**row(update_requests.P_VALUE_KEYS, change_req_id="UR0000001"), **row(V, field_key="city", t009_field="city", old_value="Pune", new_value="Mumbai")}


def by_entity(headers, values=None):
    """A query answer that gives T044 rows for the header entity and T045 rows for the value entity (the entities are flat: no $expand)."""
    return lambda entity_set, kwargs: headers if entity_set == update_requests.ENTITY_HEADER else (values if values is not None else [VALUE_ROW])


class Fake:
    def __init__(self):
        self.query_calls, self.post_calls, self.rows, self.post_answer, self.get_answer = [], [], [], ({}, None), ({}, None)
        self.delete_calls = []

    def query(self, service, entity_set, **kwargs):
        self.query_calls.append((service, entity_set, kwargs))
        rows = self.rows
        if isinstance(rows, Exception):
            raise rows
        return rows if not callable(rows) else rows(entity_set, kwargs), None

    def post(self, service, path="", json=None, **kwargs):
        self.post_calls.append((service, path, json, kwargs))
        answer = self.post_answer(service, path, json) if callable(self.post_answer) else self.post_answer
        if isinstance(answer, Exception):
            raise answer
        return answer

    def get(self, service, path="", **kwargs):
        if isinstance(self.get_answer, Exception):
            raise self.get_answer
        return self.get_answer


@pytest.fixture
def fake(monkeypatch):
    f = Fake()
    monkeypatch.setattr(sap_client, "query", f.query)
    monkeypatch.setattr(sap_client, "post", f.post)
    monkeypatch.setattr(sap_client, "get", f.get)
    monkeypatch.setattr(sap_client, "delete", lambda service, path, etag, **kwargs: f.delete_calls.append((path, etag)) or ({}, None))
    return f


def test_a_header_with_values_becomes_the_old_request_shape(fake):
    fake.rows = by_entity([HEADER])
    (request,) = update_requests.list_requests("CR1")
    assert request["request_id"] == "UR0000001" and request["vendor_id"] == "CR1" and request["status"] == "sent for approval"
    assert request["old_values"] == {"city": "Pune"} and request["new_values"] == {"city": "Mumbai"} and request["changed_fields"] == ["city"]
    assert request["maker_actor"] == "maker1" and request["etag"] == 'W/"3"'
    service, entity_set, kwargs = fake.query_calls[0]
    assert (service, entity_set, kwargs["binding"]) == (update_requests.SERVICE, update_requests.ENTITY_HEADER, update_requests.BINDING)
    assert f"{H['kind']} eq 'PROFILE'" in kwargs["filter"] and "expand" not in kwargs
    assert fake.query_calls[1][1] == update_requests.ENTITY_VALUES   # the values are read as their own entity


def test_status_words_map_both_ways():
    assert [update_requests.status_text(s) for s in ("REQUESTED", "FORWARDED", "APPLIED", "REJECTED", "RETURNED", "CANCELLED")] == [
        "update requested", "sent for approval", "approved", "rejected", "returned", "cancelled"]
    assert set(update_requests.OPEN_STATUSES) == {"update requested", "sent for approval"}


def header_answer(**changes):
    return lambda service, path, body: (({**HEADER, **changes}, None) if path == update_requests.ENTITY_HEADER else ({}, None))


def test_creating_a_profile_request_posts_the_header_then_one_row_per_value(fake):
    fake.post_answer = header_answer(**{H["status"]: "REQUESTED"})
    request = update_requests.create_request("CR1", {"city": "Pune", "year_established": 1999}, {"city": "Mumbai", "year_established": 2000},
                                             ["city", "year_established"], "a@b.co")
    _, path, body, kwargs = fake.post_calls[0]
    assert path == update_requests.ENTITY_HEADER and kwargs["binding"] == update_requests.BINDING
    assert body[H["kind"]] == "PROFILE" and body[H["origin"]] == "portal" and body[H["customer_id"]] == "CR1"
    assert NAV not in body and H["change_req_id"] not in body                    # flat entity, SAP numbers the header
    assert [call[1] for call in fake.post_calls[1:]] == [update_requests.ENTITY_VALUES] * 2
    assert fake.post_calls[2][2] == {**row(update_requests.P_VALUE_KEYS, change_req_id="UR0000001"),
                                     **row(V, field_key="year_established", t009_field="year_established", old_value="1999", new_value="2000")}
    assert request["status"] == "update requested" and request["changed_fields"] == ["city", "year_established"]


def test_a_long_value_is_cut_to_the_255_characters_sap_keeps(fake):
    fake.post_answer = header_answer()
    update_requests.create_request("CR1", {"street": "x" * 400}, {"street": "y" * 400}, ["street"], "a@b.co")
    value = fake.post_calls[1][2]
    assert len(value[V["old_value"]]) == 255 and len(value[V["new_value"]]) == 255


def test_a_failing_value_row_withdraws_the_header_and_raises(fake):
    def answer(service, path, body):
        return (HEADER, None) if path == update_requests.ENTITY_HEADER else sap_client.SapError("FIELD_INVALID", "bad value", 422)

    fake.post_answer = answer
    with pytest.raises(sap_client.SapError) as caught:
        update_requests.create_request("CR1", {"city": "a"}, {"city": "b"}, ["city"], "a@b.co")
    assert caught.value.code == "FIELD_INVALID"
    assert fake.delete_calls == [(f"{update_requests.ENTITY_HEADER}({H['change_req_id']}='UR0000001')", 'W/"3"')]


def test_a_header_without_a_number_is_refused_clearly(fake):
    fake.post_answer = lambda service, path, body: ({}, None)   # T044 numbering not live yet
    with pytest.raises(sap_client.SapError) as caught:
        update_requests.create_request("CR1", {"city": "a"}, {"city": "b"}, ["city"], "a@b.co")
    assert caught.value.code == "SAP_NO_KEY" and len(fake.post_calls) == 1


def test_a_second_open_request_is_sap_s_refusal(fake):
    fake.post_answer = sap_client.SapError("CR_OPEN", "open", 409)
    with pytest.raises(sap_client.SapError) as caught:
        update_requests.create_request("CR1", {}, {}, ["city"], "a@b.co")
    assert len(fake.post_calls) == 1
    assert caught.value.code == "CR_OPEN" and caught.value.status == 409


def test_the_open_request_filters_open_statuses_only(fake):
    fake.rows = by_entity([], [])
    assert update_requests.get_open_request("CR1") is None
    expected = (f"{H['customer_id']} eq 'CR1' and {H['kind']} eq 'PROFILE' and "
                f"({H['status']} eq 'REQUESTED' or {H['status']} eq 'FORWARDED')")
    assert fake.query_calls[0][2]["filter"] == expected


def test_a_missing_request_is_none(fake):
    fake.get_answer = sap_client.SapError("NOT_FOUND", "x", 404)
    assert update_requests.get_request("UR9") is None


def test_a_correction_carries_field_keys_only_and_cancelling_posts_the_action_with_the_etag(fake):
    fake.post_answer = header_answer(**{H["kind"]: "CORRECTION", H["status"]: "REQUESTED"})
    created = update_requests.create_correction("CR1", ["pan"], "a@b.co")
    assert fake.post_calls[1][2] == {**row(update_requests.P_VALUE_KEYS, change_req_id="UR0000001"), **row(V, field_key="pan", t009_field="pan")}
    assert created["changed_fields"] == ["pan"]
    fake.rows = by_entity([{**HEADER, H["kind"]: "CORRECTION", H["status"]: "REQUESTED"}])
    assert update_requests.cancel_correction("CR1") is True
    _, path, _, kwargs = fake.post_calls[-1]
    assert path == f"{update_requests.ENTITY_HEADER}({H['change_req_id']}='UR0000001')/{update_requests.ACTION_CANCEL}"
    assert kwargs["etag"] == 'W/"3"'
    fake.rows = by_entity([], [])
    assert update_requests.cancel_correction("CR1") is False


def test_the_disbursement_lock_locks_after_disbursement_and_fails_closed(fake):
    fake.rows = [{D["status"]: "disbursed"}]
    assert update_requests.disbursement_lock("CR1") == (True, update_requests.LOCKED_AFTER_DISBURSEMENT)
    assert fake.query_calls[-1][2]["select"] == D["status"]
    fake.rows = []
    assert update_requests.disbursement_lock("CR1") == (False, None)
    fake.rows = sap_client.SapError("SAP_UNREACHABLE", "x", 503)
    assert update_requests.disbursement_lock("CR1") == (True, update_requests.CANNOT_CHECK)


# --- e-mail groups ---------------------------------------------------------------------------------------------------------------

def test_a_group_s_active_members_are_its_recipients_else_the_fallback(fake):
    def rows(entity_set, kwargs):
        if entity_set == email_groups.GROUPS:
            return [row(G, group_code="SUPPORT")]
        return [row(M, email=" B@x.com "), row(M, email="a@x.com"), row(M, email="b@x.com"), row(M, email="")]

    fake.rows = rows
    assert email_groups.group_emails("SUPPORT", "fallback@x.com") == ["a@x.com", "b@x.com"]
    fake.rows = lambda entity_set, kwargs: []
    assert email_groups.group_emails("SUPPORT", "fallback@x.com") == ["fallback@x.com"]
    fake.rows = sap_client.SapError("SAP_UNREACHABLE", "x", 503)
    assert email_groups.group_emails("SUPPORT", "fallback@x.com") == ["fallback@x.com"]


def test_an_event_s_recipients_are_the_members_of_its_linked_groups(fake):
    def rows(entity_set, kwargs):
        if entity_set == email_groups.RECIPIENTS:
            return [row(R, group_code="G1"), row(R, group_code="G2")]
        if entity_set == email_groups.GROUPS:
            return [row(G, group_code="any")]
        return [row(M, email="g1@x.com")] if "'G1'" in kwargs["filter"] else [row(M, email="g2@x.com")]

    fake.rows = rows
    assert email_groups.event_emails("MSME", "") == ["g1@x.com", "g2@x.com"]
    fake.rows = lambda entity_set, kwargs: []
    assert email_groups.event_emails("MSME", "") == []


# --- the event consumer ----------------------------------------------------------------------------------------------------------

@pytest.fixture
def dropped(monkeypatch):
    keys = []
    monkeypatch.setattr(sap_core, "cache_drop", keys.append)
    return keys


def event(event_type, **fields):
    """A T030 event row: the names come from sap_core.P_EVENT; `fields` are portal keys of that dict."""
    base = {"event_type": event_type, "source_key": f"{event_type}|1", "obj_type": "CUSTOMER", "obj_key": "CR1"}
    return row(E, **{**base, **fields})


def test_an_event_drops_the_cache_rows_of_its_customer_and_nothing_else(dropped):
    event_consumer.handle(event("agreement.sent"))
    assert dropped == ["AGR:CR1", "WS:CR1"]


def test_the_customer_comes_from_the_payload_first(dropped):
    event_consumer.handle(event("communication.created", obj_type="COMM", obj_key="comm-1",
                                payload_json=json.dumps({"CustomerId": "CR7"})))
    assert dropped == ["WS:CR7", "BELL:CR7"]


def test_unknown_events_and_events_without_a_customer_are_skipped_not_fatal(dropped):
    event_consumer.handle(event("something.else"))
    event_consumer.handle(event("return.created", obj_type="LOAN_APP", obj_key="1000/1"))
    assert dropped == []


def test_handling_the_same_event_twice_is_harmless(dropped):
    event_consumer.handle(event("return.created"))
    event_consumer.handle(event("return.created"))
    assert dropped == ["WS:CR1", "READINESS:CR1"] * 2


def test_run_once_polls_with_the_handler(monkeypatch):
    seen = {}
    monkeypatch.setattr(sap_core, "poll", lambda handler, **kwargs: seen.setdefault("handler", handler) and 3)
    assert event_consumer.run_once() == 3 and seen["handler"] is event_consumer.handle
