"""Encode and decode Tuya DP 231 5-byte schedule records for PetLibro Lite feeders."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, time, timedelta

DAYS_LSB_TO_MSB: tuple[str, ...] = ("sun", "sat", "fri", "thu", "wed", "tue", "mon")
DAYS_BY_WEEKDAY: tuple[str, ...] = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
DAY_BITS: dict[str, int] = {d: 1 << i for i, d in enumerate(DAYS_LSB_TO_MSB)}
ALL_DAYS_MASK = 0x7F
MAX_SCHEDULE_SLOTS = 20


@dataclass
class ScheduleSlot:
    hour: int
    minute: int
    portions: int
    enabled: bool
    days: list[str] = field(default_factory=list)

    @classmethod
    def every_day(
        cls,
        hour: int,
        minute: int,
        portions: int,
        enabled: bool = True,
    ) -> "ScheduleSlot":
        return cls(
            hour=hour,
            minute=minute,
            portions=portions,
            enabled=enabled,
            days=list(DAYS_BY_WEEKDAY),
        )

    @property
    def day_mask(self) -> int:
        mask = 0
        for d in self.days:
            bit = DAY_BITS.get(d.lower())
            if bit is not None:
                mask |= bit
        return mask

    @property
    def time_str(self) -> str:
        return f"{self.hour:02d}:{self.minute:02d}"

    def to_bytes(self) -> bytes:
        if not 0 <= self.hour < 24:
            raise ValueError(f"hour out of range: {self.hour}")
        if not 0 <= self.minute < 60:
            raise ValueError(f"minute out of range: {self.minute}")
        if not 1 <= self.portions <= 50:
            raise ValueError(f"portions out of range: {self.portions}")
        mask = self.day_mask
        if mask == 0:
            raise ValueError("at least one day must be set")
        return bytes([mask, self.hour, self.minute, self.portions, 1 if self.enabled else 0])


def decode(hex_str: str | None) -> list[ScheduleSlot]:
    """Decode DP 231 hex string into a list of `ScheduleSlot` records."""
    if not hex_str:
        return []
    try:
        raw = bytes.fromhex(hex_str)
    except ValueError:
        return []

    order = {d: idx for idx, d in enumerate(DAYS_BY_WEEKDAY)}
    slots: list[ScheduleSlot] = []
    for i in range(0, len(raw), 5):
        chunk = raw[i : i + 5]
        if len(chunk) < 5:
            break
        mask, hour, minute, portions, enabled = chunk
        days = [d for d, bit in DAY_BITS.items() if mask & bit]
        days.sort(key=lambda d: order.get(d, 99))
        slots.append(
            ScheduleSlot(
                hour=hour,
                minute=minute,
                portions=portions,
                enabled=bool(enabled),
                days=days,
            )
        )
    return slots


def encode(slots: list[ScheduleSlot]) -> str:
    """Encode a list of `ScheduleSlot` records into a hex string for DP 231."""
    if len(slots) > MAX_SCHEDULE_SLOTS:
        raise ValueError(f"Cannot exceed {MAX_SCHEDULE_SLOTS} schedule slots on device")
    return b"".join(s.to_bytes() for s in slots).hex()


def compute_next_feed(
    slots: list[ScheduleSlot],
    now: datetime,
) -> tuple[datetime, ScheduleSlot, int] | None:
    """Find the earliest upcoming enabled feed slot within the next 7 days."""
    if now.tzinfo is None:
        raise ValueError("compute_next_feed requires timezone-aware `now`")

    enabled = [(i, s) for i, s in enumerate(slots) if s.enabled and s.days]
    if not enabled:
        return None

    for offset in range(8):
        candidate_date = (now + timedelta(days=offset)).date()
        weekday_name = DAYS_BY_WEEKDAY[candidate_date.weekday()]
        day_best: tuple[datetime, ScheduleSlot, int] | None = None
        for idx, slot in enabled:
            if weekday_name not in slot.days:
                continue
            when = datetime.combine(
                candidate_date,
                time(slot.hour, slot.minute),
                tzinfo=now.tzinfo,
            )
            if when <= now:
                continue
            if day_best is None or when < day_best[0]:
                day_best = (when, slot, idx)
        if day_best is not None:
            return day_best
    return None
