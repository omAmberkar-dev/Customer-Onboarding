"""Pushback Stage 1 for the other process areas (LAS Central contract, 2026-12-07): rounds of LOAN_APP / DRAWDOWN / CLOSURE_REQ / REFUND_REQ records,
read in one query, the namespaced resubmit and confirmunchanged actions, and how a drawdown reads with an open round. SAP is a fake."""
import pytest

from portal.api.customer import drawdowns
from portal.integrations import sap_client
from portal.services import rejections

R, I = rejections.RETURN, rejections.ITEM
NS = "com.sap.gateway.srvd_a2x.zfs_sd_lasreturn.v0001"


def round_row(key="9990-10000254", no="001", to="CUSTOMER", items=(), **changes):
    return {R["entity_type"]: "LOAN_APP", R["entity_key"]: key, R["round_no"]: no, R["returned_from_role"]: "MAKER", R["returned_to_role"]: to,
            R["overall_remark"]: "Redo the amount", R["returned_at"]: "2026-12-07T10:00:00Z", R["entity_round"]: 1, R["status"]: "02",
            "@odata.etag": 'W/"5"', rejections.NAV_ITEMS: list(items), **changes}


@pytest.fixture
def sap(monkeypatch):
    state = {"rows": [], "queries": [], "posts": []}

    def query(service, entity, **kwargs):
        state["queries"].append(kwargs)
        return state["rows"], None

    monkeypatch.setattr(sap_client, "query", query)
    monkeypatch.setattr(sap_client, "post", lambda service, path, body, **kwargs: state["posts"].append((path, body, kwargs)) or ({}, None))
    return state


def test_the_loan_key_is_the_one_las_writes():
    assert rejections.return_key("9990-10000254") == "9990-10000254"
    assert rejections.return_key("RQ-0001-A") == "RQ-0001-A" and rejections.return_key("REQ1") == "REQ1"   # an id without a dash is used as it is


def test_all_records_are_read_in_one_query_for_the_entity_type_with_status_02(sap):
    sap["rows"] = [round_row("9990/1", no="002"), round_row("9990/1", no="001"), round_row("9990/2")]
    found = rejections.open_rounds("LOAN_APP", ["9990/1", "9990/2", "9990/3", "9990/1"])
    assert len(sap["queries"]) == 1
    flt = sap["queries"][0]["filter"]
    assert "entity_type eq 'LOAN_APP'" in flt and "status eq '02'" in flt and all(f"entity_key eq '{k}'" in flt for k in ("9990/1", "9990/2", "9990/3"))
    assert set(found) == {"9990/1", "9990/2"} and found["9990/1"]["round_no"] == 2      # the newest round of a record wins (rows come newest first)
    assert found["9990/2"]["whole_application"] is True and found["9990/2"]["etag"] == 'W/"5"'


def test_a_round_inside_las_is_never_the_customers(sap):
    sap["rows"] = [round_row("9990/1", to="MAKER", **{R["returned_from_role"]: "CHECKER"})]
    assert rejections.open_rounds("DRAWDOWN", ["9990/1"]) == {} and rejections.open_round("DRAWDOWN", "9990/1") is None


def test_more_than_twenty_keys_are_read_in_batches(sap):
    rejections.open_rounds("REFUND_REQ", [f"RF{n}" for n in range(45)])
    assert len(sap["queries"]) == 3


def test_resubmit_is_the_namespaced_round_action_with_the_rounds_etag(sap):
    rejections.resubmit_round("LOAN_APP", "9990/1", 2, 'W/"5"')
    [(path, body, kwargs)] = sap["posts"]
    assert path == f"LasReturn(entity_type='LOAN_APP',entity_key='9990/1',round_no='002')/{NS}.resubmit"
    assert body == {} and kwargs["etag"] == 'W/"5"' and kwargs["binding"] == rejections.BINDING
    rejections.resubmit_round("LOAN_APP", "9990/1", "003")
    assert sap["posts"][1][2]["etag"] == "*"                                       # without an ETag the caller knowingly overrides


def test_confirm_goes_through_the_round_with_the_full_item_key_and_the_namespaced_action(sap):
    rejections.confirm_item("LOAN_APP", "9990/1", 1, 2)
    [(path, _, _)] = sap["posts"]
    assert path.startswith("LasReturn(entity_type='LOAN_APP',entity_key='9990/1',round_no='001')/_Items(")
    assert "item_no='002'" in path and path.endswith(f"/{NS}.confirmunchanged")


# ---- a drawdown with an open round ---------------------------------------------------------------------------------------------------

ITEM = {"id": "9990-5", "status": "02", "statusText": "Approved", "amount": 100.0, "returnRemark": None}


def test_a_drawdown_with_an_open_round_reads_as_returned_with_the_rounds_remark():
    round_ = rejections._round_with_items(round_row("9990/5"))
    out = drawdowns._returned(ITEM, {**round_, "etag": 'W/"5"', "entity_key": "9990/5"})
    assert out["status"] == "04" and out["returnRemark"] == "Redo the amount"
    assert out["pushback"]["whole"] is True and out["pushback"]["round"] == 1 and out["pushback"]["returnedBy"] == "maker"
    assert drawdowns._returned(ITEM, None) == {**drawdowns._drawdown(ITEM), "pushback": None}


def test_the_drawdown_list_and_the_resubmit_use_the_same_key_as_the_round():
    assert rejections.return_key(ITEM["id"]) == "9990-5"
