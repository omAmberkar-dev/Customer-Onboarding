"""A PAN already held by an existing customer in SAP stops the onboarding (pan_registry, asked through LAS's
GET /api/customer-portal/pan-check). SAP not answering stops it too: an unchecked PAN never passes as free."""
import pytest

import app as portal
from conftest import patch_app  # noqa: F401
from portal.api.onboarding import onboarding
from portal.core import auth
from portal.integrations import las_client, verification
from portal.services import pan_registry

PAN = "ABCDE1234F"


class Answer:
    def __init__(self, status, body):
        self.status_code, self._body = status, body

    def json(self):
        return self._body


@pytest.fixture
def las(monkeypatch):
    """Switches the SAP check on and fakes LAS: `taken` holds the PANs another customer has in SAP; `down` makes LAS
    unreachable. Records every call."""
    monkeypatch.setenv("VENDOR_PAN_SAP_CHECK", "on")
    pan_registry.clear_cache()
    state = {"taken": set(), "down": False, "status": 200, "calls": []}

    def get(path, **kwargs):
        state["calls"].append((path, kwargs.get("params")))
        if state["down"]:
            raise las_client.LasUnavailable("LAS unreachable (test)")
        params = kwargs.get("params") or {}
        return Answer(state["status"], {"exists": params.get("pan") in state["taken"]})
    monkeypatch.setattr(las_client, "get", get)
    yield state
    pan_registry.clear_cache()


def headers(vendor_id=7):
    return {"Authorization": "Bearer " + auth.issue_token(vendor_id, "v@vendor.test")}


# --- pan_registry ------------------------------------------------------------------------------------------------

def test_asks_las_with_the_pan_and_this_customer(las):
    las["taken"].add(PAN)
    assert pan_registry.taken_in_sap(" abcde1234f ", 7) is True
    assert las["calls"] == [("/pan-check", {"pan": PAN, "portalId": 7})]
    assert pan_registry.taken_in_sap("ZZZZZ9999Z", 7) is False


def test_answers_are_cached_so_the_form_and_submit_ask_sap_once(las):
    for _ in range(3):
        assert pan_registry.taken_in_sap(PAN, 7) is False
    assert len(las["calls"]) == 1


@pytest.mark.parametrize("down,status", [(True, 200), (False, 404), (False, 503), (False, 500)])
def test_sap_not_answering_is_unavailable_never_free(las, down, status):
    las["down"], las["status"] = down, status
    with pytest.raises(pan_registry.PanCheckUnavailable):
        pan_registry.taken_in_sap(PAN, 7)
    # nothing is cached from a failure
    las["down"], las["status"] = False, 200
    assert pan_registry.taken_in_sap(PAN, 7) is False


@pytest.mark.parametrize("value,expected", [(None, True), ("", True), ("on", True), ("true", True), ("off", False), ("0", False), ("No", False)])
def test_the_switch_is_on_unless_turned_off(monkeypatch, value, expected):
    if value is None:
        monkeypatch.delenv("VENDOR_PAN_SAP_CHECK", raising=False)
    else:
        monkeypatch.setenv("VENDOR_PAN_SAP_CHECK", value)
    assert pan_registry.sap_check_enabled() is expected


# --- the form's check (POST /vendors/check-pan) -------------------------------------------------------------------

def test_check_pan_says_taken_when_sap_has_the_pan(las, env):
    las["taken"].add(PAN)
    r = env.client.post("/vendors/check-pan", json={"pan": PAN.lower()}, headers=headers())
    assert r.status_code == 200 and r.get_json()["exists"] is True


def test_check_pan_says_free_when_sap_has_none(las, env):
    r = env.client.post("/vendors/check-pan", json={"pan": PAN}, headers=headers())
    assert r.status_code == 200 and r.get_json()["exists"] is False


def test_check_pan_is_a_503_when_sap_cannot_be_asked(las, env):
    las["down"] = True
    r = env.client.post("/vendors/check-pan", json={"pan": PAN}, headers=headers())
    assert r.status_code == 503 and r.get_json()["code"] == "PAN_CHECK_UNAVAILABLE"


def test_check_pan_never_asks_sap_for_an_anonymous_caller(las, env):
    las["taken"].add(PAN)
    r = portal.app.test_client().post("/vendors/check-pan", json={"pan": PAN})
    assert r.get_json()["exists"] is False and las["calls"] == []


def test_check_pan_with_the_switch_off_asks_nothing(las, env, monkeypatch):
    monkeypatch.setenv("VENDOR_PAN_SAP_CHECK", "off")
    las["taken"].add(PAN)
    assert env.client.post("/vendors/check-pan", json={"pan": PAN}, headers=headers()).get_json()["exists"] is False
    assert las["calls"] == []


# --- the submit (the real guarantee) ---------------------------------------------------------------------------------

@pytest.fixture
def submit(env, monkeypatch):
    env.state.vendors[7]["status"] = "registered"
    env.db.commit_now()
    full = {field: "x" for field in onboarding.ONBOARDING_FIELDS}
    full.update(pan=PAN, email="v@vendor.test")
    patch_app(monkeypatch, "_load_vendor_row", lambda vendor_id: dict(full))
    patch_app(monkeypatch, "_validate_vendor_values", lambda values, **kwargs: None)
    patch_app(monkeypatch, "_demat_columns", ())
    patch_app(monkeypatch, "demat_fallback", lambda vendor_id: {})
    patch_app(monkeypatch, "_find_duplicate_identity", lambda values, **kwargs: None)
    monkeypatch.setattr(verification, "enforce_on_submit", lambda values: ("stopped here", 418))
    return lambda: env.client.post("/vendors/me/submit", headers=env.headers, json={"details": {}})


def test_submit_is_refused_when_sap_has_the_pan(las, submit):
    las["taken"].add(PAN)
    r = submit()
    assert r.status_code == 409 and r.get_json()["code"] == "PAN_TAKEN"


def test_submit_is_refused_when_sap_cannot_be_asked(las, submit):
    las["down"] = True
    r = submit()
    assert r.status_code == 503 and r.get_json()["code"] == "PAN_CHECK_UNAVAILABLE"


def test_submit_goes_on_when_sap_has_no_such_pan(las, submit):
    assert submit().status_code == 418  # past the SAP check, stopped at the next step
