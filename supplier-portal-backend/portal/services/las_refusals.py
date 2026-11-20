"""LAS refusing a sanction or a drawdown request because the customer's Demat or Bank details are not on its record (2026-11-20).

The Demat and Bank details are optional when a customer is onboarded. LAS asks for the Demat details before a sanction is created and
the Bank details before a drawdown is requested, and answers HTTP 409:

    {"error": "<plain text for the customer>",
     "details": {"code": "CUSTOMER_DETAILS_MISSING", "kind": "demat" | "bank", "partner": "<number>",
                 "missing": [{"key": "dp_id", "label": "DP ID"}]}}

The customer cannot save these details to LAS's record from the portal, so besides LAS's own words the message says their relationship
manager can complete them. It is a normal refusal, not a failure: it is passed on as it is (never retried, never logged as an error),
with the kind and the missing fields so the screen can point to the right section. The SAP partner number is not passed on.
"""
CODE = "CUSTOMER_DETAILS_MISSING"
KINDS = ("demat", "bank")
RM_HINT = "Your relationship manager can also complete these details for you."


def details_missing(body):
    """The {"error", "details"} answer for the customer when `body` is LAS's CUSTOMER_DETAILS_MISSING refusal, else None."""
    if not isinstance(body, dict) or not isinstance(body.get("details"), dict) or body["details"].get("code") != CODE:
        return None
    details = body["details"]
    said = body.get("error")
    if not isinstance(said, str) or not said.strip():
        said = "Some of your Demat or Bank details are missing from your record."
    missing = [
        {"key": str(item.get("key") or ""), "label": str(item.get("label") or item.get("key") or "")}
        for item in details.get("missing") or [] if isinstance(item, dict) and (item.get("key") or item.get("label"))
    ]
    kind = details.get("kind") if details.get("kind") in KINDS else ""
    return {"error": f"{said.strip()} {RM_HINT}", "details": {"code": CODE, "kind": kind, "missing": missing}}
