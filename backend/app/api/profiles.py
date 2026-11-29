"""Parent profile CRUD endpoints."""

from __future__ import annotations

from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..database import get_db
from ..models import ParentProfile
from ..schemas import ProfileCreate, ProfileOut, ProfileUpdate

router = APIRouter(tags=["profiles"])


def _validate_tz(tz_name: str) -> str:
    cleaned = tz_name.strip()
    try:
        ZoneInfo(cleaned)
    except ZoneInfoNotFoundError as exc:
        raise HTTPException(
            status_code=422,
            detail=f"Unknown IANA timezone: {cleaned!r}",
        ) from exc
    return cleaned


@router.get("/profiles", response_model=list[ProfileOut])
async def list_profiles(db: AsyncSession = Depends(get_db)) -> list[ProfileOut]:
    stmt = select(ParentProfile).order_by(ParentProfile.created_at.asc())
    rows = list((await db.execute(stmt)).scalars().all())
    return [
        ProfileOut(id=p.id, name=p.name, timezone=p.timezone, created_at=p.created_at)
        for p in rows
    ]


@router.post("/profiles", response_model=ProfileOut, status_code=status.HTTP_201_CREATED)
async def create_profile(
    payload: ProfileCreate,
    db: AsyncSession = Depends(get_db),
) -> ProfileOut:
    tz = _validate_tz(payload.timezone)
    profile = ParentProfile(name=payload.name.strip(), timezone=tz)
    db.add(profile)
    await db.commit()
    await db.refresh(profile)
    return ProfileOut(
        id=profile.id,
        name=profile.name,
        timezone=profile.timezone,
        created_at=profile.created_at,
    )


@router.patch("/profiles/{profile_id}", response_model=ProfileOut)
async def update_profile(
    profile_id: str,
    payload: ProfileUpdate,
    db: AsyncSession = Depends(get_db),
) -> ProfileOut:
    profile = await db.get(ParentProfile, profile_id)
    if profile is None:
        raise HTTPException(status_code=404, detail=f"Profile {profile_id} not found.")
    if payload.name is not None:
        profile.name = payload.name.strip()
    if payload.timezone is not None:
        profile.timezone = _validate_tz(payload.timezone)
    await db.commit()
    await db.refresh(profile)
    return ProfileOut(
        id=profile.id,
        name=profile.name,
        timezone=profile.timezone,
        created_at=profile.created_at,
    )


@router.delete("/profiles/{profile_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_profile(
    profile_id: str,
    db: AsyncSession = Depends(get_db),
) -> Response:
    profile = await db.get(ParentProfile, profile_id)
    if profile is None:
        raise HTTPException(status_code=404, detail=f"Profile {profile_id} not found.")
    await db.delete(profile)
    await db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
