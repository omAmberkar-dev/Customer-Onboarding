"""The agreement hold (agreement_hold.py), its enforcement on the vendor's write routes and the renewal request."""
import json
from datetime import date

import pytest
from flask import g

from portal.services import agreement_hold, central_agreements
import app as portal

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


# --- from LAS Central ---------------------------------------------------------------------------------------

def signed(env, agreement_id, version, start, end, vendor_id=7):
    """An agreement LAS Central reports as signed for this customer."""
    items = env.central.setdefault(vendor_id, {"items": []})["items"]
    items.insert(0, {"agreement_id": agreement_id, "reference": f"LAS/AGR/{agreement_id}", "version": version, "status": "signed",
                     "effective_date": start, "end_date": end, "issued_sha256": "a" * 64,
                     "signed": {"signed_at": f"{start}T05:00:00Z", "signed_sha256": "b" * 64}})


def activate(env):
    env.state.vendors[7]["status"] = "active"
    env.db.commit_now()


def test_state_for_reads_centrals_dates_and_release(env):
    activate(env)
    signed(env, "A-1", 1, "2025-01-01", "2026-09-30")
    state, expiry = agreement_hold.state_for(7, "active", today=TODAY)
    assert state["on_hold"] is True and state["expired_on"] == "2026-09-30" and expiry is None
    env.central[7]["hold_released_until"] = "2026-11-01"
    central_agreements._cache.clear()
    state, _ = agreement_hold.state_for(7, "active", today=TODAY)
    assert state["on_hold"] is False and state["released_until"] == "2026-11-01"


def test_an_unsigned_newer_version_does_not_end_the_signed_one(env):
    activate(env)
    signed(env, "A-1", 1, "2026-01-01", "2027-09-30")
    env.central[7]["items"].insert(0, {"agreement_id": "A-2", "version": 2, "status": "sent", "effective_date": "2026-10-01",
                                       "end_date": "2028-09-30", "signed": None})
    state, expiry = agreement_hold.state_for(7, "active", today=TODAY)
    assert state["on_hold"] is False and expiry["end_date"] == "2027-09-30"


def test_central_down_never_holds(env):
    activate(env)
    signed(env, "A-1", 1, "2025-01-01", "2026-09-30")
    env.central_down = True
    state, expiry = agreement_hold.state_for(7, "active", today=TODAY)
    assert state["on_hold"] is False and expiry is None


# --- enforcement ------------------------------------------------------------------------------------------

WRITES = [
    ("post", "/invoices/ocr"),
    ("post", "/invoices/5/replace"),
    ("post", "/invoices/5/replace-preview"),
    ("post", "/vendors/update-requests"),
]


@pytest.mark.parametrize("method,path", WRITES)
def test_writes_are_refused_with_423_while_on_hold(env, method, path):
    activate(env)
    signed(env, "A-1", 1, "2025-01-01", "2026-09-30")
    r = getattr(env.client, method)(path, headers=env.headers, json={})
    body = r.get_json()
    assert r.status_code == 423 and body["code"] == "agreement_expired" and body["reason"] == "expired" and body["expired_on"] == "2026-09-30"


def test_reads_and_agreement_routes_stay_open_while_on_hold(env):
    activate(env)
    signed(env, "A-1", 1, "2025-01-01", "2026-09-30")
    assert env.client.get("/vendors/me/agreements", headers=env.headers).status_code == 200
    assert env.client.get("/vendors/me/renewal", headers=env.headers).status_code == 200


def test_guard_decision(env):
    @agreement_hold.write_guard
    def view():
        return "ok"

    activate(env)
    signed(env, "A-1", 1, "2025-01-01", "2026-09-30")
    with portal.app.test_request_context():
        g.vendor = {"vendor_id": 7, "status": "active"}
        _, status = view()
        assert status == 423
    with portal.app.test_request_context():
        g.vendor = {"vendor_id": 7, "status": "01"}
        assert view() == "ok"


# --- renewal request (forwarded to LAS Central) -----------------------------------------------------------

def test_renewal_state_and_request_and_withdraw(env):
    activate(env)
    signed(env, "A-1", 1, "2026-01-01", "2026-12-31")
    body = env.client.get("/vendors/me/renewal", headers=env.headers).get_json()
    assert body["agreement_id"] == "A-1" and body["can_request"] is True and body["renewal"] == {"state": "none"}

    r = env.client.post("/vendors/me/renewal-request", headers=env.headers, json={"note": " Please renew for 2 years "})
    assert r.status_code == 200 and r.get_json()["accepted"] is True
    event = env.central_events[-1]
    assert event["event_type"] == "portal.agreement.renewal_requested.v1" and event["agreement_id"] == "A-1"
    assert event["customer_id"] == 7 and event["note"] == "Please renew for 2 years" and event["source_system"] == "LAS-Customer-Portal"

    env.central[7]["items"][0]["renewal"] = {"state": "requested", "requested_at": event["requested_at"]}
    central_agreements._cache.clear()
    assert env.client.get("/vendors/me/renewal", headers=env.headers).get_json()["can_request"] is False

    assert env.client.delete("/vendors/me/renewal-request", headers=env.headers).status_code == 200
    assert env.central_events[-1]["event_type"] == "portal.agreement.renewal_withdrawn.v1"


def test_renewal_needs_a_signed_agreement_and_central(env):
    activate(env)
    assert env.client.post("/vendors/me/renewal-request", headers=env.headers, json={}).status_code == 404
    env.central_down = True
    assert env.client.post("/vendors/me/renewal-request", headers=env.headers, json={}).status_code == 503


def test_renewal_routes_are_for_active_vendors(env):
    # The portal opens at onboarding approval, so an approved / agreement_sent vendor is already active; a vendor still in review is not.
    env.state.vendors[7]["status"] = "pending"
    env.db.commit_now()
    assert env.client.get("/vendors/me/renewal", headers=env.headers).status_code == 403
