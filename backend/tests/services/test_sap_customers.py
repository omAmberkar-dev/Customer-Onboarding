"""The customer record read from SAP (portal/services/sap_customers.py): names, codes, stages and the lookups. No network."""
import pytest

from portal.core import auth
from portal.integrations import sap_client
from portal.services import sap_customers

ROW = {
    "@odata.etag": 'W/"1"', "RequestID": "CR00000001", "Email": "a@b.co", "ClientName": "Acme", "CustomerType": "02",
    "MsmeStatus": "01", "Pan": "ABCDE1234F", "Gstin": "", "PortalStatus": "04", "PortalPwdHash": "abc", "EmailSlot": "ACTIVE",
    "CreatedBy": "FS_DEV", "LocalLastChangedAt": "2026-11-26T10:00:00Z",
}


def test_a_row_becomes_a_vendor_shaped_dict_without_secrets():
    row = sap_customers.to_portal(ROW)
    assert row["vendor_id"] == "CR00000001" and row["vendor_legal_name"] == "Acme"
    assert row["vendor_type"] == "Organization" and row["msme_status"] == "Registered"
    assert row["gstin"] is None                      # blank SAP string -> None, like the old NULL
    assert row["stage"] == auth.STAGE_RETURNED and row["etag"] == 'W/"1"'
    assert "password_hash" not in row and "CreatedBy" not in row and "email_slot" not in row


def test_the_login_lookup_may_ask_for_the_secrets():
    row = sap_customers.to_portal(ROW, include_secrets=True)
    assert row["password_hash"] == "abc" and row["email_slot"] == "ACTIVE"


def test_every_portal_status_has_a_stage_and_unknown_opens_nothing():
    assert {sap_customers.stage_for(code) for code in ("02", "07", "08", "09")} == {auth.STAGE_ACTIVE}
    assert sap_customers.stage_for("05") == auth.STAGE_CHECKER_REVIEW and sap_customers.stage_for("10") == auth.STAGE_CHANGE_REQUESTED
    assert sap_customers.stage_for("") == auth.STAGE_REJECTED and sap_customers.stage_for("99") == auth.STAGE_REJECTED


def test_writing_normalises_email_pan_and_codes_and_drops_unknown_keys():
    sent = sap_customers.to_sap({"email": " A@B.CO ", "pan": "abcde1234f", "vendor_type": "Individual", "msme_status": "Not applicable",
                                 "stage": "active", "vendor_id": "CR1", "junk": 1, "gstin": None})
    assert sent == {"Email": "a@b.co", "Pan": "ABCDE1234F", "CustomerType": "01", "MsmeStatus": "03", "Gstin": ""}


def test_a_legacy_customer_type_takes_the_agreed_default_but_a_code_is_kept():
    assert sap_customers.to_sap({"vendor_type": "Private limited company"}) == {"CustomerType": "02"}
    assert sap_customers.to_sap({"vendor_type": "01"}) == {"CustomerType": "01"}


def test_by_email_filters_lower_case_and_skips_rejected_rows(monkeypatch):
    seen = {}

    def fake_query(service, entity_set, **kwargs):
        seen.update(service=service, entity_set=entity_set, **kwargs)
        return [ROW], None

    monkeypatch.setattr(sap_client, "query", fake_query)
    found = sap_customers.by_email("  O'Neil@Example.COM ", include_secrets=True)
    assert found["vendor_id"] == "CR00000001"
    assert seen["filter"] == "Email eq 'o''neil@example.com' and PortalStatus ne '03'"
    assert seen["service"] == "zfs_sd_lasweb" and seen["entity_set"] == "LasWebTP" and seen["binding"] == "zfs_sb_lasweb_o4_api"


def test_by_email_with_nothing_makes_no_call(monkeypatch):
    monkeypatch.setattr(sap_client, "query", lambda *a, **k: pytest.fail("no call expected"))
    assert sap_customers.by_email("  ") is None


def test_get_returns_none_for_a_missing_customer_and_raises_otherwise(monkeypatch):
    def missing(*a, **k):
        raise sap_client.SapError("NOT_FOUND", "Not found.", 404)

    monkeypatch.setattr(sap_client, "get", missing)
    assert sap_customers.get("CR9") is None

    def down(*a, **k):
        raise sap_client.SapError("SAP_UNREACHABLE", "x", 503)

    monkeypatch.setattr(sap_client, "get", down)
    with pytest.raises(sap_client.SapError):
        sap_customers.get("CR9")


def test_get_uses_the_key_predicate_and_keeps_the_etag(monkeypatch):
    calls = []

    def fake_get(service, path, **kwargs):
        assert kwargs["binding"] == "zfs_sb_lasweb_o4_api"
        calls.append(path)
        return {"RequestID": "CR1", "PortalStatus": "09"}, 'W/"7"'

    monkeypatch.setattr(sap_client, "get", fake_get)
    row = sap_customers.get("CR1")
    assert calls == ["LasWebTP(RequestID='CR1')"] and row["etag"] == 'W/"7"' and row["stage"] == auth.STAGE_ACTIVE


def test_pan_taken_excludes_the_customers_own_row(monkeypatch):
    seen = {}

    def fake_query(service, entity_set, **kwargs):
        seen.update(kwargs)
        return [], None

    monkeypatch.setattr(sap_client, "query", fake_query)
    assert sap_customers.pan_taken("abcde1234f", exclude_request_id="CR1") is False
    assert seen["filter"] == "Pan eq 'ABCDE1234F' and PortalStatus ne '00' and PortalStatus ne '03' and RequestID ne 'CR1'"


def test_the_makers_own_status_field_is_never_mistaken_for_the_portal_status():
    row = sap_customers.to_portal({"RequestID": "CR1", "status": "02", "PortalStatus": "04", "IsDraft": "X"})
    assert row["status"] == "04" and row["stage"] == auth.STAGE_RETURNED and row["is_draft"] is True
    assert sap_customers.to_sap({"is_draft": False}) == {"IsDraft": ""}


def test_signup_sets_portal_status_00_and_registered_at_because_sap_leaves_them_blank(monkeypatch):
    sent = {}

    def fake_post(service, entity_set, body, **kwargs):
        sent.update(body)
        return {"RequestID": "CR1", "PortalStatus": body["PortalStatus"], "Email": body["Email"]}, 'W/"1"'

    monkeypatch.setattr(sap_client, "post", fake_post)
    created = sap_customers.create({"email": " A@B.CO "}, secrets={"password_hash": "h"})
    assert sent["PortalStatus"] == "00" and sent["RegisteredAt"].endswith("Z") and sent["Email"] == "a@b.co"
    assert created["stage"] == auth.STAGE_DRAFT      # not "rejected": a blank status would have read as rejected


def test_by_email_prefers_the_live_row_over_a_maker_row_with_the_same_address(monkeypatch):
    maker = {"RequestID": "1000000045", "Email": "a@b.co", "PortalStatus": "", "Source": "MAKER", "EmailSlot": "", "PortalPwdHash": ""}
    live = {"RequestID": "CR00000076", "Email": "a@b.co", "PortalStatus": "09", "Source": "MIGRATED", "EmailSlot": "ACTIVE", "PortalPwdHash": "h"}
    monkeypatch.setattr(sap_client, "query", lambda *a, **k: ([maker, live], None))
    found = sap_customers.by_email("A@B.CO", include_secrets=True, include_rejected=True)
    assert found["vendor_id"] == "CR00000076" and found["password_hash"] == "h"


def test_partner_by_email_takes_the_single_partner_and_refuses_two(monkeypatch):
    asked = {}

    def fake_query(service, entity_set, **kwargs):
        asked.update(kwargs)
        return [{"RequestID": "1000000045", "BusinessPartner": "700000787"}], None

    monkeypatch.setattr(sap_client, "query", fake_query)
    assert sap_customers.partner_by_email(" A@B.CO ") == "700000787"
    assert "Email eq 'a@b.co'" in asked["filter"] and "BusinessPartner ne ''" in asked["filter"]
    monkeypatch.setattr(sap_client, "query", lambda *a, **k: ([{"BusinessPartner": "1"}, {"BusinessPartner": "2"}], None))
    assert sap_customers.partner_by_email("a@b.co") is None
    assert sap_customers.partner_by_email("") is None


def test_the_loans_customer_gets_the_partner_of_the_same_email_when_its_own_row_has_none(monkeypatch):
    from portal.services import sap_loans
    monkeypatch.setattr(sap_customers, "get", lambda vid, **k: {"vendor_id": vid, "email": "a@b.co", "business_partner": None})
    monkeypatch.setattr(sap_customers, "partner_by_email", lambda email: "700000787")
    assert sap_loans.customer("CR1")["business_partner"] == "700000787"
    monkeypatch.setattr(sap_customers, "get", lambda vid, **k: {"vendor_id": vid, "email": "a@b.co", "business_partner": "5"})
    assert sap_loans.customer("CR1")["business_partner"] == "5"      # its own partner is kept
