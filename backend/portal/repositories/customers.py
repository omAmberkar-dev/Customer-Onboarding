"""Customer store, step 1 of docs/no-db/PORTAL-CHANGES.md: one interface and one in-memory implementation.

`MemoryCustomerRepository` keeps rows in a dict (tests and local work only). The SAP-backed implementation is not written here:
sap_customers.py already reads and writes LasWebTP, and it will be wrapped once the status mapping is confirmed
(docs/no-db/REVISION-1.md §5).
"""
import itertools
import threading
from datetime import datetime, timezone


class StaleVersion(Exception):
    """The record changed since the caller read it. SAP answers 412; the portal turns it into 409 STALE_VERSION."""


class EmailTaken(Exception):
    """Another customer already signed up with this e-mail (409 EMAIL_TAKEN)."""


class CustomerRepository:
    """What the portal needs from a customer store. Every write takes the etag the caller last read (If-Match)."""

    def get(self, request_id):
        raise NotImplementedError

    def find_by_email(self, email):
        raise NotImplementedError

    def create(self, values):
        raise NotImplementedError

    def patch(self, request_id, values, etag):
        raise NotImplementedError


class MemoryCustomerRepository(CustomerRepository):
    def __init__(self):
        self._rows = {}
        self._request_ids = itertools.count(1)
        self._versions = itertools.count(1)
        self._lock = threading.Lock()

    def _new_etag(self):
        return f'W/"{next(self._versions)}"'

    def get(self, request_id):
        with self._lock:
            row = self._rows.get(str(request_id))
            return dict(row) if row else None

    def find_by_email(self, email):
        wanted = str(email or "").strip().lower()
        with self._lock:
            for row in self._rows.values():
                if row["email"] == wanted:
                    return dict(row)
        return None

    def create(self, values):
        email = str(values.get("email") or "").strip().lower()
        with self._lock:
            if any(row["email"] == email for row in self._rows.values()):
                raise EmailTaken(email)
            request_id = f"{next(self._request_ids):010d}"  # SAP RequestID is 10 digits (PORTAL-CHANGES §1.5)
            row = {
                **values,
                "email": email,
                "vendor_id": request_id,
                "status": "00",  # Draft, the status every new customer starts in (SAP-CHANGES §1)
                "registered_at": datetime.now(timezone.utc).isoformat(),
                "etag": self._new_etag(),
            }
            self._rows[request_id] = row
            return dict(row)

    def patch(self, request_id, values, etag):
        # TODO(human): write the If-Match update for this store. Decide: what to do when `etag` is not the row's current etag
        # (raise StaleVersion), which keys in `values` may change (vendor_id, email and status should not, and the e-mail must stay
        # unique), and how the new etag is made. Take the lock, merge into a copy of the row, store it, and return a copy.
        raise NotImplementedError
