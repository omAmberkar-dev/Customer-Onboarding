"""One notice per agreement in the Notification Center: signed once, and no 'issued' beside it once it is signed."""
from datetime import datetime

from portal.api.customer import notification_center as nc


def row(event_id, kind, at, no="AGR-1", version=1):
    return {"event_id": event_id, "event_type": kind, "created_at": datetime(2026, 11, 26, *at), "agreement_no": no, "version": version}


def test_a_signed_agreement_shows_once_and_its_issued_notice_is_dropped():
    rows = [row("a-issued", "issued", (11, 0)), row("a-signed", "signed", (11, 30)), row("a-signed-again", "signed", (11, 31))]
    kept = nc._one_notice_per_agreement(rows)
    assert [r["event_type"] for r in kept] == ["signed"]


def test_an_unsigned_agreement_keeps_its_issued_notice_and_another_version_is_separate():
    rows = [row("i1", "issued", (9, 0)), row("i2", "issued", (10, 0), version=2), row("s1", "signed", (10, 30), version=2)]
    kept = nc._one_notice_per_agreement(rows)
    assert sorted((r["version"], r["event_type"]) for r in kept) == [(1, "issued"), (2, "signed")]
