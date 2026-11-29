"""Linked PetLibro account endpoints (`petlibro_lite` and `petlibro_new`)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Response, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..database import get_db
from ..models import FeederDevice, LinkedAccount
from ..schemas import AccountTestResponse, LinkedAccountCreate, LinkedAccountOut
from ..services.device_service import DeviceService, serialize_account
from ..services.schedule_service import ScheduleService
from .deps import get_device_service, get_schedule_service

router = APIRouter(tags=["accounts"])


@router.get("/profiles/{profile_id}/accounts", response_model=list[LinkedAccountOut])
async def list_accounts(
    profile_id: str,
    db: AsyncSession = Depends(get_db),
    device_svc: DeviceService = Depends(get_device_service),
) -> list[LinkedAccountOut]:
    await device_svc.get_profile_or_404(db, profile_id)
    stmt = (
        select(LinkedAccount)
        .where(LinkedAccount.profile_id == profile_id)
        .order_by(LinkedAccount.created_at.asc())
    )
    accounts = list((await db.execute(stmt)).scalars().all())
    return [await serialize_account(db, acc) for acc in accounts]


@router.post(
    "/profiles/{profile_id}/accounts",
    response_model=LinkedAccountOut,
    status_code=status.HTTP_201_CREATED,
)
async def create_or_update_account(
    profile_id: str,
    payload: LinkedAccountCreate,
    db: AsyncSession = Depends(get_db),
    device_svc: DeviceService = Depends(get_device_service),
    schedule_svc: ScheduleService = Depends(get_schedule_service),
) -> LinkedAccountOut:
    account = await device_svc.link_account(db, profile_id, payload)
    if payload.auto_discover:
        dev_stmt = select(FeederDevice).where(FeederDevice.linked_account_id == account.id)
        devs = list((await db.execute(dev_stmt)).scalars().all())
        for dev in devs:
            try:
                await schedule_svc.pull_device_schedules(db, dev)
            except Exception:
                pass
    return await serialize_account(db, account)


@router.post("/accounts/{account_id}/test", response_model=AccountTestResponse)
async def test_account(
    account_id: str,
    db: AsyncSession = Depends(get_db),
    device_svc: DeviceService = Depends(get_device_service),
) -> AccountTestResponse:
    account, ok, message = await device_svc.test_account(db, account_id)
    return AccountTestResponse(
        account=await serialize_account(db, account),
        ok=ok,
        message=message,
    )


@router.delete("/accounts/{account_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_account(
    account_id: str,
    db: AsyncSession = Depends(get_db),
    device_svc: DeviceService = Depends(get_device_service),
) -> Response:
    account = await device_svc.get_account_or_404(db, account_id)
    await db.delete(account)
    await db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
