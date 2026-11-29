"""SQLAlchemy 2.0 ORM models for profiles, linked accounts, feeders, and schedules."""

from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .database import Base


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _new_id() -> str:
    return str(uuid.uuid4())


class ParentProfile(Base):
    """Unified household profile owning linked PetLibro accounts and schedules."""

    __tablename__ = "parent_profiles"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_new_id)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    timezone: Mapped[str] = mapped_column(String(64), nullable=False, default="America/Los_Angeles")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)

    accounts: Mapped[list["LinkedAccount"]] = relationship(
        "LinkedAccount",
        back_populates="profile",
        cascade="all, delete-orphan",
    )
    devices: Mapped[list["FeederDevice"]] = relationship(
        "FeederDevice",
        back_populates="profile",
        cascade="all, delete-orphan",
    )
    schedules: Mapped[list["ScheduleEntry"]] = relationship(
        "ScheduleEntry",
        back_populates="profile",
        cascade="all, delete-orphan",
    )


class LinkedAccount(Base):
    """Linked cloud account for either `petlibro_lite` (Tuya) or `petlibro_new` (REST)."""

    __tablename__ = "linked_accounts"
    __table_args__ = (
        UniqueConstraint("profile_id", "provider", "email", name="uq_profile_provider_email"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_new_id)
    profile_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("parent_profiles.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    provider: Mapped[str] = mapped_column(String(32), nullable=False)  # petlibro_lite | petlibro_new
    email: Mapped[str] = mapped_column(String(255), nullable=False)
    encrypted_password: Mapped[str] = mapped_column(Text, nullable=False)
    region_or_country: Mapped[str] = mapped_column(String(16), nullable=False, default="US")
    encrypted_session_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="unverified")
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    last_synced_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)

    profile: Mapped["ParentProfile"] = relationship("ParentProfile", back_populates="accounts")
    devices: Mapped[list["FeederDevice"]] = relationship(
        "FeederDevice",
        back_populates="linked_account",
        cascade="all, delete-orphan",
    )


class FeederDevice(Base):
    """Discovered cat feeder device (e.g., PLAF103 dry or PLAF109 wet)."""

    __tablename__ = "feeder_devices"
    __table_args__ = (
        UniqueConstraint("profile_id", "provider", "external_id", name="uq_profile_provider_extid"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_new_id)
    profile_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("parent_profiles.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    linked_account_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("linked_accounts.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    provider: Mapped[str] = mapped_column(String(32), nullable=False)
    external_id: Mapped[str] = mapped_column(String(128), nullable=False)
    model: Mapped[str] = mapped_column(String(64), nullable=False, default="PLAF103")
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    feeder_type: Mapped[str] = mapped_column(String(16), nullable=False)  # dry | wet
    connection_meta_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    last_state_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    online: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    last_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)

    profile: Mapped["ParentProfile"] = relationship("ParentProfile", back_populates="devices")
    linked_account: Mapped["LinkedAccount"] = relationship("LinkedAccount", back_populates="devices")
    schedules: Mapped[list["ScheduleEntry"]] = relationship(
        "ScheduleEntry",
        back_populates="device",
        cascade="all, delete-orphan",
    )

    def get_connection_meta(self) -> dict[str, Any]:
        try:
            data = json.loads(self.connection_meta_json or "{}")
            return data if isinstance(data, dict) else {}
        except ValueError:
            return {}

    def set_connection_meta(self, meta: dict[str, Any]) -> None:
        self.connection_meta_json = json.dumps(meta, separators=(",", ":"))

    def get_last_state(self) -> dict[str, Any]:
        try:
            data = json.loads(self.last_state_json or "{}")
            return data if isinstance(data, dict) else {}
        except ValueError:
            return {}

    def set_last_state(self, state: dict[str, Any]) -> None:
        self.last_state_json = json.dumps(state, separators=(",", ":"))


class ScheduleEntry(Base):
    """Unified schedule meal entry bound to a specific feeder under a parent profile."""

    __tablename__ = "schedule_entries"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_new_id)
    profile_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("parent_profiles.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    device_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("feeder_devices.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    external_slot_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    label: Mapped[str] = mapped_column(String(120), nullable=False, default="")
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    start_time: Mapped[str] = mapped_column(String(5), nullable=False)  # HH:MM
    end_time: Mapped[str | None] = mapped_column(String(5), nullable=True)  # HH:MM for wet food
    days_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    portions: Mapped[int | None] = mapped_column(Integer, nullable=True)  # 1..50 for dry
    plate: Mapped[int | None] = mapped_column(Integer, nullable=True)  # 1..3 for wet
    sync_state: Mapped[str] = mapped_column(String(32), nullable=False, default="pending")
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=_utcnow,
        onupdate=_utcnow,
    )

    profile: Mapped["ParentProfile"] = relationship("ParentProfile", back_populates="schedules")
    device: Mapped["FeederDevice"] = relationship("FeederDevice", back_populates="schedules")

    def get_days(self) -> list[str]:
        try:
            data = json.loads(self.days_json or "[]")
            return [str(d).lower() for d in data] if isinstance(data, list) else []
        except ValueError:
            return []

    def set_days(self, days: list[str]) -> None:
        self.days_json = json.dumps([d.lower() for d in days], separators=(",", ":"))
