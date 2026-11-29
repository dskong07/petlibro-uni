"""PetLibro Lite adapter (PLAF103 Granary / Tuya LAN + whitelabel cloud)."""

from __future__ import annotations

import asyncio
import json
import logging
import time
from typing import Any

import httpx

from ...security import SecretVault, vault as default_vault
from ..base import (
    AuthSessionResult,
    DeviceStatusSnapshot,
    DiscoveredDevice,
    NormalizedScheduleSlot,
    ProviderAdapter,
    ProviderAuthError,
    ProviderError,
)
from .cloud_client import TUYA_ENDPOINTS, TuyaCloudClient
from .lan_client import (
    TuyaLanDeviceClient,
    async_lan_scan,
    async_probe_ip,
    parse_daily_counter,
    parse_feed_event,
)
from .schedule_codec import DAYS_BY_WEEKDAY, ScheduleSlot, decode, encode, encode_base64

_LOGGER = logging.getLogger(__name__)

# Default Tuya Data Point mapping (PLAF203 camera feeder profile)
DEFAULT_DP_MAP: dict[str, int] = {
    "master_switch": 101,
    "daily_counters": 109,
    "schedules": 231,
    "feed_portions": 232,
    "device_state": 233,
    "warning": 236,
    "last_scheduled_feed": 237,
    "food_level": 241,
    "last_manual_feed": 247,
}

# Standard Tuya Pet Feeder DP profile used by PLAF103 Granary WiFi Feeder (PetLibro Lite)
PLAF103_DP_MAP: dict[str, int] = {
    "master_switch": 113,       # indicator LED bool (PLAF103 has no master power bool; 101 is ro power_mode)
    "daily_counters": 15,       # feed_report
    "schedules": 1,             # meal_plan (raw base64 5-byte records)
    "feed_portions": 3,         # manual_feed (1..50)
    "device_state": 4,          # feed_state ("standby" | "feeding" | "feed_end" | ...)
    "warning": 14,              # fault bitmap
    "last_scheduled_feed": 15,
    "food_level": 108,          # surplus_state ("full" | "lack")
    "last_manual_feed": 115,    # plan_feed_report
}

WARNING_LABELS: dict[int, str] = {
    0: "ok",
    2: "outlet_blocked",
}
ACTIVE_WARN_WINDOW_SEC = 3600


class _WarningEdgeTracker:
    """Tracks rising edges on sticky DP 236 warning codes per device."""

    def __init__(self) -> None:
        self.prev_code: int | None = None
        self.raised_at: int | None = None

    def evaluate(
        self,
        warn_code: int | None,
        last_manual: dict[str, Any] | None,
        last_scheduled: dict[str, Any] | None,
    ) -> str:
        now = int(time.time())
        if (
            self.prev_code is not None
            and (warn_code or 0) > 0
            and (self.prev_code or 0) == 0
        ):
            self.raised_at = now
        if (warn_code or 0) == 0:
            self.raised_at = None
        self.prev_code = warn_code

        if self.raised_at is not None:
            feed_times = [
                ev["time"]
                for ev in (last_manual, last_scheduled)
                if ev and isinstance(ev.get("time"), int)
            ]
            latest_feed = max(feed_times) if feed_times else None
            feed_cleared = latest_feed is not None and latest_feed > self.raised_at
            faded = (now - self.raised_at) >= ACTIVE_WARN_WINDOW_SEC
            if not feed_cleared and not faded:
                return WARNING_LABELS.get(warn_code or 0, f"warning_{warn_code}")
        return "ok"


class PetLibroLiteAdapter(ProviderAdapter):
    """Provider adapter for PetLibro Lite feeders (e.g., PLAF103 Granary)."""

    provider_name = "petlibro_lite"

    def __init__(
        self,
        *,
        secret_vault: SecretVault | None = None,
        http_client: httpx.AsyncClient | None = None,
    ) -> None:
        self._vault = secret_vault or default_vault
        self._http_client = http_client
        self._lan_clients: dict[str, TuyaLanDeviceClient] = {}
        self._warn_trackers: dict[str, _WarningEdgeTracker] = {}

    def _build_cloud_client(
        self,
        *,
        region_or_country: str,
        timezone: str,
        sid: str | None = None,
        ecode: str | None = None,
    ) -> TuyaCloudClient:
        endpoint = TUYA_ENDPOINTS.get(region_or_country.upper(), "https://a1.tuyaus.com/api.json")
        return TuyaCloudClient(
            sid=sid,
            ecode=ecode,
            timezone_id=timezone,
            endpoint=endpoint,
            http_client=self._http_client,
        )

    def _get_lan_client(self, external_id: str, connection_meta: dict[str, Any]) -> TuyaLanDeviceClient:
        host = (connection_meta.get("host") or "").strip()
        if not host:
            raise ProviderError(
                f"No LAN IP configured for feeder {external_id}. Set the device LAN IP or run discovery."
            )
        enc_key = connection_meta.get("encrypted_local_key")
        local_key = self._vault.decrypt_str(enc_key) if enc_key else connection_meta.get("local_key", "")
        if not local_key:
            raise ProviderError(
                f"Missing Tuya localKey for feeder {external_id}. Re-discover devices from account."
            )
        protocol = str(connection_meta.get("protocol") or "3.4")

        client = self._lan_clients.get(external_id)
        if client is None:
            client = TuyaLanDeviceClient(
                device_id=external_id,
                local_key=local_key,
                host=host,
                protocol=protocol,
            )
            self._lan_clients[external_id] = client
        else:
            client.reconfigure(local_key=local_key, host=host, protocol=protocol)
        return client

    @staticmethod
    def _detect_schema_profile(meta: dict[str, Any]) -> tuple[dict[str, int], str]:
        """Inspect Tuya cloud `schema` / `dps` to pick PLAF103 (DP 1 base64) vs PLAF203 (DP 231 hex)."""
        raw_schema = meta.get("schema")
        if isinstance(raw_schema, str) and raw_schema:
            try:
                items = json.loads(raw_schema)
                if isinstance(items, list):
                    by_code = {
                        str(it.get("code")): it
                        for it in items
                        if isinstance(it, dict) and it.get("code")
                    }
                    if "meal_plan" in by_code and int(by_code["meal_plan"].get("id", 0)) == 1:
                        dp_map = dict(PLAF103_DP_MAP)
                        if "manual_feed" in by_code:
                            dp_map["feed_portions"] = int(by_code["manual_feed"]["id"])
                        if "feed_state" in by_code:
                            dp_map["device_state"] = int(by_code["feed_state"]["id"])
                        if "surplus_state" in by_code:
                            dp_map["food_level"] = int(by_code["surplus_state"]["id"])
                        if "fault" in by_code:
                            dp_map["warning"] = int(by_code["fault"]["id"])
                        enc = "base64" if by_code["meal_plan"].get("type") == "raw" else "hex"
                        return dp_map, enc
            except Exception:
                pass

        cloud_dps = meta.get("dps") if isinstance(meta.get("dps"), dict) else {}
        if ("4" in cloud_dps or "108" in cloud_dps or "1" in cloud_dps) and "231" not in cloud_dps:
            return dict(PLAF103_DP_MAP), "base64"

        return dict(DEFAULT_DP_MAP), "hex"

    @staticmethod
    def resolve_dp_map(
        connection_meta: dict[str, Any],
        raw_dps: dict[str, Any] | None = None,
    ) -> dict[str, int]:
        custom = connection_meta.get("dp_map")
        # Auto-upgrade legacy untouched DEFAULT_DP_MAP when live LAN DPs clearly match PLAF103 (DP 4/108)
        if (
            raw_dps
            and ("4" in raw_dps or "108" in raw_dps)
            and "233" not in raw_dps
            and "241" not in raw_dps
            and (not isinstance(custom, dict) or custom == DEFAULT_DP_MAP)
        ):
            return dict(PLAF103_DP_MAP)

        merged = dict(DEFAULT_DP_MAP)
        if isinstance(custom, dict):
            for k, v in custom.items():
                if k in merged and isinstance(v, int) and v > 0:
                    merged[k] = v
        return merged

    async def authenticate(
        self,
        *,
        email: str,
        password: str,
        region_or_country: str,
        timezone: str,
    ) -> AuthSessionResult:
        cc = region_or_country or "1"
        client = self._build_cloud_client(region_or_country=cc, timezone=timezone)
        res = await client.login(email=email, password=password, country_code=cc)
        return AuthSessionResult(
            session_data={
                "sid": res.sid,
                "ecode": res.ecode,
                "uid": res.uid,
            },
            account_meta={"user_alias": res.user_alias},
        )

    async def _ensure_cloud_session(
        self,
        *,
        email: str,
        password: str,
        region_or_country: str,
        timezone: str,
        session_data: dict[str, Any],
    ) -> tuple[TuyaCloudClient, dict[str, Any]]:
        sid = session_data.get("sid")
        ecode = session_data.get("ecode")
        if sid and ecode:
            client = self._build_cloud_client(
                region_or_country=region_or_country,
                timezone=timezone,
                sid=sid,
                ecode=ecode,
            )
            return client, dict(session_data)

        auth = await self.authenticate(
            email=email,
            password=password,
            region_or_country=region_or_country,
            timezone=timezone,
        )
        client = self._build_cloud_client(
            region_or_country=region_or_country,
            timezone=timezone,
            sid=auth.session_data["sid"],
            ecode=auth.session_data["ecode"],
        )
        return client, auth.session_data

    async def discover_devices(
        self,
        *,
        email: str,
        password: str,
        region_or_country: str,
        timezone: str,
        session_data: dict[str, Any],
        manual_ip: str | None = None,
    ) -> tuple[list[DiscoveredDevice], dict[str, Any]]:
        client, updated_session = await self._ensure_cloud_session(
            email=email,
            password=password,
            region_or_country=region_or_country or "1",
            timezone=timezone,
            session_data=session_data,
        )

        scan_results: dict[str, dict[str, Any]] = {}
        clean_ip = (manual_ip or "").strip()
        if clean_ip:
            probed = await async_probe_ip(clean_ip)
            if probed and (probed.get("gwId") or probed.get("id")):
                dev_id = str(probed.get("gwId") or probed.get("id"))
                scan_results[dev_id] = probed
        else:
            scan_results = await async_lan_scan(forcescan=False)
            if not scan_results:
                scan_results = await async_lan_scan(forcescan=True)

        discovered: list[DiscoveredDevice] = []
        matched_ids: set[str] = set()

        for dev_id, scan_entry in scan_results.items():
            try:
                meta = await client.device_get(dev_id)
            except ProviderAuthError:
                auth = await self.authenticate(
                    email=email,
                    password=password,
                    region_or_country=region_or_country or "1",
                    timezone=timezone,
                )
                updated_session = auth.session_data
                client = self._build_cloud_client(
                    region_or_country=region_or_country or "1",
                    timezone=timezone,
                    sid=updated_session["sid"],
                    ecode=updated_session["ecode"],
                )
                meta = await client.device_get(dev_id)
            except ProviderError as exc:
                _LOGGER.info("Skipping LAN Tuya device %s: %s", dev_id, exc)
                continue

            local_key = meta.get("localKey")
            if not local_key:
                continue

            ip = scan_entry.get("ip") or clean_ip
            raw_ver = scan_entry.get("version")
            if isinstance(raw_ver, (int, float)):
                protocol = f"{raw_ver:.1f}"
            elif isinstance(raw_ver, str) and raw_ver:
                protocol = raw_ver
            else:
                protocol = "3.4"

            name = meta.get("name") or f"Granary Feeder ({dev_id[-6:]})"
            model = self._infer_model(name, meta)
            detected_dp_map, sched_encoding = self._detect_schema_profile(meta)
            cloud_dps = meta.get("dps") if isinstance(meta.get("dps"), dict) else {}
            cached_sched_raw = cloud_dps.get(str(detected_dp_map["schedules"]))
            conn_meta: dict[str, Any] = {
                "host": ip,
                "protocol": protocol,
                "encrypted_local_key": self._vault.encrypt_str(local_key),
                "product_id": meta.get("productId") or "",
                "mac": meta.get("mac") or "",
                "dp_map": detected_dp_map,
                "schedules_encoding": sched_encoding,
            }
            if isinstance(cached_sched_raw, str):
                conn_meta["cached_schedules_raw"] = cached_sched_raw
            discovered.append(
                DiscoveredDevice(
                    external_id=dev_id,
                    model=model,
                    name=name,
                    feeder_type="dry",
                    online=bool(ip),
                    connection_meta=conn_meta,
                    initial_state={},
                )
            )
            matched_ids.add(dev_id)

        # Fallback: if UDP broadcast is blocked across VLANs and user supplied `manual_ip`,
        # query cloud home list to retrieve owned device(s) + localKey and bind to `manual_ip`.
        if not discovered:
            cloud_devs = await client.list_account_devices_fallback()
            for meta in cloud_devs:
                dev_id = str(meta.get("devId") or "")
                local_key = meta.get("localKey")
                if not dev_id or not local_key or dev_id in matched_ids:
                    continue
                name = meta.get("name") or f"Granary Feeder ({dev_id[-6:]})"
                model = self._infer_model(name, meta)
                detected_dp_map, sched_encoding = self._detect_schema_profile(meta)
                cloud_dps = meta.get("dps") if isinstance(meta.get("dps"), dict) else {}
                cached_sched_raw = cloud_dps.get(str(detected_dp_map["schedules"]))
                host_ip = clean_ip if len(cloud_devs) == 1 else ""
                conn_meta = {
                    "host": host_ip,
                    "protocol": "3.4",
                    "encrypted_local_key": self._vault.encrypt_str(local_key),
                    "product_id": meta.get("productId") or "",
                    "mac": meta.get("mac") or "",
                    "dp_map": detected_dp_map,
                    "schedules_encoding": sched_encoding,
                }
                if isinstance(cached_sched_raw, str):
                    conn_meta["cached_schedules_raw"] = cached_sched_raw
                discovered.append(
                    DiscoveredDevice(
                        external_id=dev_id,
                        model=model,
                        name=name,
                        feeder_type="dry",
                        online=bool(host_ip),
                        connection_meta=conn_meta,
                        initial_state={},
                    )
                )

        return discovered, updated_session

    @staticmethod
    def _infer_model(name: str, meta: dict[str, Any]) -> str:
        upper = f"{name} {meta.get('productName', '')}".upper()
        for candidate in ("PLAF103", "PLAF203", "PLAF107", "PLAF108"):
            if candidate in upper:
                return candidate
        return "PLAF103"

    def _parse_dps(
        self,
        external_id: str,
        dps: dict[str, Any],
        dp_map: dict[str, int],
        fallback_schedules_raw: str | None = None,
    ) -> dict[str, Any]:
        master_raw = dps.get(str(dp_map["master_switch"]))
        master_on: bool | None = None
        if isinstance(master_raw, bool):
            master_on = master_raw
        elif isinstance(master_raw, str):
            master_on = master_raw.lower() == "true"

        schedules_raw = dps.get(str(dp_map["schedules"])) or fallback_schedules_raw
        decoded_slots = decode(schedules_raw) if isinstance(schedules_raw, str) else []

        warn_raw = dps.get(str(dp_map["warning"]))
        warn_code = (
            int(warn_raw)
            if isinstance(warn_raw, (int, str)) and str(warn_raw).lstrip("-").isdigit()
            else None
        )
        last_manual = parse_feed_event(dps.get(str(dp_map["last_manual_feed"])))
        last_scheduled = parse_feed_event(dps.get(str(dp_map["last_scheduled_feed"])))

        tracker = self._warn_trackers.setdefault(external_id, _WarningEdgeTracker())
        warning_label = tracker.evaluate(warn_code, last_manual, last_scheduled)

        counters_raw = dps.get(str(dp_map["daily_counters"]))
        portions_today = parse_daily_counter(counters_raw)

        raw_food = str(dps.get(str(dp_map["food_level"])) or "unknown").lower()
        if raw_food == "lack":
            raw_food = "low"

        raw_batt = dps.get("11")
        battery_pct = int(raw_batt) if isinstance(raw_batt, int) else None

        return {
            "master_on": master_on,
            "device_state": dps.get(str(dp_map["device_state"])) or "standby",
            "food_level": raw_food,
            "battery_percentage": battery_pct,
            "warning": warning_label,
            "warning_code": warn_code,
            "portions_today": portions_today,
            "last_manual_feed": last_manual,
            "last_scheduled_feed": last_scheduled,
            "schedule_slot_count": len(decoded_slots),
            "feeding_plan_active": any(s.enabled for s in decoded_slots),
            "raw_dps": dps,
        }

    async def get_status(
        self,
        *,
        external_id: str,
        connection_meta: dict[str, Any],
        email: str,
        password: str,
        region_or_country: str,
        timezone: str,
        session_data: dict[str, Any],
    ) -> DeviceStatusSnapshot:
        lan = self._get_lan_client(external_id, connection_meta)
        dps = await lan.status()
        dp_map = self.resolve_dp_map(connection_meta, dps)
        updated_conn = dict(connection_meta)
        if dp_map == PLAF103_DP_MAP and updated_conn.get("dp_map") != PLAF103_DP_MAP:
            updated_conn["dp_map"] = dict(PLAF103_DP_MAP)
            updated_conn["schedules_encoding"] = "base64"
        parsed = self._parse_dps(
            external_id,
            dps,
            dp_map,
            fallback_schedules_raw=updated_conn.get("cached_schedules_raw"),
        )
        return DeviceStatusSnapshot(
            online=True,
            state=parsed,
            updated_connection_meta=updated_conn,
        )

    async def get_raw_dps(
        self,
        *,
        external_id: str,
        connection_meta: dict[str, Any],
    ) -> dict[str, Any]:
        lan = self._get_lan_client(external_id, connection_meta)
        return await lan.status()

    async def read_schedules(
        self,
        *,
        external_id: str,
        connection_meta: dict[str, Any],
        email: str,
        password: str,
        region_or_country: str,
        timezone: str,
        session_data: dict[str, Any],
    ) -> tuple[list[NormalizedScheduleSlot], dict[str, Any], dict[str, Any]]:
        updated_conn = dict(connection_meta)
        updated_sess = dict(session_data)

        dps: dict[str, Any] = {}
        try:
            lan = self._get_lan_client(external_id, updated_conn)
            dps = await lan.status()
        except ProviderError as exc:
            _LOGGER.warning("LAN status failed during read_schedules for %s (%s); trying cloud DPS.", external_id, exc)

        dp_map = self.resolve_dp_map(updated_conn, dps)
        if dp_map == PLAF103_DP_MAP and updated_conn.get("dp_map") != PLAF103_DP_MAP:
            updated_conn["dp_map"] = dict(PLAF103_DP_MAP)
            updated_conn["schedules_encoding"] = "base64"

        raw_sched = dps.get(str(dp_map["schedules"]))

        # On PLAF103, DP 1 (`meal_plan`, attr=96) is not broadcast in LAN status(),
        # so fetch the authoritative DP snapshot from Tuya cloud `device_get`.
        if raw_sched is None and email and password:
            try:
                cloud_client, updated_sess = await self._ensure_cloud_session(
                    email=email,
                    password=password,
                    region_or_country=region_or_country or "1",
                    timezone=timezone,
                    session_data=updated_sess,
                )
                try:
                    meta = await cloud_client.device_get(external_id)
                except ProviderAuthError:
                    auth = await self.authenticate(
                        email=email,
                        password=password,
                        region_or_country=region_or_country or "1",
                        timezone=timezone,
                    )
                    updated_sess = auth.session_data
                    cloud_client = self._build_cloud_client(
                        region_or_country=region_or_country or "1",
                        timezone=timezone,
                        sid=updated_sess["sid"],
                        ecode=updated_sess["ecode"],
                    )
                    meta = await cloud_client.device_get(external_id)

                detected_map, sched_enc = self._detect_schema_profile(meta)
                if updated_conn.get("dp_map") in (None, DEFAULT_DP_MAP):
                    dp_map = detected_map
                    updated_conn["dp_map"] = detected_map
                    updated_conn["schedules_encoding"] = sched_enc

                cloud_dps = meta.get("dps") if isinstance(meta.get("dps"), dict) else {}
                raw_sched = cloud_dps.get(str(dp_map["schedules"]))
            except ProviderError as exc:
                _LOGGER.warning("Cloud DP schedule fallback failed for %s: %s", external_id, exc)
                raw_sched = updated_conn.get("cached_schedules_raw")

        if isinstance(raw_sched, str):
            updated_conn["cached_schedules_raw"] = raw_sched

        slots = decode(raw_sched) if isinstance(raw_sched, str) else []
        normalized = [
            NormalizedScheduleSlot(
                external_slot_id=str(idx),
                label=f"Slot {idx + 1}",
                enabled=slot.enabled,
                start_time=slot.time_str,
                end_time=None,
                days=list(slot.days),
                portions=slot.portions,
                plate=None,
            )
            for idx, slot in enumerate(slots)
        ]
        return normalized, updated_conn, updated_sess

    async def sync_schedules(
        self,
        *,
        external_id: str,
        slots: list[NormalizedScheduleSlot],
        connection_meta: dict[str, Any],
        email: str,
        password: str,
        region_or_country: str,
        timezone: str,
        session_data: dict[str, Any],
    ) -> tuple[list[NormalizedScheduleSlot], dict[str, Any], dict[str, Any]]:
        lan = self._get_lan_client(external_id, connection_meta)
        dps_snapshot: dict[str, Any] = {}
        try:
            dps_snapshot = await lan.status()
        except ProviderError:
            pass
        dp_map = self.resolve_dp_map(connection_meta, dps_snapshot)
        updated_conn = dict(connection_meta)
        if dp_map == PLAF103_DP_MAP and updated_conn.get("dp_map") != PLAF103_DP_MAP:
            updated_conn["dp_map"] = dict(PLAF103_DP_MAP)
            updated_conn["schedules_encoding"] = "base64"

        tuya_slots: list[ScheduleSlot] = []
        for slot in slots:
            hh, mm = (int(part) for part in slot.start_time.split(":"))
            days = [d.lower() for d in slot.days if d.lower() in DAYS_BY_WEEKDAY]
            if not days:
                days = list(DAYS_BY_WEEKDAY)
            tuya_slots.append(
                ScheduleSlot(
                    hour=hh,
                    minute=mm,
                    portions=int(slot.portions or 1),
                    enabled=bool(slot.enabled),
                    days=days,
                )
            )

        use_base64 = (
            updated_conn.get("schedules_encoding") == "base64"
            or dp_map["schedules"] == 1
        )
        wire_payload = encode_base64(tuya_slots) if use_base64 else encode(tuya_slots)
        await lan.set_dp(dp_map["schedules"], wire_payload)
        updated_conn["cached_schedules_raw"] = wire_payload
        await asyncio.sleep(0.3)
        await lan.status()

        synced = [
            NormalizedScheduleSlot(
                external_slot_id=str(idx),
                label=orig.label,
                enabled=ts.enabled,
                start_time=ts.time_str,
                end_time=None,
                days=list(ts.days),
                portions=ts.portions,
                plate=None,
            )
            for idx, (orig, ts) in enumerate(zip(slots, tuya_slots))
        ]
        return synced, updated_conn, dict(session_data)

    async def manual_feed(
        self,
        *,
        external_id: str,
        portions: int | None,
        plate: int | None,
        connection_meta: dict[str, Any],
        email: str,
        password: str,
        region_or_country: str,
        timezone: str,
        session_data: dict[str, Any],
    ) -> dict[str, Any]:
        amount = int(portions or 1)
        if not 1 <= amount <= 50:
            raise ProviderError("Portions must be between 1 and 50 for PetLibro Lite feeder.")
        lan = self._get_lan_client(external_id, connection_meta)
        dps_snapshot: dict[str, Any] = {}
        try:
            dps_snapshot = await lan.status()
        except ProviderError:
            pass
        dp_map = self.resolve_dp_map(connection_meta, dps_snapshot)
        await lan.set_dp(dp_map["feed_portions"], amount)
        return dict(session_data)

    async def stop_feed(
        self,
        *,
        external_id: str,
        last_state: dict[str, Any],
        connection_meta: dict[str, Any],
        email: str,
        password: str,
        region_or_country: str,
        timezone: str,
        session_data: dict[str, Any],
    ) -> dict[str, Any]:
        raise ProviderError("Stop-feed lid control is only supported on wet food feeders (PLAF109).")

    async def set_master_switch(
        self,
        *,
        external_id: str,
        enabled: bool,
        connection_meta: dict[str, Any],
    ) -> None:
        lan = self._get_lan_client(external_id, connection_meta)
        dp_map = self.resolve_dp_map(connection_meta)
        await lan.set_dp(dp_map["master_switch"], bool(enabled))
        await asyncio.sleep(0.3)
