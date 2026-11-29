"""Async wrapper around `tinytuya` for PetLibro Lite LAN discovery and DP control."""

from __future__ import annotations

import asyncio
import json
import logging
from typing import Any

import tinytuya

from ..base import ProviderError

_LOGGER = logging.getLogger(__name__)


class TuyaLanError(ProviderError):
    """Raised when LAN communication with a Tuya feeder fails."""


class TuyaLanDeviceClient:
    """Thread-safe async wrapper for a single Tuya LAN device with sticky DP cache."""

    def __init__(
        self,
        *,
        device_id: str,
        local_key: str,
        host: str,
        protocol: str = "3.4",
    ) -> None:
        self.device_id = device_id
        self.local_key = local_key
        self.host = host
        self.protocol = protocol
        self._lock = asyncio.Lock()
        self._device: tinytuya.OutletDevice | None = None
        self._dp_cache: dict[str, Any] = {}

    def reconfigure(self, *, local_key: str, host: str, protocol: str = "3.4") -> None:
        if (self.local_key, self.host, self.protocol) != (local_key, host, protocol):
            self.local_key = local_key
            self.host = host
            self.protocol = protocol
            self._device = None

    def _ensure_device(self) -> tinytuya.OutletDevice:
        if self._device is None:
            dev = tinytuya.OutletDevice(
                self.device_id,
                self.host,
                self.local_key,
                version=float(self.protocol),
            )
            dev.set_socketRetryLimit(2)
            dev.set_socketPersistent(True)
            dev.set_socketTimeout(5)
            self._device = dev
        return self._device

    async def status(self) -> dict[str, Any]:
        """Poll LAN `status()` and merge with sticky DP cache."""
        def _blocking_status() -> dict[str, Any]:
            dev = self._ensure_device()
            resp = dev.status()
            if not isinstance(resp, dict):
                raise TuyaLanError(f"Unexpected LAN response from {self.host}: {resp!r}")
            if "Error" in resp:
                # Reset socket so next attempt renegotiates cleanly
                self._device = None
                raise TuyaLanError(f"Feeder at {self.host} returned error: {resp.get('Error')}")
            return resp.get("dps") or {}

        async with self._lock:
            fresh = await asyncio.to_thread(_blocking_status)

        normalized = {str(k): v for k, v in fresh.items()}
        merged = dict(self._dp_cache)
        merged.update(normalized)
        self._dp_cache = merged
        return dict(merged)

    async def set_dp(self, dp: int | str, value: Any) -> None:
        """Write a single DP value over LAN."""
        def _blocking_set() -> None:
            dev = self._ensure_device()
            dev.set_value(int(dp), value)

        async with self._lock:
            try:
                await asyncio.to_thread(_blocking_set)
            except Exception as exc:
                self._device = None
                raise TuyaLanError(f"Failed writing DP {dp} to {self.host}: {exc}") from exc


def _normalize_scan(raw: Any) -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    if not isinstance(raw, dict):
        return out
    for entry in raw.values():
        if not isinstance(entry, dict):
            continue
        dev_id = entry.get("gwId") or entry.get("id")
        if dev_id:
            out[str(dev_id)] = entry
    return out


async def async_lan_scan(forcescan: bool = False) -> dict[str, dict[str, Any]]:
    """Run `tinytuya.deviceScan` in a worker thread."""
    def _scan() -> dict[str, dict[str, Any]]:
        try:
            raw = tinytuya.deviceScan(verbose=False, forcescan=forcescan)
        except Exception as exc:
            _LOGGER.warning("tinytuya.deviceScan(forcescan=%s) failed: %s", forcescan, exc)
            return {}
        return _normalize_scan(raw)

    return await asyncio.to_thread(_scan)


async def async_probe_ip(ip: str) -> dict[str, Any] | None:
    """Locate a Tuya device at a specific LAN IP via passive then active scan."""
    for forced in (False, True):
        scan = await async_lan_scan(forcescan=forced)
        for entry in scan.values():
            if entry.get("ip") == ip:
                return entry
    return None


def parse_daily_counter(raw: Any) -> int | None:
    """Parse DP 109 `'N|N|N'` into today's portion count."""
    if isinstance(raw, int):
        return raw
    if not isinstance(raw, str) or "|" not in raw:
        return None
    head = raw.split("|", 1)[0].strip()
    if head and head.lstrip("-").isdigit():
        return int(head)
    return None


def parse_feed_event(raw: Any) -> dict[str, Any] | None:
    """Normalize DP 247/237 JSON payload into `{'portions': N, 'time': unix_ts}`."""
    if not raw or raw == 0 or raw == "0":
        return None
    try:
        obj = json.loads(raw) if isinstance(raw, str) else raw
    except (ValueError, TypeError):
        return None
    if not isinstance(obj, dict):
        return None
    ts = obj.get("time")
    if not isinstance(ts, (int, float)) or ts <= 0:
        return None
    return {"portions": int(obj.get("value") or 0), "time": int(ts)}
