"""Aggregated FastAPI router mounted under `/api`."""

from __future__ import annotations

from fastapi import APIRouter

from .accounts import router as accounts_router
from .devices import router as devices_router
from .profiles import router as profiles_router
from .schedules import router as schedules_router

api_router = APIRouter()
api_router.include_router(profiles_router)
api_router.include_router(accounts_router)
api_router.include_router(devices_router)
api_router.include_router(schedules_router)
