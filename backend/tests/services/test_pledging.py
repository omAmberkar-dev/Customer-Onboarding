"""Pledging after signing (services/pledging.py, integrations/tpi_pledging.py): the TPI body from SAP's rows, the stage, the duplicate check. No network."""
import pytest

from portal.integrations import tpi_pledging
from portal.services import pledging, sap_loans

T001 = {"CompanyCode": "9990", "SrNo": "10000300", "CustomerCode": "0700000787", "CustomerName": "GOOGLE", "SancStage": "10", "@odata.etag": 'W/"1"'}
LINE = {"LineNum": "10000081", "Security": "400119", "Quantity": 100.0, "CollateralValue": 1655.0, "LtvPct": 50.0}
MASTER = {"SecurityClass": "400119", "ProductType": "23C", "Isin": "INE090A01021"}
ME = {"business_partner": "700000787", "demat_id": "1208160000934521", "vendor_legal_name": "Google"}


@pytest.fixture
def sap(monkeypatch):
    s = type("S", (), {})()
    s.rows, s.patches, s.posts, s.tpi = {"sanction": [dict(T001)], "sanction_line": [LINE], "origin_line": [], "security": [MASTER]}, [], [], {"records": []}
    monkeypatch.setattr(sap_loans, "customer", lambda vid: ME)
    monkeypatch.setattr(sap_loans, "rows", lambda key, flt=None, **k: s.rows.get(key, []))
    monkeypatch.setattr(sap_loans, "patch", lambda key, path, body, etag: s.patches.append((key, path, body, etag)))
    monkeypatch.setattr(tpi_pledging, "read_list", lambda: s.tpi)
    monkeypatch.setattr(tpi_pledging, "post", lambda body: s.posts.append(body) or 201)
    return s


def test_the_body_is_the_one_tpi_holds_for_earlier_applications(sap):
    out = pledging.initiate("CR1", "9990", "10000300")
    assert out["initiated"] and len(sap.posts) == 1
    assert sap.posts[0] == {
        "CompanyCode": "9990", "SanctionNo": "10000300", "CustomerNo": "0700000787", "CustomerName": "GOOGLE",
        "Collateral": [{"LineNo": "10000081", "CollateralType": "23C", "Security": "400119", "ISIN": "INE090A01021", "DematNumber": "1208160000934521",
                       "Quantity": 100.0, "CollateralValue": 1655.0, "TotalValue": 165500.0, "LTV": 50.0, "MaxLoanAmount": 82750.0}]}


def test_a_record_tpi_already_holds_is_not_sent_again(sap):
    sap.tpi = {"records": [{"CompanyCode": "9990", "SanctionNo": "10000300", "Collateral": []}]}
    assert pledging.initiate("CR1", "9990", "10000300") == {"initiated": False, "held": True}
    assert sap.posts == []


def test_missing_collateral_data_is_refused_before_anything_is_sent(sap):
    sap.rows["security"] = [{"SecurityClass": "400119", "ProductType": "23C"}]            # no ISIN
    sap.rows["sanction_line"] = [{**LINE, "LtvPct": 0}]
    with pytest.raises(pledging.PledgingRefused) as caught:
        pledging.initiate("CR1", "9990", "10000300")
    assert "ISIN" in str(caught.value) and "LTV" in str(caught.value) and sap.posts == []


def test_the_product_type_falls_back_to_the_portals_own_t051_line(sap):
    sap.rows["security"] = [{"SecurityClass": "400119", "Isin": "INE090A01021"}]
    sap.rows["origin_line"] = [{"SecurityId": "400119", "ProductType": "23C"}]
    pledging.initiate("CR1", "9990", "10000300")
    assert sap.posts[0]["Collateral"][0]["CollateralType"] == "23C"


def test_tpi_refusing_is_reported_and_never_raised_out_of_the_signing_step(sap, monkeypatch):
    def refuse(body):
        raise tpi_pledging.TpiPledgingError("TPI refused the pledging request (HTTP 422): Collateral 1: LineNo is required.", 422)
    monkeypatch.setattr(tpi_pledging, "post", refuse)
    result = pledging.after_signature("CR1", "9990-10000300-1", "2026-12-01")
    assert result["stage"] is True and result["pledging"]["initiated"] is False and "LineNo is required" in result["pledging"]["error"]


def test_signing_moves_the_sanction_to_stage_20_once_and_then_pledges(sap):
    result = pledging.after_signature("CR1", "9990-10000300-1", "2026-12-01")
    assert result["stage"] is True and result["pledging"]["initiated"] is True
    key, path, body, etag = sap.patches[0]
    assert (key, path, body, etag) == ("sanction", "(CompanyCode='9990',SrNo='10000300')", {"SancStage": "20", "AgreementSignedOn": "2026-12-01"}, 'W/"1"')
    sap.rows["sanction"] = [{**T001, "SancStage": "20"}]
    assert pledging.mark_signed("9990", "10000300") is False and len(sap.patches) == 1      # already signed: left alone


def test_another_customers_application_is_never_sent(sap):
    sap.rows["sanction"] = [{**T001, "CustomerCode": "0700000999"}]
    with pytest.raises(pledging.PledgingRefused):
        pledging.initiate("CR1", "9990", "10000300")
    assert sap.posts == []
