"""Async HTTPX client for the PetLibro New cloud API (`api.us.petlibro.com`).

Adapted from `jjjonesjr33/petlibro` (`dev` branch) with automatic re-login on code `1009`.
"""

from __future__ import annotations

import hashlib
import logging
import uuid
from typing import Any
from urllib.parse import urljoin

import httpx

from ..base import ProviderAuthError, ProviderError

_LOGGER = logging.getLogger(__name__)

NOT_YET_LOGIN_CODE = 1009

REGION_URLS: dict[str, str] = {
    "US": "https://api.us.petlibro.com",
    "CA": "https://api.us.petlibro.com",
    "EU": "https://api.eu.petlibro.com",
    "UK": "https://api.eu.petlibro.com",
    "DE": "https://api.eu.petlibro.com",
}


class PetLibroNewClient:
    """Async REST client for PetLibro New accounts and devices."""

    APPID = 1
    APPSN = "c35772530d1041699c87fe62348507a8"

    def __init__(
        self,
        *,
        email: str,
        password: str,
        region: str = "US",
        timezone: str = "America/Los_Angeles",
        token: str | None = None,
        http_client: httpx.AsyncClient | None = None,
    ) -> None:
        self.email = email
        self.password = password
        self.region = (region or "US").upper()
        self.timezone = timezone or "America/Los_Angeles"
        self.token = token
        self.base_url = REGION_URLS.get(self.region, "https://api.us.petlibro.com")
        self._http_client = http_client
        self.token_refreshed = False

    @staticmethod
    def hash_password(password: str) -> str:
        return hashlib.md5(password.encode("utf-8")).hexdigest()

    def _build_headers(self, include_token: bool = True) -> dict[str, str]:
        headers = {
            "source": "ANDROID",
            "language": "EN",
            "timezone": self.timezone,
            "version": "1.3.45",
            "Content-Type": "application/json",
        }
        if include_token and self.token:
            headers["token"] = self.token
        return headers

    async def _send(
        self,
        method: str,
        path: str,
        *,
        json_body: dict[str, Any] | None = None,
        params: dict[str, Any] | None = None,
        include_token: bool = True,
        timeout: float = 15.0,
    ) -> dict[str, Any]:
        url = urljoin(self.base_url, path)
        headers = self._build_headers(include_token=include_token)
        try:
            if self._http_client is not None:
                resp = await self._http_client.request(
                    method,
                    url,
                    json=json_body,
                    params=params,
                    headers=headers,
                    timeout=timeout,
                )
            else:
                async with httpx.AsyncClient(timeout=timeout) as client:
                    resp = await client.request(
                        method,
                        url,
                        json=json_body,
                        params=params,
                        headers=headers,
                    )
        except httpx.HTTPError as exc:
            raise ProviderError(f"PetLibro API network error on {path}: {exc}") from exc

        if resp.status_code != 200:
            raise ProviderError(f"PetLibro API {path} failed with HTTP {resp.status_code}")

        try:
            payload = resp.json()
        except ValueError as exc:
            raise ProviderError(f"Invalid JSON response from PetLibro API {path}") from exc

        if not isinstance(payload, dict):
            raise ProviderError(f"Unexpected response envelope from {path}: {payload!r}")
        return payload

    async def login(self) -> str:
        """Authenticate against `/member/auth/login` and store session token."""
        payload = await self._send(
            "POST",
            "/member/auth/login",
            json_body={
                "appId": self.APPID,
                "appSn": self.APPSN,
                "country": self.region,
                "email": self.email,
                "password": self.hash_password(self.password),
                "phoneBrand": "",
                "phoneSystemVersion": "",
                "timezone": self.timezone,
                "thirdId": None,
                "type": None,
            },
            include_token=False,
        )
        code = payload.get("code")
        data = payload.get("data")
        if code != 0 or not isinstance(data, dict) or not data.get("token"):
            msg = payload.get("msg") or f"code={code}"
            raise ProviderAuthError(f"PetLibro login failed: {msg}")

        self.token = str(data["token"])
        self.token_refreshed = True
        return self.token

    async def request(
        self,
        method: str,
        path: str,
        *,
        json_body: dict[str, Any] | None = None,
        params: dict[str, Any] | None = None,
    ) -> Any:
        """Send an authenticated request, automatically re-logging in once on `code == 1009`."""
        if not self.token:
            await self.login()

        payload = await self._send(
            method,
            path,
            json_body=json_body,
            params=params,
            include_token=True,
        )
        if payload.get("code") == NOT_YET_LOGIN_CODE:
            _LOGGER.info("PetLibro token expired on %s (code 1009); re-authenticating.", path)
            await self.login()
            payload = await self._send(
                method,
                path,
                json_body=json_body,
                params=params,
                include_token=True,
            )

        code = payload.get("code")
        if code != 0:
            msg = payload.get("msg") or f"code={code}"
            if code == NOT_YET_LOGIN_CODE:
                raise ProviderAuthError(f"PetLibro session unauthorized after retry: {msg}")
            raise ProviderError(f"PetLibro API error on {path} (code {code}): {msg}")

        return payload.get("data")

    async def post_serial(
        self,
        path: str,
        serial: str,
        extra: dict[str, Any] | None = None,
    ) -> Any:
        body: dict[str, Any] = {"id": serial, "deviceSn": serial}
        if extra:
            body.update(extra)
        return await self.request("POST", path, json_body=body)

    # --- Account & Device Discovery ------------------------------------------

    async def member_info(self) -> dict[str, Any]:
        res = await self.request("POST", "/member/member/info", json_body={})
        return res if isinstance(res, dict) else {}

    async def list_devices(self) -> list[dict[str, Any]]:
        res = await self.request("POST", "/device/device/list", json_body={})
        return res if isinstance(res, list) else []

    # --- Device Telemetry ----------------------------------------------------

    async def device_base_info(self, serial: str) -> dict[str, Any]:
        res = await self.post_serial("/device/device/baseInfo", serial)
        return res if isinstance(res, dict) else {}

    async def device_real_info(self, serial: str) -> dict[str, Any]:
        res = await self.post_serial("/device/device/realInfo", serial)
        return res if isinstance(res, dict) else {}

    async def device_attribute_settings(self, serial: str) -> dict[str, Any]:
        res = await self.post_serial("/device/setting/getAttributeSetting", serial)
        return res if isinstance(res, dict) else {}

    async def device_grain_status(self, serial: str) -> dict[str, Any]:
        res = await self.post_serial("/device/data/grainStatus", serial)
        return res if isinstance(res, dict) else {}

    async def device_feeding_plan_today_new(self, serial: str) -> dict[str, Any]:
        res = await self.post_serial("/device/feedingPlan/todayNew", serial)
        return res if isinstance(res, dict) else {}

    # --- Polar Wet Food Feeder (PLAF109) Endpoints ---------------------------

    async def device_wet_feeding_plan(self, serial: str) -> dict[str, Any]:
        res = await self.post_serial("/device/wetFeedingPlan/wetListV3", serial)
        return res if isinstance(res, dict) else {}

    async def set_reposition_schedule(
        self,
        serial: str,
        plan: list[dict[str, Any]],
        template_name: str,
    ) -> Any:
        return await self.request(
            "POST",
            "/device/wetFeedingPlan/reposition",
            json_body={
                "deviceSn": serial,
                "plan": plan,
                "templateName": template_name,
            },
        )

    async def set_manual_feed_now(self, serial: str, plate: int) -> Any:
        return await self.request(
            "POST",
            "/device/wetFeedingPlan/manualFeedNow",
            json_body={
                "deviceSn": serial,
                "plate": int(plate),
            },
        )

    async def set_stop_feed_now(self, serial: str, manual_feed_id: int) -> Any:
        return await self.request(
            "POST",
            "/device/wetFeedingPlan/stopFeedNow",
            json_body={
                "deviceSn": serial,
                "feedId": int(manual_feed_id),
            },
        )

    async def set_rotate_food_bowl(self, serial: str) -> Any:
        return await self.request(
            "POST",
            "/device/wetFeedingPlan/platePositionChange",
            json_body={
                "deviceSn": serial,
                "plate": 1,
            },
        )

    # --- Dry Feeder Endpoints (for V2 dry feeders on PetLibro New) -----------

    async def device_feeding_plan_list(self, serial: str) -> list[dict[str, Any]]:
        res = await self.post_serial("/device/feedingPlan/list", serial)
        return res if isinstance(res, list) else []

    async def set_manual_feed_dry(self, serial: str, portions: int = 1) -> Any:
        req_id = str(uuid.uuid4()).replace("-", "")
        return await self.request(
            "POST",
            "/device/device/manualFeeding",
            json_body={
                "deviceSn": serial,
                "grainNum": int(portions),
                "requestId": req_id,
            },
        )

    async def feeding_plan_add(self, serial: str, plan: dict[str, Any]) -> Any:
        return await self.request(
            "POST",
            "/device/feedingPlan/add",
            json_body={
                "id": 0,
                "deviceSn": serial,
                "executionTime": plan["executionTime"],
                "repeatDay": plan.get("repeatDay", "[1,2,3,4,5,6,7]"),
                "label": plan.get("label", ""),
                "enable": bool(plan.get("enable", True)),
                "enableAudio": bool(plan.get("enableAudio", False)),
                "audioTimes": 2,
                "grainNum": int(plan.get("grainNum", 1)),
                "petIds": [],
            },
        )

    async def feeding_plan_delete(self, serial: str, plan_id: int) -> Any:
        return await self.request(
            "POST",
            "/device/feedingPlan/remove",
            json_body={"deviceSn": serial, "planId": int(plan_id)},
        )
