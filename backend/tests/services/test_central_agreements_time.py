"""Central's timestamps reach the frontend as naive UTC (utils/serverTime.js reads zoneless times as UTC, shows IST)."""
from portal.services import central_agreements


def test_an_aware_central_time_becomes_naive_utc():
    moment = central_agreements.when("2026-11-18T12:17:10Z")
    assert central_agreements.local(moment).isoformat() == "2026-11-18T12:17:10"


def test_an_offset_time_is_converted_not_just_stripped():
    moment = central_agreements.when("2026-11-18T17:47:10+05:30")
    assert central_agreements.local(moment).isoformat() == "2026-11-18T12:17:10"


def test_no_time_stays_none():
    assert central_agreements.local(None) is None
