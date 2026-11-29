"""Unified feeding schedule CRUD, device-aware validation, native sync, and timeline projection."""

from __future__ import annotations

from datetime import datetime, time, timedelta
import re
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..models import FeederDevice, LinkedAccount, ParentProfile, ScheduleEntry
from ..providers.base import NormalizedScheduleSlot, ProviderError
from ..providers.petlibro_lite.schedule_codec import DAYS_BY_WEEKDAY, MAX_SCHEDULE_SLOTS
from ..providers.registry import ProviderRegistry
from ..schemas import (
    ScheduleEntryCreate,
    ScheduleEntryOut,
    ScheduleEntryUpdate,
    ScheduleOverviewOut,
    TimelineOccurrence,
)
from ..security import SecretVault, vault as default_vault


_SAFE_HHMM_RE = re.compile(r"(?:\d{4}-\d{2}-\d{2}[T\s]+)?(\d{1,2}):(\d{2})")


def _try_parse_hhmm(val: str | None) -> tuple[int, int] | None:
    if not val:
        return None
    m = _SAFE_HHMM_RE.search(val.strip())
    if not m:
        return None
    hh, mm = int(m.group(1)), int(m.group(2))
    if 0 <= hh <= 23 and 0 <= mm <= 59:
        return hh, mm
    return None


def _parse_hhmm(val: str, field_name: str = "time") -> tuple[int, int]:
    parts = val.split(":")
    if len(parts) != 2 or not all(p.isdigit() for p in parts):
        raise HTTPException(status_code=422, detail=f"Invalid {field_name} format: {val!r} (expected HH:MM)")
    hh, mm = int(parts[0]), int(parts[1])
    if not (0 <= hh <= 23 and 0 <= mm <= 59):
        raise HTTPException(status_code=422, detail=f"{field_name} out of range: {val!r}")
    return hh, mm


def _minutes_since_midnight(hhmm: str) -> int:
    hh, mm = _parse_hhmm(hhmm)
    return hh * 60 + mm


def _canonical_days(days: list[str]) -> list[str]:
    valid = set(DAYS_BY_WEEKDAY)
    picked = {d.strip().lower() for d in days if d.strip().lower() in valid}
    order = {d: idx for idx, d in enumerate(DAYS_BY_WEEKDAY)}
    return sorted(picked, key=lambda d: order[d])


def serialize_schedule_entry(entry: ScheduleEntry, device: FeederDevice) -> ScheduleEntryOut:
    return ScheduleEntryOut(
        id=entry.id,
        profile_id=entry.profile_id,
        device_id=entry.device_id,
        device_name=device.name,
        device_model=device.model,
        feeder_type=device.feeder_type,  # type: ignore[arg-type]
        provider=device.provider,  # type: ignore[arg-type]
        external_slot_id=entry.external_slot_id,
        label=entry.label,
        enabled=entry.enabled,
        start_time=entry.start_time,
        end_time=entry.end_time,
        days=entry.get_days(),
        portions=entry.portions,
        plate=entry.plate,
        sync_state=entry.sync_state,  # type: ignore[arg-type]
        last_error=entry.last_error,
        updated_at=entry.updated_at,
    )


class ScheduleService:
    """Manages unified schedule persistence, feeder-specific validation, and native sync."""

    def __init__(
        self,
        registry: ProviderRegistry,
        secret_vault: SecretVault | None = None,
    ) -> None:
        self.registry = registry
        self.vault = secret_vault or default_vault

    async def _validate_for_device(
        self,
        db: AsyncSession,
        *,
        device: FeederDevice,
        enabled: bool,
        start_time: str,
        end_time: str | None,
        days: list[str],
        portions: int | None,
        plate: int | None,
        exclude_entry_id: str | None = None,
    ) -> tuple[str, str | None, list[str], int | None, int | None]:
        """Validate and normalize fields according to `device.feeder_type` ('dry' vs 'wet')."""
        _parse_hhmm(start_time, "start_time")

        existing_stmt = select(ScheduleEntry).where(ScheduleEntry.device_id == device.id)
        if exclude_entry_id:
            existing_stmt = existing_stmt.where(ScheduleEntry.id != exclude_entry_id)
        peer_entries = list((await db.execute(existing_stmt)).scalars().all())

        if device.feeder_type == "dry":
            norm_days = _canonical_days(days)
            if not norm_days:
                raise HTTPException(
                    status_code=422,
                    detail="Dry feeder schedules require at least one weekday selected.",
                )
            if portions is None or not (1 <= portions <= 50):
                raise HTTPException(
                    status_code=422,
                    detail="Dry feeder schedules require `portions` between 1 and 50.",
                )
            if len(peer_entries) + 1 > MAX_SCHEDULE_SLOTS:
                raise HTTPException(
                    status_code=422,
                    detail=f"Dry feeder supports at most {MAX_SCHEDULE_SLOTS} schedule slots.",
                )
            return start_time, None, norm_days, int(portions), None

        # Wet feeder (PLAF109 Polar)
        if not end_time:
            raise HTTPException(
                status_code=422,
                detail="Wet food feeder schedules require an `end_time` lid-close window.",
            )
        start_mins = _minutes_since_midnight(start_time)
        end_mins = _minutes_since_midnight(end_time)
        if start_mins >= end_mins:
            raise HTTPException(
                status_code=422,
                detail="Wet food feeder `end_time` must be later than `start_time`.",
            )
        if plate is None or plate not in (1, 2, 3):
            raise HTTPException(
                status_code=422,
                detail="Wet food feeder schedules require `plate` 1, 2, or 3.",
            )

        norm_wet_days = _canonical_days(days) or list(DAYS_BY_WEEKDAY)

        if enabled:
            for peer in peer_entries:
                if not peer.enabled:
                    continue
                if peer.plate == plate:
                    raise HTTPException(
                        status_code=422,
                        detail=f"Plate {plate} already has an enabled schedule on {device.name}.",
                    )
                peer_days = set(peer.get_days() or DAYS_BY_WEEKDAY)
                days_intersect = bool(set(norm_wet_days) & peer_days)
                if days_intersect and peer.end_time:
                    p_start_parsed = _try_parse_hhmm(peer.start_time)
                    p_end_parsed = _try_parse_hhmm(peer.end_time)
                    if p_start_parsed and p_end_parsed:
                        p_start = p_start_parsed[0] * 60 + p_start_parsed[1]
                        p_end = p_end_parsed[0] * 60 + p_end_parsed[1]
                        if start_mins < p_end and p_start < end_mins:
                            raise HTTPException(
                                status_code=422,
                                detail=(
                                    f"Wet food window {start_time}-{end_time} overlaps with "
                                    f"Plate {peer.plate} ({peer.start_time}-{peer.end_time}) on {device.name}."
                                ),
                            )

        return start_time, end_time, norm_wet_days, None, int(plate)

    async def push_device_schedules(
        self,
        db: AsyncSession,
        device_id: str,
    ) -> tuple[list[ScheduleEntry], str | None]:
        """Push all local `ScheduleEntry` rows for `device_id` to the physical/cloud feeder."""
        device = await db.get(FeederDevice, device_id)
        if device is None:
            raise HTTPException(status_code=404, detail=f"Device {device_id} not found.")
        account = await db.get(LinkedAccount, device.linked_account_id)
        profile = await db.get(ParentProfile, device.profile_id)
        if account is None or profile is None:
            raise HTTPException(status_code=404, detail="Device account or profile missing.")

        stmt = (
            select(ScheduleEntry)
            .where(ScheduleEntry.device_id == device.id)
            .order_by(ScheduleEntry.start_time.asc(), ScheduleEntry.plate.asc())
        )
        entries = list((await db.execute(stmt)).scalars().all())

        slots = [
            NormalizedScheduleSlot(
                external_slot_id=e.external_slot_id,
                label=e.label,
                enabled=e.enabled,
                start_time=e.start_time,
                end_time=e.end_time,
                days=e.get_days(),
                portions=e.portions,
                plate=e.plate,
            )
            for e in entries
        ]

        password = self.vault.decrypt_str(account.encrypted_password)
        session_data = self.vault.decrypt_json(account.encrypted_session_json)
        adapter = self.registry.get(device.provider)

        try:
            synced_slots, updated_conn, updated_sess = await adapter.sync_schedules(
                external_id=device.external_id,
                slots=slots,
                connection_meta=device.get_connection_meta(),
                email=account.email,
                password=password,
                region_or_country=account.region_or_country,
                timezone=profile.timezone,
                session_data=session_data,
            )
            device.set_connection_meta(updated_conn)
            account.encrypted_session_json = self.vault.encrypt_json(updated_sess)
            for entry, synced in zip(entries, synced_slots):
                entry.external_slot_id = synced.external_slot_id
                entry.sync_state = "synced"
                entry.last_error = None
            await db.commit()
            for entry in entries:
                await db.refresh(entry)
            return entries, None
        except ProviderError as exc:
            err_msg = str(exc)
            for entry in entries:
                entry.sync_state = "error"
                entry.last_error = err_msg
            await db.commit()
            for entry in entries:
                await db.refresh(entry)
            return entries, err_msg

    async def pull_device_schedules(
        self,
        db: AsyncSession,
        device: FeederDevice,
    ) -> list[ScheduleEntry]:
        """Pull native schedules from a single device into `ScheduleEntry` rows."""
        account = await db.get(LinkedAccount, device.linked_account_id)
        profile = await db.get(ParentProfile, device.profile_id)
        if account is None or profile is None:
            raise HTTPException(status_code=404, detail="Device account or profile missing.")

        password = self.vault.decrypt_str(account.encrypted_password)
        session_data = self.vault.decrypt_json(account.encrypted_session_json)
        adapter = self.registry.get(device.provider)

        pulled_slots, updated_conn, updated_sess = await adapter.read_schedules(
            external_id=device.external_id,
            connection_meta=device.get_connection_meta(),
            email=account.email,
            password=password,
            region_or_country=account.region_or_country,
            timezone=profile.timezone,
            session_data=session_data,
        )
        device.set_connection_meta(updated_conn)
        account.encrypted_session_json = self.vault.encrypt_json(updated_sess)

        existing_stmt = select(ScheduleEntry).where(ScheduleEntry.device_id == device.id)
        existing_entries = list((await db.execute(existing_stmt)).scalars().all())

        # Preserve custom user labels on dry slots when time + days + portions match
        label_lookup: dict[tuple[str, tuple[str, ...], int | None], str] = {}
        disabled_wet_entries: list[ScheduleEntry] = []
        for old in existing_entries:
            if device.feeder_type == "dry" and old.label and not old.label.startswith("Slot "):
                label_lookup[(old.start_time, tuple(old.get_days()), old.portions)] = old.label
            if device.feeder_type == "wet" and not old.enabled:
                disabled_wet_entries.append(old)

        active_pulled_plates = {s.plate for s in pulled_slots if s.plate is not None}

        for old in existing_entries:
            if old in disabled_wet_entries and old.plate not in active_pulled_plates:
                continue
            await db.delete(old)
        await db.flush()

        new_entries: list[ScheduleEntry] = []
        for slot in pulled_slots:
            preserved_label = label_lookup.get(
                (slot.start_time, tuple(slot.days), slot.portions),
                slot.label,
            )
            entry = ScheduleEntry(
                profile_id=device.profile_id,
                device_id=device.id,
                external_slot_id=slot.external_slot_id,
                label=preserved_label,
                enabled=slot.enabled,
                start_time=slot.start_time,
                end_time=slot.end_time,
                portions=slot.portions,
                plate=slot.plate,
                sync_state="synced",
                last_error=None,
            )
            entry.set_days(slot.days)
            db.add(entry)
            new_entries.append(entry)

        await db.commit()
        all_stmt = (
            select(ScheduleEntry)
            .where(ScheduleEntry.device_id == device.id)
            .order_by(ScheduleEntry.start_time.asc())
        )
        return list((await db.execute(all_stmt)).scalars().all())

    async def pull_profile_schedules(
        self,
        db: AsyncSession,
        profile_id: str,
    ) -> tuple[list[ScheduleEntryOut], list[str]]:
        profile = await db.get(ParentProfile, profile_id)
        if profile is None:
            raise HTTPException(status_code=404, detail=f"Profile {profile_id} not found.")

        dev_stmt = select(FeederDevice).where(FeederDevice.profile_id == profile_id)
        devices = list((await db.execute(dev_stmt)).scalars().all())
        errors: list[str] = []

        for dev in devices:
            try:
                await self.pull_device_schedules(db, dev)
            except ProviderError as exc:
                errors.append(f"{dev.name}: {exc}")

        overview = await self.list_profile_schedules(db, profile_id)
        return overview.entries, errors

    async def create_entry(
        self,
        db: AsyncSession,
        profile_id: str,
        payload: ScheduleEntryCreate,
    ) -> ScheduleEntryOut:
        profile = await db.get(ParentProfile, profile_id)
        if profile is None:
            raise HTTPException(status_code=404, detail=f"Profile {profile_id} not found.")
        device = await db.get(FeederDevice, payload.device_id)
        if device is None or device.profile_id != profile_id:
            raise HTTPException(status_code=404, detail="Target feeder device not found in this profile.")

        start_t, end_t, norm_days, portions, plate = await self._validate_for_device(
            db,
            device=device,
            enabled=payload.enabled,
            start_time=payload.start_time,
            end_time=payload.end_time,
            days=payload.days,
            portions=payload.portions,
            plate=payload.plate,
        )

        default_label = payload.label.strip()
        if not default_label:
            default_label = f"Plate {plate}" if device.feeder_type == "wet" else "Dry Meal"

        entry = ScheduleEntry(
            profile_id=profile_id,
            device_id=device.id,
            label=default_label,
            enabled=payload.enabled,
            start_time=start_t,
            end_time=end_t,
            portions=portions,
            plate=plate,
            sync_state="pending",
        )
        entry.set_days(norm_days)
        db.add(entry)
        await db.commit()
        await db.refresh(entry)

        await self.push_device_schedules(db, device.id)
        await db.refresh(entry)
        return serialize_schedule_entry(entry, device)

    async def update_entry(
        self,
        db: AsyncSession,
        entry_id: str,
        payload: ScheduleEntryUpdate,
    ) -> ScheduleEntryOut:
        entry = await db.get(ScheduleEntry, entry_id)
        if entry is None:
            raise HTTPException(status_code=404, detail=f"Schedule entry {entry_id} not found.")

        old_device_id = entry.device_id
        target_device_id = payload.device_id or entry.device_id
        target_device = await db.get(FeederDevice, target_device_id)
        if target_device is None or target_device.profile_id != entry.profile_id:
            raise HTTPException(status_code=404, detail="Target feeder device not found in this profile.")

        new_enabled = payload.enabled if payload.enabled is not None else entry.enabled
        new_start = payload.start_time if payload.start_time is not None else entry.start_time
        new_end = payload.end_time if "end_time" in payload.model_fields_set else entry.end_time
        new_days = payload.days if payload.days is not None else entry.get_days()
        new_portions = payload.portions if "portions" in payload.model_fields_set else entry.portions
        new_plate = payload.plate if "plate" in payload.model_fields_set else entry.plate

        start_t, end_t, norm_days, portions, plate = await self._validate_for_device(
            db,
            device=target_device,
            enabled=new_enabled,
            start_time=new_start,
            end_time=new_end,
            days=new_days,
            portions=new_portions,
            plate=new_plate,
            exclude_entry_id=entry.id if target_device_id == old_device_id else None,
        )

        if target_device_id != old_device_id:
            entry.external_slot_id = None
        entry.device_id = target_device.id
        if payload.label is not None:
            entry.label = payload.label.strip() or (
                f"Plate {plate}" if target_device.feeder_type == "wet" else "Dry Meal"
            )
        entry.enabled = new_enabled
        entry.start_time = start_t
        entry.end_time = end_t
        entry.set_days(norm_days)
        entry.portions = portions
        entry.plate = plate
        entry.sync_state = "pending"
        entry.last_error = None

        await db.commit()
        await db.refresh(entry)

        if old_device_id != target_device.id:
            await self.push_device_schedules(db, old_device_id)
        await self.push_device_schedules(db, target_device.id)
        await db.refresh(entry)
        return serialize_schedule_entry(entry, target_device)

    async def delete_entry(self, db: AsyncSession, entry_id: str) -> None:
        entry = await db.get(ScheduleEntry, entry_id)
        if entry is None:
            raise HTTPException(status_code=404, detail=f"Schedule entry {entry_id} not found.")
        device_id = entry.device_id
        await db.delete(entry)
        await db.commit()
        await self.push_device_schedules(db, device_id)

    async def list_profile_schedules(
        self,
        db: AsyncSession,
        profile_id: str,
        *,
        device_id: str | None = None,
        reference_now: datetime | None = None,
    ) -> ScheduleOverviewOut:
        profile = await db.get(ParentProfile, profile_id)
        if profile is None:
            raise HTTPException(status_code=404, detail=f"Profile {profile_id} not found.")

        dev_stmt = select(FeederDevice).where(FeederDevice.profile_id == profile_id)
        devices = {d.id: d for d in (await db.execute(dev_stmt)).scalars().all()}

        entry_stmt = select(ScheduleEntry).where(ScheduleEntry.profile_id == profile_id)
        if device_id:
            entry_stmt = entry_stmt.where(ScheduleEntry.device_id == device_id)
        entry_stmt = entry_stmt.order_by(ScheduleEntry.start_time.asc(), ScheduleEntry.plate.asc())
        rows = list((await db.execute(entry_stmt)).scalars().all())

        serialized = [
            serialize_schedule_entry(r, devices[r.device_id])
            for r in rows
            if r.device_id in devices
        ]

        try:
            tz = ZoneInfo(profile.timezone)
        except ZoneInfoNotFoundError:
            tz = ZoneInfo("UTC")

        now_local = reference_now.astimezone(tz) if reference_now else datetime.now(tz)
        upcoming = self._project_upcoming_occurrences(serialized, now_local)
        next_feed = upcoming[0] if upcoming else None
        return ScheduleOverviewOut(entries=serialized, upcoming=upcoming, next_feed=next_feed)

    @staticmethod
    def _project_upcoming_occurrences(
        entries: list[ScheduleEntryOut],
        now_local: datetime,
    ) -> list[TimelineOccurrence]:
        occurrences: list[TimelineOccurrence] = []
        tz = now_local.tzinfo

        for offset in range(7):
            candidate_date = (now_local + timedelta(days=offset)).date()
            weekday_name = DAYS_BY_WEEKDAY[candidate_date.weekday()]
            for entry in entries:
                if not entry.enabled:
                    continue
                active_days = entry.days or list(DAYS_BY_WEEKDAY)
                if weekday_name not in active_days:
                    continue

                parsed_start = _try_parse_hhmm(entry.start_time)
                if parsed_start is None:
                    continue
                sh, sm = parsed_start
                sched_dt = datetime.combine(candidate_date, time(sh, sm), tzinfo=tz)
                end_dt: datetime | None = None
                if entry.end_time:
                    parsed_end = _try_parse_hhmm(entry.end_time)
                    if parsed_end is not None:
                        eh, em = parsed_end
                        end_dt = datetime.combine(candidate_date, time(eh, em), tzinfo=tz)

                # Include if still upcoming (or currently inside an active wet-food window!)
                cutoff = end_dt if end_dt is not None else sched_dt
                if cutoff <= now_local:
                    continue

                occurrences.append(
                    TimelineOccurrence(
                        entry_id=entry.id,
                        device_id=entry.device_id,
                        device_name=entry.device_name,
                        device_model=entry.device_model,
                        feeder_type=entry.feeder_type,
                        provider=entry.provider,
                        label=entry.label,
                        enabled=entry.enabled,
                        scheduled_at=sched_dt,
                        end_at=end_dt,
                        start_time=entry.start_time,
                        end_time=entry.end_time,
                        portions=entry.portions,
                        plate=entry.plate,
                        sync_state=entry.sync_state,
                    )
                )

        occurrences.sort(key=lambda o: (o.scheduled_at, o.device_name))

        # Highlight cross-feeder simultaneous/overlapping windows (within 5 mins or inside wet window)
        for i, occ in enumerate(occurrences):
            occ_start = occ.scheduled_at
            occ_end = occ.end_at or (occ_start + timedelta(minutes=5))
            conflicts: list[str] = []
            for j, other in enumerate(occurrences):
                if i == j or occ.device_id == other.device_id:
                    continue
                other_start = other.scheduled_at
                other_end = other.end_at or (other_start + timedelta(minutes=5))
                if occ_start < other_end and other_start < occ_end:
                    conflicts.append(f"{other.device_name} ({other.label or other.start_time})")
            occ.conflict_with = conflicts

        return occurrences
