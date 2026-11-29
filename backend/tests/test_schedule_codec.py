"""Unit tests for Tuya DP 231 5-byte schedule hex encoder/decoder and next-feed calculator."""

from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from app.providers.petlibro_lite.schedule_codec import (
    DAYS_BY_WEEKDAY,
    ScheduleSlot,
    compute_next_feed,
    decode,
    encode,
    encode_base64,
)


def test_decode_captured_wire_vectors() -> None:
    # 7f 08 00 02 00 -> every day, 08:00, 2 portions, disabled
    # 70 01 00 01 01 -> Mon/Tue/Wed, 01:00, 1 portion, enabled
    slots = decode("7f080002007001000101")
    assert len(slots) == 2

    assert slots[0].hour == 8
    assert slots[0].minute == 0
    assert slots[0].portions == 2
    assert slots[0].enabled is False
    assert slots[0].days == list(DAYS_BY_WEEKDAY)

    assert slots[1].hour == 1
    assert slots[1].minute == 0
    assert slots[1].portions == 1
    assert slots[1].enabled is True
    assert slots[1].days == ["mon", "tue", "wed"]

    assert encode(slots) == "7f080002007001000101"


def test_schedule_slot_validation() -> None:
    with pytest.raises(ValueError, match="portions"):
        ScheduleSlot.every_day(8, 0, 0, True).to_bytes()

    with pytest.raises(ValueError, match="at least one day"):
        ScheduleSlot(hour=8, minute=0, portions=1, enabled=True, days=[]).to_bytes()


def test_compute_next_feed_respects_enabled_and_day_rollover() -> None:
    tz = ZoneInfo("America/Los_Angeles")
    # Sunday 2026-11-29 10:00 PST
    now = datetime(2026, 11, 29, 10, 0, tzinfo=tz)

    slots = [
        ScheduleSlot.every_day(8, 0, 2, enabled=True),  # Already passed today (Sun 08:00)
        ScheduleSlot.every_day(18, 30, 3, enabled=False),  # Disabled
        ScheduleSlot(hour=7, minute=15, portions=1, enabled=True, days=["mon"]),  # Tomorrow 07:15
    ]

    res = compute_next_feed(slots, now)
    assert res is not None
    when, chosen, idx = res
    assert idx == 2
    assert chosen.portions == 1
    assert when == datetime(2026, 11, 30, 7, 15, tzinfo=tz)


def test_plaf103_base64_dp1_decode_and_encode() -> None:
    # Live PLAF103 DP 1 vector: Sat/Sun 07:00 1p enabled + Mon-Fri 12:00 1p enabled
    slots = decode("AwcAAQF8DAABAQ==")
    assert len(slots) == 2
    assert slots[0].time_str == "07:00"
    assert slots[0].days == ["sat", "sun"]
    assert slots[0].portions == 1
    assert slots[0].enabled is True

    assert slots[1].time_str == "12:00"
    assert slots[1].days == ["mon", "tue", "wed", "thu", "fri"]
    assert slots[1].portions == 1
    assert slots[1].enabled is True

    assert encode_base64(slots) == "AwcAAQF8DAABAQ=="
    assert decode("AA==") == []
    assert encode_base64([]) == "AA=="

