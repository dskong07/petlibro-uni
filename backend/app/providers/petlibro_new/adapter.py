"""PetLibro New adapter (primarily PLAF109 Polar Wet Food Feeder via Cloud REST)."""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta
import json
import logging
import re
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import httpx

from ..base import (
    AuthSessionResult,
    DeviceStatusSnapshot,
    DiscoveredDevice,
    NormalizedScheduleSlot,
    ProviderAdapter,
    ProviderError,
)
from ..petlibro_lite.schedule_codec import DAYS_BY_WEEKDAY
from .client import PetLibroNewClient

_LOGGER = logging.getLogger(__name__)

WET_FEEDER_IDENTIFIERS = {"PLAF109"}
WET_FEEDER_NAMES = {"POLAR WET FOOD FEEDER"}
DRY_FEEDER_IDENTIFIERS = {"PLAF103", "PLAF107", "PLAF108", "PLAF203", "PLAF205", "PLAF301"}

_DATETIME_OR_HHMM_RE = re.compile(r"(?:(\d{4}-\d{2}-\d{2})[T\s]+)?(\d{1,2}):(\d{2})")


def _extract_hhmm_and_date(raw_val: Any, fallback_hhmm: str) -> tuple[str, str | None]:
    """Extract `('HH:MM', 'YYYY-MM-DD' | None)` from PetLibro time strings.

    Handles both `'2026-11-29 16:30'` (live PLAF109 `wetListV3` format) and `'08:00'` (`HH:MM`).
    """
    if raw_val is not None:
        text = str(raw_val).strip()
        m = _DATETIME_OR_HHMM_RE.search(text)
        if m:
            date_part = m.group(1)
            hh = int(m.group(2))
            mm = int(m.group(3))
            if 0 <= hh <= 23 and 0 <= mm <= 59:
                return f"{hh:02d}:{mm:02d}", date_part
    return fallback_hhmm, None


def _weekday_from_ymd(ymd: str | None) -> str | None:
    if not ymd:
        return None
    try:
        dt = datetime.strptime(ymd[:10], "%Y-%m-%d").date()
        return DAYS_BY_WEEKDAY[dt.weekday()]
    except ValueError:
        return None


def _duration_minutes(start_hhmm: str, end_hhmm: str) -> int:
    sh, sm = (int(x) for x in start_hhmm.split(":"))
    eh, em = (int(x) for x in end_hhmm.split(":"))
    diff = (eh * 60 + em) - (sh * 60 + sm)
    return diff if diff > 0 else diff + 24 * 60


class PetLibroNewAdapter(ProviderAdapter):
    """Provider adapter for PetLibro New cloud devices (PLAF109 Polar wet food feeder)."""

    provider_name = "petlibro_new"

    def __init__(
        self,
        *,
        http_client: httpx.AsyncClient | None = None,
        rotate_cooldown_sec: float = 2.0,
    ) -> None:
        self._http_client = http_client
        self._rotate_cooldown_sec = rotate_cooldown_sec
        self._rotate_locks: dict[str, asyncio.Lock] = {}

    def _build_client(
        self,
        *,
        email: str,
        password: str,
        region_or_country: str,
        timezone: str,
        session_data: dict[str, Any] | None = None,
    ) -> PetLibroNewClient:
        token = (session_data or {}).get("token")
        return PetLibroNewClient(
            email=email,
            password=password,
            region=region_or_country or "US",
            timezone=timezone,
            token=token,
            http_client=self._http_client,
        )

    @staticmethod
    def _extract_session(
        client: PetLibroNewClient,
        prev_session: dict[str, Any],
    ) -> dict[str, Any]:
        out = dict(prev_session)
        if client.token:
            out["token"] = client.token
        return out

    async def authenticate(
        self,
        *,
        email: str,
        password: str,
        region_or_country: str,
        timezone: str,
    ) -> AuthSessionResult:
        client = self._build_client(
            email=email,
            password=password,
            region_or_country=region_or_country or "US",
            timezone=timezone,
        )
        token = await client.login()
        member: dict[str, Any] = {}
        try:
            member = await client.member_info()
        except ProviderError:
            pass
        return AuthSessionResult(
            session_data={"token": token},
            account_meta={
                "nickname": member.get("nickname") or "",
                "region": client.region,
            },
        )

    @staticmethod
    def _classify_device(dev_data: dict[str, Any]) -> tuple[str, str] | None:
        """Return `(feeder_type, model)` if supported feeder, else `None` (fountains/litterboxes)."""
        ident = str(dev_data.get("productIdentifier") or "").upper()
        prod_name = str(dev_data.get("productName") or "").upper()

        if ident in WET_FEEDER_IDENTIFIERS or prod_name in WET_FEEDER_NAMES or "POLAR" in prod_name:
            return "wet", ident or "PLAF109"
        if ident in DRY_FEEDER_IDENTIFIERS or "FEEDER" in prod_name:
            return "dry", ident or "PLAF103"
        return None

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
        client = self._build_client(
            email=email,
            password=password,
            region_or_country=region_or_country or "US",
            timezone=timezone,
            session_data=session_data,
        )
        raw_devices = await client.list_devices()
        discovered: list[DiscoveredDevice] = []

        for item in raw_devices:
            classified = self._classify_device(item)
            if classified is None:
                continue
            feeder_type, model = classified
            serial = str(item.get("deviceSn") or "")
            if not serial:
                continue
            name = item.get("name") or item.get("productName") or f"PetLibro {model}"
            online = bool(item.get("online", True))
            conn_meta: dict[str, Any] = {
                "feeder_type": feeder_type,
                "product_name": item.get("productName") or "",
                "mac": item.get("mac") or "",
                "software_version": item.get("softwareVersion") or "",
                "template_name": "My Schedule",
            }
            discovered.append(
                DiscoveredDevice(
                    external_id=serial,
                    model=model,
                    name=name,
                    feeder_type=feeder_type,
                    online=online,
                    connection_meta=conn_meta,
                    initial_state={"online": online},
                )
            )

        return discovered, self._extract_session(client, session_data)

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
        client = self._build_client(
            email=email,
            password=password,
            region_or_country=region_or_country or "US",
            timezone=timezone,
            session_data=session_data,
        )
        feeder_type = connection_meta.get("feeder_type", "wet")

        if feeder_type == "wet":
            base_info, real_info, attr_settings, wet_plan, today_plan = await asyncio.gather(
                client.device_base_info(external_id),
                client.device_real_info(external_id),
                client.device_attribute_settings(external_id),
                client.device_wet_feeding_plan(external_id),
                client.device_feeding_plan_today_new(external_id),
            )
            merged = {**base_info, **real_info}
            online = bool(merged.get("online", True))
            celsius_raw = real_info.get("temperature")
            temp_c = float(celsius_raw) if isinstance(celsius_raw, (int, float)) else None
            temp_f = round(temp_c * 9.0 / 5.0 + 32.0, 1) if temp_c is not None else None

            manual_feed_id = wet_plan.get("manualFeedId")
            plan_items = wet_plan.get("plan") if isinstance(wet_plan.get("plan"), list) else []
            template_name = wet_plan.get("templateName") or connection_meta.get("template_name") or "My Schedule"
            all_cancelled = bool(wet_plan.get("allCancelState", False))

            updated_conn = dict(connection_meta)
            updated_conn["template_name"] = template_name

            state = {
                "online": online,
                "plate_position": int(real_info.get("platePosition") or wet_plan.get("platePosition") or 1),
                "temperature_c": temp_c,
                "temperature_f": temp_f,
                "door_blocked": bool(real_info.get("barnDoorError", False)),
                "battery_state": merged.get("batteryState", "unknown"),
                "electric_quantity": merged.get("electricQuantity"),
                "wifi_rssi": merged.get("wifiRssi"),
                "wifi_ssid": real_info.get("wifiSsid"),
                "light_switch": bool(real_info.get("lightSwitch", False)),
                "sleep_mode": bool(attr_settings.get("enableSleepMode", False)),
                "remaining_cleaning_days": real_info.get("remainingCleaningDays"),
                "manual_feed_id": manual_feed_id,
                "manual_feed_active": manual_feed_id is not None,
                "template_name": template_name,
                "feeding_plan_active": bool(plan_items and not all_cancelled),
                "schedule_slot_count": len(plan_items),
                "next_feeding_day": merged.get("nextFeedingDay"),
                "next_feeding_time": merged.get("nextFeedingTime"),
                "next_feeding_end_time": merged.get("nextFeedingEndTime"),
                "today_all_skipped": bool((today_plan or {}).get("allSkipped", False)),
            }
            return DeviceStatusSnapshot(
                online=online,
                state=state,
                updated_connection_meta=updated_conn,
                updated_session_data=self._extract_session(client, session_data),
            )

        # Dry feeder on PetLibro New account
        base_info, real_info, grain_status = await asyncio.gather(
            client.device_base_info(external_id),
            client.device_real_info(external_id),
            client.device_grain_status(external_id),
        )
        merged = {**base_info, **real_info}
        online = bool(merged.get("online", True))
        surplus = merged.get("surplusGrain", grain_status.get("surplusGrain", True))
        state = {
            "online": online,
            "device_state": str(merged.get("runningState") or "IDLE").lower(),
            "food_level": "full" if surplus else "low",
            "portions_today": grain_status.get("todayFeedingQuantity"),
            "feeding_plan_active": bool(merged.get("enableFeedingPlan", False)),
            "wifi_rssi": merged.get("wifiRssi"),
        }
        return DeviceStatusSnapshot(
            online=online,
            state=state,
            updated_session_data=self._extract_session(client, session_data),
        )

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
        client = self._build_client(
            email=email,
            password=password,
            region_or_country=region_or_country or "US",
            timezone=timezone,
            session_data=session_data,
        )
        updated_conn = dict(connection_meta)
        feeder_type = connection_meta.get("feeder_type", "wet")

        if feeder_type == "wet":
            wet_plan = await client.device_wet_feeding_plan(external_id)
            template_name = wet_plan.get("templateName") or updated_conn.get("template_name") or "My Schedule"
            updated_conn["template_name"] = template_name
            plan_list = wet_plan.get("plan") if isinstance(wet_plan.get("plan"), list) else []

            plate_dates: dict[str, str] = dict(updated_conn.get("wet_plate_dates") or {})
            slots: list[NormalizedScheduleSlot] = []
            for item in plan_list:
                if not isinstance(item, dict):
                    continue
                plate_num = int(item.get("plate") or 1)
                start_t, start_date = _extract_hhmm_and_date(
                    item.get("executionStartTime") or item.get("executionTime"),
                    "08:00",
                )
                end_t, _ = _extract_hhmm_and_date(item.get("executionEndTime"), "08:30")
                exec_day = str(item.get("executionDay") or start_date or "").strip()
                if exec_day:
                    plate_dates[str(plate_num)] = exec_day[:10]

                wday = _weekday_from_ymd(exec_day)
                days = [wday] if wday else list(DAYS_BY_WEEKDAY)
                item_id = item.get("id")
                is_cancelled = bool(item.get("cancelState", False))
                slots.append(
                    NormalizedScheduleSlot(
                        external_slot_id=str(item_id) if item_id is not None else None,
                        label=str(item.get("label") or f"Plate {plate_num}"),
                        enabled=not is_cancelled,
                        start_time=start_t,
                        end_time=end_t,
                        days=days,
                        portions=None,
                        plate=plate_num,
                    )
                )
            updated_conn["wet_plate_dates"] = plate_dates
            return slots, updated_conn, self._extract_session(client, session_data)

        # Dry feeder fallback on PetLibro New
        plans = await client.device_feeding_plan_list(external_id)
        slots = []
        for p in plans:
            raw_days = p.get("repeatDay") or "[1,2,3,4,5,6,7]"
            try:
                nums = json.loads(raw_days) if isinstance(raw_days, str) else raw_days
                days = [DAYS_BY_WEEKDAY[int(n) - 1] for n in nums if 1 <= int(n) <= 7]
            except Exception:
                days = list(DAYS_BY_WEEKDAY)
            slots.append(
                NormalizedScheduleSlot(
                    external_slot_id=str(p.get("id")) if p.get("id") is not None else None,
                    label=str(p.get("label") or ""),
                    enabled=bool(p.get("enable", True)),
                    start_time=str(p.get("executionTime") or "08:00")[:5],
                    end_time=None,
                    days=days,
                    portions=int(p.get("grainNum") or 1),
                    plate=None,
                )
            )
        return slots, updated_conn, self._extract_session(client, session_data)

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
        client = self._build_client(
            email=email,
            password=password,
            region_or_country=region_or_country or "US",
            timezone=timezone,
            session_data=session_data,
        )
        updated_conn = dict(connection_meta)
        feeder_type = connection_meta.get("feeder_type", "wet")

        if feeder_type == "wet":
            current_wet = await client.device_wet_feeding_plan(external_id)
            template_name = (
                current_wet.get("templateName")
                or updated_conn.get("template_name")
                or "My Schedule"
            )
            updated_conn["template_name"] = template_name

            existing_by_plate: dict[int, Any] = {}
            existing_date_by_plate: dict[int, str] = {}
            use_dated_format = bool(
                current_wet.get("groupId")
                or current_wet.get("baseTime")
                or updated_conn.get("wet_plate_dates")
            )
            for existing_item in current_wet.get("plan") or []:
                if isinstance(existing_item, dict) and existing_item.get("plate") is not None:
                    p_num = int(existing_item["plate"])
                    existing_by_plate[p_num] = existing_item.get("id")
                    _, parsed_dt = _extract_hhmm_and_date(
                        existing_item.get("executionStartTime"),
                        "08:00",
                    )
                    e_day = str(existing_item.get("executionDay") or parsed_dt or "").strip()
                    if e_day:
                        existing_date_by_plate[p_num] = e_day[:10]
                        use_dated_format = True

            try:
                tz = ZoneInfo(timezone or "UTC")
            except ZoneInfoNotFoundError:
                tz = ZoneInfo("UTC")
            today_local = datetime.now(tz).date()
            saved_plate_dates: dict[str, str] = dict(updated_conn.get("wet_plate_dates") or {})

            # Polar only stores active plate openings in `wetFeedingPlan/reposition`.
            # Disabled slots stay persisted in SQLite so the user can toggle them back on later.
            enabled_slots = [s for s in slots if s.enabled]
            enabled_slots.sort(key=lambda s: (s.plate or 1, s.start_time))

            reposition_plan: list[dict[str, Any]] = []
            used_date_times: set[tuple[str, str]] = set()
            for idx, s in enumerate(enabled_slots):
                plate_num = int(s.plate or 1)
                slot_id: int | None = None
                if s.external_slot_id and s.external_slot_id.isdigit():
                    slot_id = int(s.external_slot_id)
                elif plate_num in existing_by_plate and existing_by_plate[plate_num] is not None:
                    slot_id = int(existing_by_plate[plate_num])

                start_hhmm, _ = _extract_hhmm_and_date(s.start_time, "08:00")
                end_hhmm, _ = _extract_hhmm_and_date(s.end_time, "08:30")
                duration_mins = _duration_minutes(start_hhmm, end_hhmm)

                if use_dated_format:
                    target_days = {d.lower() for d in (s.days or DAYS_BY_WEEKDAY)}
                    chosen_ymd = existing_date_by_plate.get(plate_num) or saved_plate_dates.get(str(plate_num))
                    # Verify chosen_ymd matches requested weekday(s) and doesn't collide
                    if (
                        not chosen_ymd
                        or (_weekday_from_ymd(chosen_ymd) not in target_days)
                        or ((chosen_ymd, start_hhmm) in used_date_times)
                    ):
                        chosen_ymd = None
                        for offset in range(14):
                            cand = today_local + timedelta(days=offset)
                            cand_ymd = cand.strftime("%Y-%m-%d")
                            if (
                                DAYS_BY_WEEKDAY[cand.weekday()] in target_days
                                and (cand_ymd, start_hhmm) not in used_date_times
                            ):
                                chosen_ymd = cand_ymd
                                break
                        if not chosen_ymd:
                            chosen_ymd = (today_local + timedelta(days=idx)).strftime("%Y-%m-%d")

                    used_date_times.add((chosen_ymd, start_hhmm))
                    saved_plate_dates[str(plate_num)] = chosen_ymd
                    start_dt = datetime.strptime(f"{chosen_ymd} {start_hhmm}", "%Y-%m-%d %H:%M")
                    end_dt = start_dt + timedelta(minutes=duration_mins)
                    exec_start_wire = start_dt.strftime("%Y-%m-%d %H:%M")
                    exec_end_wire = end_dt.strftime("%Y-%m-%d %H:%M")
                else:
                    exec_start_wire = start_hhmm
                    exec_end_wire = end_hhmm

                item_payload: dict[str, Any] = {
                    "id": slot_id,
                    "plate": plate_num,
                    "label": s.label if s.label is not None else f"Plate {plate_num}",
                    "executionStartTime": exec_start_wire,
                    "executionEndTime": exec_end_wire,
                    "feedingDuration": duration_mins,
                }
                reposition_plan.append(item_payload)

            updated_conn["wet_plate_dates"] = saved_plate_dates
            await client.set_reposition_schedule(external_id, reposition_plan, template_name)

            # Re-fetch wetListV3 to capture server-assigned IDs per plate
            refreshed_wet = await client.device_wet_feeding_plan(external_id)
            refreshed_by_plate: dict[int, str] = {}
            for r_item in refreshed_wet.get("plan") or []:
                if isinstance(r_item, dict) and r_item.get("plate") is not None and r_item.get("id") is not None:
                    refreshed_by_plate[int(r_item["plate"])] = str(r_item["id"])

            synced_slots: list[NormalizedScheduleSlot] = []
            for s in slots:
                start_hhmm, _ = _extract_hhmm_and_date(s.start_time, "08:00")
                end_hhmm, _ = _extract_hhmm_and_date(s.end_time, "08:30")
                ext_id = refreshed_by_plate.get(int(s.plate or 1), s.external_slot_id) if s.enabled else s.external_slot_id
                synced_slots.append(
                    NormalizedScheduleSlot(
                        external_slot_id=ext_id,
                        label=s.label,
                        enabled=s.enabled,
                        start_time=start_hhmm,
                        end_time=end_hhmm,
                        days=list(s.days or DAYS_BY_WEEKDAY),
                        portions=None,
                        plate=s.plate,
                    )
                )
            return synced_slots, updated_conn, self._extract_session(client, session_data)

        # Dry feeder fallback on PetLibro New: replace plans cleanly
        existing_plans = await client.device_feeding_plan_list(external_id)
        for ep in existing_plans:
            if ep.get("id") is not None:
                await client.feeding_plan_delete(external_id, int(ep["id"]))

        day_to_num = {d: idx + 1 for idx, d in enumerate(DAYS_BY_WEEKDAY)}
        for s in slots:
            nums = sorted({day_to_num[d.lower()] for d in s.days if d.lower() in day_to_num})
            if not nums:
                nums = [1, 2, 3, 4, 5, 6, 7]
            await client.feeding_plan_add(
                external_id,
                {
                    "executionTime": s.start_time,
                    "repeatDay": "[" + ",".join(str(n) for n in nums) + "]",
                    "label": (s.label or "").replace(" ", ""),
                    "enable": s.enabled,
                    "grainNum": int(s.portions or 1),
                },
            )
        refreshed, updated_conn, updated_sess = await self.read_schedules(
            external_id=external_id,
            connection_meta=updated_conn,
            email=email,
            password=password,
            region_or_country=region_or_country,
            timezone=timezone,
            session_data=self._extract_session(client, session_data),
        )
        return refreshed, updated_conn, updated_sess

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
        client = self._build_client(
            email=email,
            password=password,
            region_or_country=region_or_country or "US",
            timezone=timezone,
            session_data=session_data,
        )
        feeder_type = connection_meta.get("feeder_type", "wet")
        if feeder_type == "wet":
            target_plate = int(plate or 1)
            if target_plate not in (1, 2, 3):
                raise ProviderError("Plate must be 1, 2, or 3 for Polar wet food feeder.")
            await client.set_manual_feed_now(external_id, target_plate)
        else:
            await client.set_manual_feed_dry(external_id, int(portions or 1))
        return self._extract_session(client, session_data)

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
        client = self._build_client(
            email=email,
            password=password,
            region_or_country=region_or_country or "US",
            timezone=timezone,
            session_data=session_data,
        )
        manual_feed_id = last_state.get("manual_feed_id")
        if manual_feed_id is None:
            wet_plan = await client.device_wet_feeding_plan(external_id)
            manual_feed_id = wet_plan.get("manualFeedId")
        if manual_feed_id is None and last_state.get("manual_feed_active"):
            # Polar firmware uses sentinel feedId 666666666 for active manual lid openings
            manual_feed_id = 666666666
        if manual_feed_id is None:
            raise ProviderError("No active manual feed lid opening found to stop.")
        await client.set_stop_feed_now(external_id, int(manual_feed_id))
        return self._extract_session(client, session_data)

    async def rotate_plate(
        self,
        *,
        external_id: str,
        target_plate: int | None,
        last_state: dict[str, Any],
        email: str,
        password: str,
        region_or_country: str,
        timezone: str,
        session_data: dict[str, Any],
    ) -> dict[str, Any]:
        """Rotate Polar bowl either 1 step (`target_plate=None`) or to `target_plate` (1..3)."""
        lock = self._rotate_locks.setdefault(external_id, asyncio.Lock())
        if lock.locked():
            raise ProviderError("Bowl rotation is already in progress.")

        async with lock:
            client = self._build_client(
                email=email,
                password=password,
                region_or_country=region_or_country or "US",
                timezone=timezone,
                session_data=session_data,
            )
            if target_plate is None:
                await client.set_rotate_food_bowl(external_id)
                return self._extract_session(client, session_data)

            if target_plate not in (1, 2, 3):
                raise ProviderError("Target plate must be 1, 2, or 3.")

            real_info = await client.device_real_info(external_id)
            curr = int(real_info.get("platePosition") or last_state.get("plate_position") or 1)
            steps = (target_plate - curr) % 3
            for idx in range(steps):
                await client.set_rotate_food_bowl(external_id)
                if idx + 1 < steps and self._rotate_cooldown_sec > 0:
                    await asyncio.sleep(self._rotate_cooldown_sec)

            return self._extract_session(client, session_data)
