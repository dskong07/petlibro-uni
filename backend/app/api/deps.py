"""FastAPI dependency providers."""

from __future__ import annotations

from fastapi import Depends

from ..providers.registry import ProviderRegistry, default_registry
from ..services.device_service import DeviceService
from ..services.schedule_service import ScheduleService


def get_registry() -> ProviderRegistry:
    return default_registry


def get_device_service(
    registry: ProviderRegistry = Depends(get_registry),
) -> DeviceService:
    return DeviceService(registry)


def get_schedule_service(
    registry: ProviderRegistry = Depends(get_registry),
) -> ScheduleService:
    return ScheduleService(registry)
