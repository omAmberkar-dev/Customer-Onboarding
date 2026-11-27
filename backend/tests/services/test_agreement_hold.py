"""The agreement hold (agreement_hold.py), its enforcement on the vendor's write routes and the renewal request."""
import json
from datetime import date

import pytest

from portal.integrations import sap_client
from portal.services import agreement_hold, central_agreements

TODAY = date(2026, 10, 20)


def row(start, end):
    return {"start_iso": start, "end_iso": end}


def hold(status="active", rows=(), release=None, enabled=True, today=TODAY):
    return agreement_hold.evaluate(status, list(rows), release, today, enabled)


# --- the rule ---------------------------------------------------------------------------------------------

def test_no_agreement_never_on_hold():
    assert hold(rows=[])["on_hold"] is False


def test_in_force_not_on_hold():
    assert hold(rows=[row("2026-01-01", "2027-01-01")])["on_hold"] is False


def test_expired_on_hold():
    state = hold(rows=[row("2025-01-01", "2026-10-19")])
    assert state["on_hold"] is True and state["reason"] == "expired" and state["expired_on"] == "2026-10-19" and state["next_start"] is None


def test_last_and_first_day_are_inclusive():
    assert hold(rows=[row("2025-01-01", "2026-10-20")])["on_hold"] is False
    assert hold(rows=[row("2026-10-20", "2027-10-20")])["on_hold"] is False
    assert hold(rows=[row("2026-10-21", "2027-10-20")])["on_hold"] is True


def test_between_agreements():
    state = hold(rows=[row("2027-01-01", "2028-01-01"), row("2025-01-01", "2026-09-30")])
    assert state["on_hold"] is True and state["reason"] == "between_agreements"
    assert state["next_start"] == "2027-01-01" and state["expired_on"] == "2028-01-01"


def test_a_scheduled_renewal_does_not_matter_while_one_is_in_force():
    assert hold(rows=[row("2027-01-01", "2028-01-01"), row("2026-01-01", "2026-12-31")])["on_hold"] is False


@pytest.mark.parametrize("status", ["Pending", "01", "agreement_sent", "agreement_signed", "returned"])
def test_only_active_vendors_can_be_on_hold(status):
    assert hold(status=status, rows=[row("2025-01-01", "2026-01-01")])["on_hold"] is False


def test_status_is_case_insensitive():
    assert hold(status="Active", rows=[row("2025-01-01", "2026-01-01")])["on_hold"] is True


def test_setting_off_never_holds(monkeypatch):
    assert hold(rows=[row("2025-01-01", "2026-01-01")], enabled=False)["on_hold"] is False
    monkeypatch.setenv("AGREEMENT_EXPIRY_HOLD", "false")
    assert agreement_hold.enabled() is False
    monkeypatch.setenv("AGREEMENT_EXPIRY_HOLD", "true")
    assert agreement_hold.enabled() is True


def test_release_lifts_the_hold_until_its_date():
    expired = [row("2025-01-01", "2026-01-01")]
    active = {"event_type": "hold_released", "detail": {"until": "2026-10-20", "reason": "renewal in progress"}}
    state = hold(rows=expired, release=active)
    assert state["on_hold"] is False and state["released_until"] == "2026-10-20" and state["reason"] == "expired"
    gone = {"event_type": "hold_released", "detail": json.dumps({"until": "2026-10-19"})}
    assert hold(rows=expired, release=gone)["on_hold"] is True
    ended = {"event_type": "hold_release_ended", "detail": {"until": "2027-01-01"}}
    assert hold(rows=expired, release=ended)["on_hold"] is True


def test_expiry_of_the_agreement_in_force():
    assert agreement_hold.expiry_of([row("2026-01-01", "2026-11-15")], TODAY) == {"end_date": "2026-11-15", "days_left": 26, "expiring": True}
    far = agreement_hold.expiry_of([row("2026-01-01", "2027-10-20")], TODAY)
    assert far["days_left"] == 365 and far["expiring"] is False
    assert agreement_hold.expiry_of([row("2026-01-01", "2026-12-19")], TODAY)["expiring"] is True  # exactly 60 days
    assert agreement_hold.expiry_of([row("2025-01-01", "2026-01-01")], TODAY) is None
    assert agreement_hold.expiry_of([], TODAY) is None


# --- from SAP (the agreements of central_agreements.py, mocked) ---------------------------------------------------------

def signed_item(agreement_id, version, start, end):
    return {"agreement_id": agreement_id, "reference": f"SAN/{agreement_id}", "version": version, "status": "signed",
            "effective_date": start, "end_date": end, "signed": {"signed_at": f"{start}T05:00:00"}}


def listing_of(items, release=None):
    return lambda vendor_id, fresh=False: {"items": items, "hold_released_until": release}


def test_state_for_reads_the_signed_dates_from_sap(monkeypatch):
    monkeypatch.setattr(central_agreements, "listing", listing_of([signed_item("A-1", 1, "2025-01-01", "2026-09-30")]))
    state, expiry = agreement_hold.state_for(7, "active", today=TODAY)
    assert state["on_hold"] is True and state["expired_on"] == "2026-09-30" and expiry is None


def test_a_release_in_sap_lifts_the_hold_until_its_date(monkeypatch):
    monkeypatch.setattr(central_agreements, "listing", listing_of([signed_item("A-1", 1, "2025-01-01", "2026-09-30")], release="2026-11-01"))
    state, _ = agreement_hold.state_for(7, "active", today=TODAY)
    assert state["on_hold"] is False and state["released_until"] == "2026-11-01"


def test_an_unsigned_newer_version_does_not_end_the_signed_one(monkeypatch):
    items = [{"agreement_id": "A-2", "version": 2, "status": "sent", "effective_date": "2026-10-01", "end_date": "2028-09-30", "signed": None},
             signed_item("A-1", 1, "2026-01-01", "2027-09-30")]
    monkeypatch.setattr(central_agreements, "listing", listing_of(items))
    state, expiry = agreement_hold.state_for(7, "active", today=TODAY)
    assert state["on_hold"] is False and expiry["end_date"] == "2027-09-30"


def test_sap_down_never_holds(monkeypatch):
    def down(vendor_id, fresh=False):
        raise sap_client.SapError("SAP_UNAVAILABLE", "down", 503)

    monkeypatch.setattr(central_agreements, "listing", down)
    state, expiry = agreement_hold.state_for(7, "active", today=TODAY)
    assert state["on_hold"] is False and expiry is None
