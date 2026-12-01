"""Dry run of a New Loan Application: prints the SAP requests the portal WOULD send, without calling SAP.

Run from the backend folder:  .venv\\Scripts\\python scripts\\dry_run_application.py
Nothing is written to SAP. Every SAP call is replaced by a recorder.
"""
import json
import logging
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
logging.disable(logging.CRITICAL)

from portal.api.customer import las_forms, loan_applications as la  # noqa: E402
from portal.integrations import sap_client  # noqa: E402
from portal.services import customer_readiness as cr, sap_loans  # noqa: E402

cr.guard = lambda *a, **k: None
sap_loans.customer = lambda vid: {"business_partner": "700000815", "vendor_legal_name": "BHARTI AIRTEL LIMITED",
                                  "vendor_type": "Organization", "vendor_id": 1}
sap_loans.rows = lambda *a, **k: []
os.environ.setdefault("SAP_COMPANY_CODE", "9990")

sent = []


def recorder(service, method, path="", **kw):
    sent.append({"service": service, "method": method, "path": path, "json": kw.get("json")})
    return ({"CompanyCode": "9990", "SrNo": "99999999", "Status": "01"}, None)


sap_client.request = recorder
la._audit = lambda *a, **k: None

form = {
    "startDate": "2026-12-01", "requested": 525525, "purpose": "test", "penalCharges": 18,
    "collateralLines": [{"productType": "E", "securityClass": "1", "quantity": 500,
                         "collateralValue": 2102.1, "ltvPercent": 50}],
}
body, status = la.create_application(1, las_forms._application_values(form))
print("HTTP STATUS the portal would return:", status, "| body:", json.dumps(body, default=str)[:300])
for req in sent:
    print("\n== SAP", req["method"], req["service"], req["path"])
    print(json.dumps(req["json"], default=str, indent=1))
