"""Withdrawing a change request puts the application back in the queue it came from.

(The old "Something is wrong" decline at the agreement's details review, which restored that agreement, is gone: agreements
are issued and corrected by LAS Central now, see docs/LAS-AGREEMENT-INTEGRATION.md.)"""
import pytest

from conftest import APP_MODULES, patch_app  # noqa: E402,F401


@pytest.fixture
def cr(env, monkeypatch):
    patch_app(monkeypatch, "get_connection", env.db.connect)
    patch_app(monkeypatch, "_vendor_with_progress", lambda vendor_id: {"vendor_id": vendor_id})
    env.state.vendors[7].update(status="change_req_checker", correction_fields="pan,gstin")
    env.db.commit_now()
    return env


def cancel(env):
    return env.client.post("/vendors/me/change-request/cancel", headers=env.headers)


def test_a_withdrawn_request_goes_back_to_its_queue(cr):
    assert cancel(cr).status_code == 200
    assert cr.state.vendors[7]["status"] == "01"
    cr.state.vendors[7]["status"] = "change_req_maker"
    cr.db.commit_now()
    assert cancel(cr).status_code == 200
    assert cr.state.vendors[7]["status"] == "Pending"


def test_only_vendors_with_a_change_request_can_cancel(cr):
    cr.state.vendors[7]["status"] = "agreement_sent"
    cr.db.commit_now()
    assert cancel(cr).status_code == 403
