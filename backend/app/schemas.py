"""Pydantic v2 request and response schemas."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field


ProviderType = Literal["petlibro_lite", "petlibro_new"]
FeederType = Literal["dry", "wet"]
SyncState = Literal["synced", "pending", "error"]


# --- Parent Profiles ---------------------------------------------------------


class ProfileCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=120)
    timezone: str = Field(default="America/Los_Angeles", min_length=1, max_length=64)


class ProfileUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    timezone: str | None = Field(default=None, min_length=1, max_length=64)


class ProfileOut(BaseModel):
    id: str
    name: str
    timezone: str
    created_at: datetime


# --- Linked Accounts ---------------------------------------------------------


class LinkedAccountCreate(BaseModel):
    provider: ProviderType
    email: str = Field(..., min_length=3, max_length=255)
    password: str = Field(..., min_length=1)
    region_or_country: str | None = None
    manual_ip: str | None = None
    auto_discover: bool = True


class LinkedAccountOut(BaseModel):
    id: str
    profile_id: str
    provider: ProviderType
    email: str
    region_or_country: str
    status: str
    last_error: str | None
    last_synced_at: datetime | None
    created_at: datetime
    device_count: int = 0


class AccountTestResponse(BaseModel):
    account: LinkedAccountOut
    ok: bool
    message: str


# --- Devices -----------------------------------------------------------------


class DiscoverRequest(BaseModel):
    manual_ip: str | None = None
    pull_schedules: bool = True


class DeviceUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    host: str | None = None
    protocol: str | None = None
    dp_map: dict[str, int] | None = None
    template_name: str | None = None


class DeviceOut(BaseModel):
    id: str
    profile_id: str
    linked_account_id: str
    provider: ProviderType
    external_id: str
    model: str
    name: str
    feeder_type: FeederType
    online: bool
    last_seen_at: datetime | None
    created_at: datetime
    connection_meta: dict[str, Any] = Field(default_factory=dict)
    last_state: dict[str, Any] = Field(default_factory=dict)


class RawDpsResponse(BaseModel):
    device_id: str
    external_id: str
    host: str | None
    dp_map: dict[str, int]
    raw_dps: dict[str, Any]


# --- Device Actions ----------------------------------------------------------


class ManualFeedRequest(BaseModel):
    portions: int | None = Field(default=None, ge=1, le=50)
    plate: int | None = Field(default=None, ge=1, le=3)


class RotatePlateRequest(BaseModel):
    target_plate: int | None = Field(default=None, ge=1, le=3)


class MasterSwitchRequest(BaseModel):
    enabled: bool


class DeviceActionResponse(BaseModel):
    ok: bool
    message: str
    device: DeviceOut


# --- Unified Schedules -------------------------------------------------------


class ScheduleEntryCreate(BaseModel):
    device_id: str
    label: str = Field(default="", max_length=120)
    enabled: bool = True
    start_time: str = Field(..., pattern=r"^\d{2}:\d{2}$")
    end_time: str | None = Field(default=None, pattern=r"^\d{2}:\d{2}$")
    days: list[str] = Field(default_factory=list)
    portions: int | None = Field(default=None, ge=1, le=50)
    plate: int | None = Field(default=None, ge=1, le=3)


class ScheduleEntryUpdate(BaseModel):
    device_id: str | None = None
    label: str | None = Field(default=None, max_length=120)
    enabled: bool | None = None
    start_time: str | None = Field(default=None, pattern=r"^\d{2}:\d{2}$")
    end_time: str | None = None
    days: list[str] | None = None
    portions: int | None = Field(default=None, ge=1, le=50)
    plate: int | None = Field(default=None, ge=1, le=3)


class ScheduleEntryOut(BaseModel):
    id: str
    profile_id: str
    device_id: str
    device_name: str
    device_model: str
    feeder_type: FeederType
    provider: ProviderType
    external_slot_id: str | None
    label: str
    enabled: bool
    start_time: str
    end_time: str | None
    days: list[str]
    portions: int | None
    plate: int | None
    sync_state: SyncState
    last_error: str | None
    updated_at: datetime


class TimelineOccurrence(BaseModel):
    entry_id: str
    device_id: str
    device_name: str
    device_model: str
    feeder_type: FeederType
    provider: ProviderType
    label: str
    enabled: bool
    scheduled_at: datetime
    end_at: datetime | None = None
    start_time: str
    end_time: str | None = None
    portions: int | None = None
    plate: int | None = None
    sync_state: SyncState
    conflict_with: list[str] = Field(default_factory=list)


class ScheduleOverviewOut(BaseModel):
    entries: list[ScheduleEntryOut]
    upcoming: list[TimelineOccurrence]
    next_feed: TimelineOccurrence | None = None


class SyncSummaryResponse(BaseModel):
    ok: bool
    message: str
    entries: list[ScheduleEntryOut]
    errors: list[str] = Field(default_factory=list)
