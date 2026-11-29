"""Unified feeding schedule CRUD and native device sync endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from ..database import get_db
from ..models import FeederDevice
from ..schemas import (
    ScheduleEntryCreate,
    ScheduleEntryOut,
    ScheduleEntryUpdate,
    ScheduleOverviewOut,
    SyncSummaryResponse,
)
from ..services.schedule_service import ScheduleService, serialize_schedule_entry
from .deps import get_schedule_service

router = APIRouter(tags=["schedules"])


@router.get("/profiles/{profile_id}/schedules", response_model=ScheduleOverviewOut)
async def list_schedules(
    profile_id: str,
    device_id: str | None = Query(default=None),
    db: AsyncSession = Depends(get_db),
    schedule_svc: ScheduleService = Depends(get_schedule_service),
) -> ScheduleOverviewOut:
    return await schedule_svc.list_profile_schedules(db, profile_id, device_id=device_id)


@router.post(
    "/profiles/{profile_id}/schedules",
    response_model=ScheduleEntryOut,
    status_code=status.HTTP_201_CREATED,
)
async def create_schedule_entry(
    profile_id: str,
    payload: ScheduleEntryCreate,
    db: AsyncSession = Depends(get_db),
    schedule_svc: ScheduleService = Depends(get_schedule_service),
) -> ScheduleEntryOut:
    return await schedule_svc.create_entry(db, profile_id, payload)


@router.patch("/schedules/{entry_id}", response_model=ScheduleEntryOut)
async def update_schedule_entry(
    entry_id: str,
    payload: ScheduleEntryUpdate,
    db: AsyncSession = Depends(get_db),
    schedule_svc: ScheduleService = Depends(get_schedule_service),
) -> ScheduleEntryOut:
    return await schedule_svc.update_entry(db, entry_id, payload)


@router.delete("/schedules/{entry_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_schedule_entry(
    entry_id: str,
    db: AsyncSession = Depends(get_db),
    schedule_svc: ScheduleService = Depends(get_schedule_service),
) -> Response:
    await schedule_svc.delete_entry(db, entry_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/profiles/{profile_id}/schedules/pull", response_model=SyncSummaryResponse)
async def pull_schedules_from_devices(
    profile_id: str,
    db: AsyncSession = Depends(get_db),
    schedule_svc: ScheduleService = Depends(get_schedule_service),
) -> SyncSummaryResponse:
    entries, errors = await schedule_svc.pull_profile_schedules(db, profile_id)
    ok = len(errors) == 0
    msg = (
        f"Pulled {len(entries)} schedule slot(s) from feeders."
        if ok
        else f"Pulled schedules with {len(errors)} device warning(s)."
    )
    return SyncSummaryResponse(ok=ok, message=msg, entries=entries, errors=errors)


@router.post("/devices/{device_id}/schedules/push", response_model=SyncSummaryResponse)
async def push_schedules_to_device(
    device_id: str,
    db: AsyncSession = Depends(get_db),
    schedule_svc: ScheduleService = Depends(get_schedule_service),
) -> SyncSummaryResponse:
    rows, err = await schedule_svc.push_device_schedules(db, device_id)
    device = await db.get(FeederDevice, device_id)
    assert device is not None
    serialized = [serialize_schedule_entry(r, device) for r in rows]
    if err:
        return SyncSummaryResponse(
            ok=False,
            message=f"Failed pushing schedule to {device.name}: {err}",
            entries=serialized,
            errors=[err],
        )
    return SyncSummaryResponse(
        ok=True,
        message=f"Synced {len(serialized)} schedule slot(s) to {device.name}.",
        entries=serialized,
        errors=[],
    )
