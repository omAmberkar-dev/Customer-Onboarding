"""The agreement moments LAS Central reports reach the bell as naive UTC, like every other row, so the screen (UTC in, IST out) shows the real time."""
from datetime import datetime

from portal.services import central_agreements


def test_a_signing_moment_is_read_as_utc_so_the_screen_shows_it_in_ist_once():
    moment = central_agreements.when("2026-11-26T06:04:00.000Z")          # signed at 11:34 IST
    assert central_agreements.local(moment) == datetime(2026, 11, 26, 6, 4)  # naive UTC, not 11:34 (which the screen would show as 17:04)


def test_an_offset_time_is_converted_to_utc():
    moment = central_agreements.when("2026-11-26T11:34:00+05:30")
    assert central_agreements.local(moment) == datetime(2026, 11, 26, 6, 4)
    assert central_agreements.local(None) is None
