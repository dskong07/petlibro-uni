"""Async HTTPX client for the Tuya-whitelabel PetLibro Lite cloud (`a1.tuyaus.com`).

Implements the 2-step RSA+MD5 login flow and device metadata (`localKey`) lookup.
"""

from __future__ import annotations

import json
import time
import uuid
from dataclasses import dataclass, field
from typing import Any

import httpx

from ..base import ProviderAuthError, ProviderError
from . import cloud_crypto as crypto

_SIGN_FIELDS = (
    "a",
    "appVersion",
    "chKey",
    "clientId",
    "deviceId",
    "et",
    "lang",
    "os",
    "postData",
    "requestId",
    "sid",
    "time",
    "ttid",
    "v",
)

TUYA_ENDPOINTS: dict[str, str] = {
    "1": "https://a1.tuyaus.com/api.json",
    "US": "https://a1.tuyaus.com/api.json",
    "EU": "https://a1.tuyaeu.com/api.json",
    "44": "https://a1.tuyaeu.com/api.json",
    "49": "https://a1.tuyaeu.com/api.json",
    "33": "https://a1.tuyaeu.com/api.json",
    "86": "https://a1.tuyacn.com/api.json",
}


@dataclass
class TuyaLoginResult:
    sid: str
    uid: str
    ecode: str
    email: str
    user_alias: str
    raw: dict[str, Any]


@dataclass
class TuyaCloudClient:
    """Async Tuya-whitelabel cloud client for PetLibro Lite."""

    client_id: str = "vmwyfs95mmaqg5awvcjt"
    device_id: str = "a52225a5988f017a4564c06cc23cac5fd6a1c72067e3"
    app_version: str = "1.0.6"
    sid: str | None = None
    ecode: str | None = None
    timezone_id: str = "America/New_York"
    endpoint: str = "https://a1.tuyaus.com/api.json"
    http_client: httpx.AsyncClient | None = None
    ttid: str = field(default="", init=False)
    ch_key: str = field(default="", init=False)

    def __post_init__(self) -> None:
        self.ttid = f"sdk_thing@{self.client_id}"
        self.ch_key = crypto.get_ch_key(self.client_id)

    def build_form(
        self,
        api: str,
        *,
        version: str = "1.0",
        body: dict[str, Any] | None = None,
        extra: dict[str, Any] | None = None,
        request_id: str | None = None,
        timestamp: str | None = None,
    ) -> tuple[dict[str, str], str]:
        req_id = request_id or str(uuid.uuid4())
        now = timestamp or str(int(time.time()))
        form: dict[str, str] = {
            "a": api,
            "v": version,
            "time": now,
            "requestId": req_id,
            "clientId": self.client_id,
            "ttid": self.ttid,
            "appVersion": self.app_version,
            "osSystem": "13",
            "channel": "oem",
            "deviceId": self.device_id,
            "chKey": self.ch_key,
            "lang": "en_US",
            "os": "Android",
            "et": "3",
            "appRnVersion": "5.72",
            "bizData": (
                '{"customDomainSupport":"1","miniappVersion":'
                '"{\\"AudioKit\\":\\"1.0.0-rc.28\\",\\"BaseKit\\":\\"3.6.12\\",'
                '\\"BizKit\\":\\"3.6.2\\",\\"CategoryCommonBizKit\\":\\"1.0.0\\",'
                '\\"DeviceKit\\":\\"3.7.10\\",\\"HomeKit\\":\\"3.2.0\\",'
                '\\"IPCKit\\":\\"2.0.7\\",\\"MapKit\\":\\"3.0.7\\",'
                '\\"MediaKit\\":\\"3.0.3\\",\\"MiniKit\\":\\"3.3.2\\",'
                '\\"P2PKit\\":\\"2.0.3\\",\\"PlayNetKit\\":\\"1.3.0-rc.16\\",'
                '\\"SweeperKit\\":\\"0.1.13\\",\\"container\\":\\"3.7.38\\"}"}'
            ),
            "deviceCoreVersion": "5.2.0",
            "sdkVersion": "5.2.0",
            "platform": "Android SDK built for arm64",
            "timeZoneId": self.timezone_id,
        }
        if self.sid:
            form["sid"] = self.sid
        if extra:
            form.update({k: str(v) for k, v in extra.items()})
        if body is not None:
            plaintext = json.dumps(body, separators=(",", ":"))
            if self.sid:
                salt = self.ecode or crypto.CH_KEY_SALT
                key = crypto.get_encrypto_key(req_id, salt=salt)
            else:
                key = crypto.request_key(req_id)
            form["postData"] = crypto.encrypt_postdata(req_id, plaintext, key=key)

        sign_input = self._build_sign_input(form)
        form["sign"] = crypto.sign_request(sign_input)
        return form, req_id

    @staticmethod
    def _build_sign_input(form: dict[str, str]) -> str:
        parts: list[str] = []
        for k in sorted(_SIGN_FIELDS):
            if k not in form:
                continue
            v = form[k]
            if k == "postData":
                v = crypto.tuya_swapped_md5_hex(v)
            parts.append(f"{k}={v}")
        return "||".join(parts)

    async def call(
        self,
        api: str,
        *,
        version: str = "1.0",
        body: dict[str, Any] | None = None,
        extra: dict[str, Any] | None = None,
        timeout: float = 15.0,
    ) -> dict[str, Any]:
        form, req_id = self.build_form(api, version=version, body=body, extra=extra)
        try:
            if self.http_client is not None:
                resp = await self.http_client.post(self.endpoint, data=form, timeout=timeout)
            else:
                async with httpx.AsyncClient(timeout=timeout) as client:
                    resp = await client.post(self.endpoint, data=form)
            resp.raise_for_status()
            payload = resp.json()
        except httpx.HTTPError as exc:
            raise ProviderError(f"Tuya cloud HTTP error calling {api}: {exc}") from exc

        if "result" not in payload:
            return payload

        if self.sid:
            salt = self.ecode or crypto.CH_KEY_SALT
            key = crypto.get_encrypto_key(req_id, salt=salt)
        else:
            key = crypto.request_key(req_id)
        try:
            return crypto.decrypt_response_with_key(payload["result"], key)
        except Exception as exc:
            raise ProviderError(f"Failed to decrypt Tuya cloud response for {api}: {exc}") from exc

    async def login(
        self,
        email: str,
        password: str,
        country_code: str = "1",
    ) -> TuyaLoginResult:
        """Execute two-step RSA+MD5 login and populate `sid` and `ecode`."""
        normalized_cc = "".join(ch for ch in country_code if ch.isdigit()) or "1"
        self.sid = None
        self.ecode = None

        step1 = await self.call(
            "smartlife.m.user.username.token.get",
            version="2.0",
            body={"countryCode": normalized_cc, "isUid": False, "username": email},
        )
        if not step1.get("success"):
            err = step1.get("errorMsg") or step1.get("errorCode") or str(step1)
            raise ProviderAuthError(f"PetLibro Lite token lookup failed: {err}")

        tok = step1["result"]
        pb_key = tok["pbKey"]
        login_token = tok["token"]

        encrypted_pw = crypto.rsa_encrypt_password(password, pb_key)
        step2 = await self.call(
            "smartlife.m.user.email.password.login",
            version="3.0",
            body={
                "countryCode": normalized_cc,
                "email": email,
                "ifencrypt": 1,
                "options": '{"group": 1,"mfaCode": ""}',
                "passwd": encrypted_pw,
                "token": login_token,
            },
        )
        if not step2.get("success"):
            err = step2.get("errorMsg") or step2.get("errorCode") or str(step2)
            raise ProviderAuthError(f"PetLibro Lite login failed: {err}")

        user = step2["result"]
        self.sid = user["sid"]
        self.ecode = user["ecode"]
        return TuyaLoginResult(
            sid=user["sid"],
            uid=user["uid"],
            ecode=user["ecode"],
            email=user.get("email", email),
            user_alias=user.get("userAlias", ""),
            raw=user,
        )

    async def device_get(self, dev_id: str) -> dict[str, Any]:
        """Fetch cloud metadata (`localKey`, `name`, `productId`, `mac`) for a Tuya `devId`."""
        resp = await self.call("tuya.m.device.get", version="1.0", body={"devId": dev_id})
        if not resp.get("success"):
            err = resp.get("errorMsg") or resp.get("errorCode") or str(resp)
            if "SESSION" in str(err).upper():
                raise ProviderAuthError(f"Tuya session expired: {err}")
            raise ProviderError(f"device_get({dev_id}) failed: {err}")
        return resp.get("result") or {}

    async def list_account_devices_fallback(self) -> list[dict[str, Any]]:
        """Best-effort cloud home/group enumeration when UDP broadcast discovery is blocked."""
        devices: list[dict[str, Any]] = []
        try:
            homes_resp = await self.call("tuya.m.location.list", version="2.1", body={})
            if not homes_resp.get("success"):
                return []
            homes = homes_resp.get("result") or []
            for home in homes:
                gid = home.get("gid")
                if gid is None:
                    continue
                devs_resp = await self.call(
                    "tuya.m.my.group.device.list",
                    version="1.0",
                    body={"gid": gid},
                )
                if devs_resp.get("success") and isinstance(devs_resp.get("result"), list):
                    devices.extend(devs_resp["result"])
        except Exception:
            return []
        return devices
