"""One session at a time, first come first served (core/auth.py): the lock row is SAP's cache table; here it is a dict standing in for it."""
import time

import pytest

from portal.core import auth

DESKTOP = {"kind": "Desktop", "os": "Windows", "browser": "Chrome"}
PHONE = {"kind": "Mobile", "os": "Android", "browser": "Chrome"}


@pytest.fixture
def store(monkeypatch):
    rows = {}
    monkeypatch.setattr(auth.sap_core, "cache_get", lambda key: rows.get(key))
    monkeypatch.setattr(auth.sap_core, "cache_put", lambda key, scope, payload, ttl: rows.__setitem__(key, payload))
    monkeypatch.setattr(auth.sap_core, "cache_drop", lambda key: rows.pop(key, None))
    return rows


def test_the_first_sign_in_holds_the_account_and_the_second_is_refused_with_the_holders_device(store):
    sid, held = auth.acquire_session("CR1", device=DESKTOP)
    assert sid and held is None
    second, lock = auth.acquire_session("CR1", device=PHONE)
    assert second is None and lock["sid"] == sid and lock["device"] == DESKTOP


def test_the_same_session_signs_back_in_and_keeps_the_original_device_and_time(store):
    sid, _ = auth.acquire_session("CR1", device=DESKTOP)
    first_at = store["SESSLOCK:CR1"]["at"]
    again, held = auth.acquire_session("CR1", sid=sid, device=PHONE)
    assert again == sid and held is None
    assert store["SESSLOCK:CR1"]["device"] == DESKTOP and store["SESSLOCK:CR1"]["at"] == first_at


def test_signing_out_frees_the_account_only_for_the_session_that_holds_it(store):
    sid, _ = auth.acquire_session("CR1", device=DESKTOP)
    auth.release_session("CR1", "someone-else")
    assert "SESSLOCK:CR1" in store
    auth.release_session("CR1", sid)
    assert auth.acquire_session("CR1", device=PHONE)[1] is None


def test_a_verified_takeover_frees_the_account_for_the_new_device(store):
    old, _ = auth.acquire_session("CR1", device=DESKTOP)
    auth.release_session("CR1")
    new, held = auth.acquire_session("CR1", device=PHONE)
    assert held is None and new != old
    assert auth._session_holder({"vid": "CR1", "sid": old}) is not None
    assert auth._session_holder({"vid": "CR1", "sid": new}) is None


def test_a_lapsed_lock_lets_the_old_session_resume_or_another_device_in(store, monkeypatch):
    monkeypatch.setattr(auth, "describe_device", lambda ua=None: DESKTOP)
    old, _ = auth.acquire_session("CR1", device=DESKTOP)
    store.clear()  # the idle timeout expired the row
    assert auth._session_holder({"vid": "CR1", "sid": old}) is None  # nobody took it: the old session resumes
    store.clear()
    assert auth.acquire_session("CR1", device=PHONE)[1] is None  # or another device signs in


def test_a_request_pushes_the_idle_clock_out_only_when_it_is_due(store):
    sid, _ = auth.acquire_session("CR1", device=DESKTOP)
    store["SESSLOCK:CR1"]["seen"] = int(time.time())
    before = dict(store["SESSLOCK:CR1"])
    auth._session_holder({"vid": "CR1", "sid": sid})
    assert store["SESSLOCK:CR1"] == before
    store["SESSLOCK:CR1"]["seen"] = int(time.time()) - 120
    auth._session_holder({"vid": "CR1", "sid": sid})
    assert store["SESSLOCK:CR1"]["seen"] >= int(time.time()) - 2


def test_a_lock_that_cannot_be_kept_refuses_the_sign_in(monkeypatch):
    monkeypatch.setattr(auth.sap_core, "cache_get", lambda key: None)
    monkeypatch.setattr(auth.sap_core, "cache_put", lambda *a: None)
    with pytest.raises(auth.SessionLockUnavailable):
        auth.acquire_session("CR1", device=DESKTOP)


def test_the_device_is_read_from_the_user_agent():
    assert auth.describe_device("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/120 Safari/537.36 Edg/120") == \
        {"kind": "Desktop", "os": "Windows", "browser": "Edge"}
    assert auth.describe_device("Mozilla/5.0 (Linux; Android 14; Pixel 8) AppleWebKit/537.36 Chrome/120 Mobile Safari/537.36") == \
        {"kind": "Mobile", "os": "Android", "browser": "Chrome"}
