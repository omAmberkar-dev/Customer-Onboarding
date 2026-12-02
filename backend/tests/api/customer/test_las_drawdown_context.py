"""The drawdown form's workspace (las_forms.form_workspace): the proposals LAS's Request a drawdown form needs to find a sanction to draw on."""
from portal.api.customer import las_forms
from portal.services import sap_loans

SANCTION = {"id": "9990-10000291", "companyCode": "9990", "srNo": "10000291", "sanctionNo": "100156", "startDate": "2026-11-26", "endDate": "2029-11-25",
            "currency": "INR", "requestedAmount": 120000.0, "maxLoanAmount": 120000.0, "available": 80000.0, "customerName": "GOOGLE"}
ME = {"business_partner": "700000787", "vendor_legal_name": "Google"}


def test_an_approved_sanction_becomes_a_drawable_proposal_with_its_headroom(monkeypatch):
    rows = {"sanction_line": [{"LineNum": "10000070", "Security": "400118", "Quantity": 100.0, "CollateralValue": 1353.1, "LtvPct": 50.0}],
            "security": [{"ShortName": "RELIANCE", "Isin": "INE002A01018", "ProductType": "23C"}]}
    monkeypatch.setattr(sap_loans, "rows", lambda key, *a, **k: rows.get(key, []))
    out = las_forms.form_workspace(ME, [SANCTION, {**SANCTION, "id": "9990-10000300", "srNo": "10000300", "sanctionNo": None}])
    assert [p["id"] for p in out["proposals"]] == ["9990/10000291"]                     # a sanction with no number is not a facility yet
    p = out["proposals"][0]
    assert 31 <= p["stage"] <= 80 and p["returned"] is False                            # the form's own test for "drawable"
    assert (p["sanctionNo"], p["partner"], p["customerId"], p["productId"], p["endDate"]) == ("100156", "700000787", "700000787", "LAS", "2029-11-25")
    assert p["collateralLines"] == [{"lineNo": "10000070", "securityClass": "400118", "securityId": "400118", "name": "RELIANCE", "isin": "INE002A01018",
                                     "productType": "23C", "quantity": 100.0, "unitValue": 1353.1, "ltvPercent": 50.0}]
    assert (p["interestCalc"], p["sanction"], p["rate"], p["frequency"]) == ("3", 120000.0, None, "Monthly")        # as LAS gives them
    assert out["drawingPower"] == {"9990/10000291": 80000.0}
    assert out["products"][0]["id"] == p["productId"] and out["customers"][0]["id"] == p["customerId"]


def test_no_sanction_no_workspace_rows(monkeypatch):
    monkeypatch.setattr(sap_loans, "rows", lambda key, *a, **k: [])
    assert las_forms.form_workspace(ME, []) == {"proposals": [], "requests": [], "products": [], "customers": [], "drawingPower": {}}
