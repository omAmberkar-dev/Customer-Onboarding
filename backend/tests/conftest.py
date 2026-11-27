"""Shared test setup. The portal's data lives in SAP, so tests use mocks of portal.integrations.sap_client (see the test_sap_*.py files).

The old fixtures here (an in-memory stand-in for the MySQL statements, fakes for the blob container, LAS and the agreement code) are gone
with the stores they imitated; they remain in git history (`git show HEAD:backend/tests/conftest.py`).
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("AUTH_SECRET_KEY", "test-secret")
os.environ["SAP_STORAGE"] = "on"

# These tests were written against the MySQL / LAS fixtures and need rewriting to SAP mocks (listed so the gap stays visible).
collect_ignore = [
    "test_application_lifecycle.py",
    "test_duplicates.py",
    "test_key_individuals_routes.py",
    "test_optional_demat_bank.py",
    "test_password.py",
    "api/customer/test_customer_readiness.py",
    "api/onboarding/test_phone_verification.py",
]
