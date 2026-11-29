"""Background async poller refreshing feeder telemetry periodically."""

from __future__ import annotations

import asyncio
import logging

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from ..database import SessionLocal
from ..models import FeederDevice
from ..providers.registry import ProviderRegistry, default_registry
from .device_service import DeviceService

_LOGGER = logging.getLogger(__name__)


class BackgroundPoller:
    """Periodically polls all registered feeders to keep status cards up to date."""

    def __init__(
        self,
        *,
        interval_seconds: int = 30,
        session_factory: async_sessionmaker[AsyncSession] = SessionLocal,
        registry: ProviderRegistry = default_registry,
    ) -> None:
        self.interval_seconds = max(10, int(interval_seconds))
        self._session_factory = session_factory
        self._device_service = DeviceService(registry)
        self._task: asyncio.Task[None] | None = None
        self._stop_event = asyncio.Event()

    async def start(self) -> None:
        if self._task is not None and not self._task.done():
            return
        self._stop_event.clear()
        self._task = asyncio.create_task(self._run_loop(), name="petlibro-uni-poller")

    async def stop(self) -> None:
        self._stop_event.set()
        if self._task is not None:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
            self._task = None

    async def poll_once(self) -> None:
        async with self._session_factory() as db:
            ids = list((await db.execute(select(FeederDevice.id))).scalars().all())

        for dev_id in ids:
            if self._stop_event.is_set():
                break
            try:
                async with self._session_factory() as db:
                    await self._device_service.refresh_device(db, dev_id, raise_on_error=False)
            except Exception as exc:
                _LOGGER.debug("Background poll skipped device %s: %s", dev_id, exc)

    async def _run_loop(self) -> None:
        while not self._stop_event.is_set():
            try:
                await asyncio.wait_for(self._stop_event.wait(), timeout=self.interval_seconds)
                break
            except TimeoutError:
                await self.poll_once()
