"""Returns (T024 round with its T025 items as the `_Items` composition): one read per round, the confirmunchanged path through the round."""
from portal.integrations import sap_client
from portal.services import rejections

R, I = rejections.RETURN, rejections.ITEM


def round_row(**changes):
    return {R["entity_type"]: "CUSTOMER", R["entity_key"]: "CR1", R["round_no"]: "002", R["returned_from_role"]: "MAKER", R["overall_remark"]: "Fix PAN",
            R["status"]: "02", rejections.NAV_ITEMS: [
                {I["item_no"]: "002", I["field_key"]: "ifsc_code", I["field_label"]: "IFSC", I["remark"]: "wrong", I["fixed"]: ""},
                {I["item_no"]: "001", I["field_key"]: "pan", I["field_label"]: "PAN", I["remark"]: "unclear", I["fixed"]: "X"}], **changes}


def test_the_open_return_comes_with_its_items_in_one_read(monkeypatch):
    seen = {}

    def fake(service, entity, **kwargs):
        seen.update(entity=entity, **kwargs)
        return [round_row()], None

    monkeypatch.setattr(sap_client, "query", fake)
    rejection = rejections.get_open_rejection("CR1")
    assert seen["entity"] == rejections.RETURNS and seen["expand"] == rejections.NAV_ITEMS
    assert rejection["round_no"] == 2 and rejection["rejected_by_role"] == "maker"
    assert [(i["field_key"], i["fixed"]) for i in rejection["items"]] == [("pan", True), ("ifsc_code", False)]   # ordered by item number
    assert rejections.open_field_keys("CR1") == {"pan", "ifsc_code"}


def test_confirm_unchanged_goes_through_the_round_and_only_for_open_items(monkeypatch):
    monkeypatch.setattr(sap_client, "query", lambda *a, **k: ([round_row()], None))
    posted = []
    monkeypatch.setattr(sap_client, "post", lambda service, path, body, **kwargs: posted.append(path) or ({}, None))
    assert rejections.confirm_unchanged("CR1", ["pan", "ifsc_code"]) == ["ifsc_code"]   # pan is already fixed: nothing to confirm
    round_path = sap_client.entity_path(rejections.RETURNS, **{R["entity_type"]: "CUSTOMER", R["entity_key"]: "CR1", R["round_no"]: "002"})
    child = sap_client.key_predicate(**{I["entity_type"]: "CUSTOMER", I["entity_key"]: "CR1", I["round_no"]: "002", I["item_no"]: "002"})
    # full composite key, 3-char string numbers, and the action's namespace-qualified name (verified in $metadata, 2026-12-07)
    assert posted == [f"{round_path}/{rejections.NAV_ITEMS}{child}/com.sap.gateway.srvd_a2x.zfs_sd_lasreturn.v0001.confirmunchanged"]
    assert "round_no='002'" in posted[0] and "item_no='002'" in posted[0]


def test_no_open_round_is_none(monkeypatch):
    monkeypatch.setattr(sap_client, "query", lambda *a, **k: ([], None))
    assert rejections.get_open_rejection("CR1") is None and rejections.open_field_keys("CR1") == set()
