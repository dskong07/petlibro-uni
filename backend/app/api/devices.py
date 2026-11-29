"""Feeder device discovery, configuration, raw DP inspection, and manual action endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..database import get_db
from ..models import FeederDevice
from ..schemas import (
    DeviceActionResponse,
    DeviceOut,
    DeviceUpdate,
    DiscoverRequest,
    ManualFeedRequest,
    MasterSwitchRequest,
    RawDpsResponse,
    RotatePlateRequest,
)
from ..services.device_service import DeviceService, serialize_device
from ..services.schedule_service import ScheduleService
from .deps import get_device_service, get_schedule_service

router = APIRouter(tags=["devices"])


@router.get("/profiles/{profile_id}/devices", response_model=list[DeviceOut])
async def list_devices(
    profile_id: str,
    db: AsyncSession = Depends(get_db),
    device_svc: DeviceService = Depends(get_device_service),
) -> list[DeviceOut]:
    await device_svc.get_profile_or_404(db, profile_id)
    stmt = (
        select(FeederDevice)
        .where(FeederDevice.profile_id == profile_id)
        .order_by(FeederDevice.created_at.asc())
    )
    devices = list((await db.execute(stmt)).scalars().all())
    return [serialize_device(d) for d in devices]


@router.post("/accounts/{account_id}/discover", response_model=list[DeviceOut])
async def discover_devices(
    account_id: str,
    payload: DiscoverRequest | None = None,
    db: AsyncSession = Depends(get_db),
    device_svc: DeviceService = Depends(get_device_service),
    schedule_svc: ScheduleService = Depends(get_schedule_service),
) -> list[DeviceOut]:
    req = payload or DiscoverRequest()
    devices = await device_svc.discover_devices(db, account_id, manual_ip=req.manual_ip)
    if req.pull_schedules:
        for dev in devices:
            try:
                await schedule_svc.pull_device_schedules(db, dev)
            except Exception:
                pass
    return [serialize_device(d) for d in devices]


@router.patch("/devices/{device_id}", response_model=DeviceOut)
async def update_device(
    device_id: str,
    payload: DeviceUpdate,
    db: AsyncSession = Depends(get_db),
    device_svc: DeviceService = Depends(get_device_service),
) -> DeviceOut:
    dev = await device_svc.update_device(db, device_id, payload)
    return serialize_device(dev)


@router.get("/devices/{device_id}/raw-dps", response_model=RawDpsResponse)
async def get_device_raw_dps(
    device_id: str,
    db: AsyncSession = Depends(get_db),
    device_svc: DeviceService = Depends(get_device_service),
) -> RawDpsResponse:
    res = await device_svc.get_raw_dps(db, device_id)
    return RawDpsResponse(**res)


@router.post("/devices/{device_id}/refresh", response_model=DeviceOut)
async def refresh_device(
    device_id: str,
    db: AsyncSession = Depends(get_db),
    device_svc: DeviceService = Depends(get_device_service),
) -> DeviceOut:
    dev = await device_svc.refresh_device(db, device_id)
    return serialize_device(dev)


@router.post("/devices/{device_id}/feed", response_model=DeviceActionResponse)
async def manual_feed_device(
    device_id: str,
    payload: ManualFeedRequest | None = None,
    db: AsyncSession = Depends(get_db),
    device_svc: DeviceService = Depends(get_device_service),
) -> DeviceActionResponse:
    req = payload or ManualFeedRequest()
    dev, msg = await device_svc.manual_feed(
        db,
        device_id,
        portions=req.portions,
        plate=req.plate,
    )
    return DeviceActionResponse(ok=True, message=msg, device=serialize_device(dev))


@router.post("/devices/{device_id}/stop-feed", response_model=DeviceActionResponse)
async def stop_feed_device(
    device_id: str,
    db: AsyncSession = Depends(get_db),
    device_svc: DeviceService = Depends(get_device_service),
) -> DeviceActionResponse:
    dev, msg = await device_svc.stop_feed(db, device_id)
    return DeviceActionResponse(ok=True, message=msg, device=serialize_device(dev))


@router.post("/devices/{device_id}/rotate-plate", response_model=DeviceActionResponse)
async def rotate_plate_device(
    device_id: str,
    payload: RotatePlateRequest | None = None,
    db: AsyncSession = Depends(get_db),
    device_svc: DeviceService = Depends(get_device_service),
) -> DeviceActionResponse:
    req = payload or RotatePlateRequest()
    dev, msg = await device_svc.rotate_plate(
        db,
        device_id,
        target_plate=req.target_plate,
    )
    return DeviceActionResponse(ok=True, message=msg, device=serialize_device(dev))


@router.post("/devices/{device_id}/master-switch", response_model=DeviceActionResponse)
async def master_switch_device(
    device_id: str,
    payload: MasterSwitchRequest,
    db: AsyncSession = Depends(get_db),
    device_svc: DeviceService = Depends(get_device_service),
) -> DeviceActionResponse:
    dev, msg = await device_svc.set_master_switch(db, device_id, enabled=payload.enabled)
    return DeviceActionResponse(ok=True, message=msg, device=serialize_device(dev))
