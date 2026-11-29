"""Common interfaces and normalized data structures for feeder provider adapters."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any


class ProviderError(Exception):
    """Base error raised by provider adapters."""


class ProviderAuthError(ProviderError):
    """Authentication or session validation failure."""


@dataclass
class AuthSessionResult:
    session_data: dict[str, Any]
    account_meta: dict[str, Any] = field(default_factory=dict)


@dataclass
class DiscoveredDevice:
    external_id: str
    model: str
    name: str
    feeder_type: str  # "dry" | "wet"
    online: bool = True
    connection_meta: dict[str, Any] = field(default_factory=dict)
    initial_state: dict[str, Any] = field(default_factory=dict)


@dataclass
class DeviceStatusSnapshot:
    online: bool
    state: dict[str, Any] = field(default_factory=dict)
    updated_connection_meta: dict[str, Any] | None = None
    updated_session_data: dict[str, Any] | None = None


@dataclass
class NormalizedScheduleSlot:
    external_slot_id: str | None
    label: str
    enabled: bool
    start_time: str  # HH:MM
    end_time: str | None = None  # HH:MM for wet food window
    days: list[str] = field(default_factory=list)  # ["mon", ..., "sun"] for dry
    portions: int | None = None
    plate: int | None = None


class ProviderAdapter(ABC):
    """Abstract contract implemented by both PetLibro Lite and PetLibro New adapters."""

    provider_name: str

    @abstractmethod
    async def authenticate(
        self,
        *,
        email: str,
        password: str,
        region_or_country: str,
        timezone: str,
    ) -> AuthSessionResult:
        """Validate credentials and return session tokens."""

    @abstractmethod
    async def discover_devices(
        self,
        *,
        email: str,
        password: str,
        region_or_country: str,
        timezone: str,
        session_data: dict[str, Any],
        manual_ip: str | None = None,
    ) -> tuple[list[DiscoveredDevice], dict[str, Any]]:
        """Discover feeders on the account, returning (devices, updated_session_data)."""

    @abstractmethod
    async def get_status(
        self,
        *,
        external_id: str,
        connection_meta: dict[str, Any],
        email: str,
        password: str,
        region_or_country: str,
        timezone: str,
        session_data: dict[str, Any],
    ) -> DeviceStatusSnapshot:
        """Fetch latest status snapshot for a feeder."""

    @abstractmethod
    async def read_schedules(
        self,
        *,
        external_id: str,
        connection_meta: dict[str, Any],
        email: str,
        password: str,
        region_or_country: str,
        timezone: str,
        session_data: dict[str, Any],
    ) -> tuple[list[NormalizedScheduleSlot], dict[str, Any], dict[str, Any]]:
        """Read native schedules from the device, returning (slots, updated_conn_meta, updated_session)."""

    @abstractmethod
    async def sync_schedules(
        self,
        *,
        external_id: str,
        slots: list[NormalizedScheduleSlot],
        connection_meta: dict[str, Any],
        email: str,
        password: str,
        region_or_country: str,
        timezone: str,
        session_data: dict[str, Any],
    ) -> tuple[list[NormalizedScheduleSlot], dict[str, Any], dict[str, Any]]:
        """Replace/reposition native schedules on the device."""

    @abstractmethod
    async def manual_feed(
        self,
        *,
        external_id: str,
        portions: int | None,
        plate: int | None,
        connection_meta: dict[str, Any],
        email: str,
        password: str,
        region_or_country: str,
        timezone: str,
        session_data: dict[str, Any],
    ) -> dict[str, Any]:
        """Trigger immediate manual feed / lid open, returning updated session data if changed."""

    @abstractmethod
    async def stop_feed(
        self,
        *,
        external_id: str,
        last_state: dict[str, Any],
        connection_meta: dict[str, Any],
        email: str,
        password: str,
        region_or_country: str,
        timezone: str,
        session_data: dict[str, Any],
    ) -> dict[str, Any]:
        """Stop active wet-food manual feed (close lid)."""
