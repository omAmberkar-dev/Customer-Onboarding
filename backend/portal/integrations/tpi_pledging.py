"""TPI's collateral pledging API, called by the portal itself (no LAS Central in between).

    URL    verification_endpoints.json, key PLEDGING, with the other FS TPI services (read on every call). No authentication.
    GET    <url>   every record TPI holds; there are no filters (a query parameter is answered 400):
                   {found, record_count, collateral_count, truncated, checked_at,
                    records: [{CompanyCode, SanctionNo, CustomerNo, CustomerName,
                               Collateral: [{Id, LineNo, CollateralType, Security, ISIN, DematNumber, Quantity, CollateralValue,
                                             TotalValue, LTV, MaxLoanAmount, Status, StatusDesc, CreatedAt, UpdatedAt}]}]}
                   The status is per line: 01 Initiated, 02 Pledged.
    POST   <url>   one application's body (services/pledging.py build_body); creates a record. Any 2xx is taken as accepted. An error is
                   {error, fields}: `error` is TPI's reason. Validation is sequential ("Collateral 1: LineNo is required").

Contract as LAS Central uses it (server/integrations/tpi-pledging.mjs, human 2026-11-03 / 2026-11-17), checked against TPI's live list
2026-12-01. TPI answers a second record for a SanctionNo it already holds with 409, so the list is read first.
"""
import logging

import requests

from portal.integrations import verification

log = logging.getLogger(__name__)

SERVICE = "PLEDGING"
READ_TIMEOUT = 15
POST_TIMEOUT = 20


class TpiPledgingError(Exception):
    """TPI could not be reached, or refused. `status` is the HTTP status (None when it did not answer); `unanswered` means the POST may have
    reached TPI (a timeout), so the record may exist: reading the list again settles it."""

    def __init__(self, message, status=None, unanswered=False):
        super().__init__(message)
        self.status, self.unanswered = status, unanswered


def url():
    try:
        return verification._endpoint(SERVICE)
    except verification.VerificationUnavailable as err:
        raise TpiPledgingError(f"TPI's collateral pledging API is not set up: {err}") from err


def _reason(response):
    try:
        body = response.json()
    except ValueError:
        return ""
    for candidate in (body.get("error"), (body.get("error") or {}).get("message") if isinstance(body.get("error"), dict) else None, body.get("message")):
        if isinstance(candidate, str) and candidate.strip():
            return candidate.strip()
    return ""


def read_list():
    """The records TPI holds, as TPI sends them. TpiPledgingError when it cannot be read: an unreadable list is never taken as an empty one."""
    try:
        response = requests.get(url(), headers={"Accept": "application/json"}, timeout=READ_TIMEOUT)
    except requests.RequestException as err:
        raise TpiPledgingError(f"TPI's pledging list could not be reached ({type(err).__name__}).") from err
    if response.status_code != 200:
        why = _reason(response)
        raise TpiPledgingError(f"TPI refused the pledging list (HTTP {response.status_code}){': ' + why if why else '.'}", response.status_code)
    try:
        body = response.json()
    except ValueError as err:
        raise TpiPledgingError("TPI answered the pledging list in a shape that is not JSON.") from err
    if not isinstance(body, dict) or not isinstance(body.get("records"), list):
        raise TpiPledgingError("TPI answered the pledging list in a shape that is not recognised (no records list).")
    return body


def post(body):
    """Send one application's body. Returns TPI's HTTP status for a 2xx; TpiPledgingError otherwise."""
    target = url()
    try:
        response = requests.post(target, json=body, headers={"Accept": "application/json"}, timeout=POST_TIMEOUT)
    except requests.ConnectionError as err:
        raise TpiPledgingError(f"TPI's pledging API could not be reached ({type(err).__name__}).") from err
    except requests.RequestException as err:  # a timeout after connecting: TPI may have created the record
        raise TpiPledgingError(f"TPI did not answer the pledging request in time ({type(err).__name__}); it may or may not have created the record.",
                               unanswered=True) from err
    if not 200 <= response.status_code < 300:
        why = _reason(response)
        raise TpiPledgingError(f"TPI refused the pledging request (HTTP {response.status_code}){': ' + why if why else '.'}", response.status_code)
    return response.status_code
