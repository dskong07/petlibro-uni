"""Account linking, feeder discovery, telemetry refresh, and manual device actions."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from ..models import FeederDevice, LinkedAccount, ParentProfile
from ..providers.base import ProviderAuthError, ProviderError
from ..providers.petlibro_lite.adapter import DEFAULT_DP_MAP, PetLibroLiteAdapter
from ..providers.petlibro_new.adapter import PetLibroNewAdapter
from ..providers.registry import ProviderRegistry
from ..schemas import DeviceOut, DeviceUpdate, LinkedAccountCreate, LinkedAccountOut
from ..security import SecretVault, vault as default_vault


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def sanitize_connection_meta(meta: dict[str, Any]) -> dict[str, Any]:
    """Strip encrypted secrets before returning connection metadata to API clients."""
    clean = {k: v for k, v in meta.items() if k not in ("encrypted_local_key", "local_key")}
    clean["has_local_key"] = bool(meta.get("encrypted_local_key") or meta.get("local_key"))
    return clean


def serialize_device(device: FeederDevice) -> DeviceOut:
    return DeviceOut(
        id=device.id,
        profile_id=device.profile_id,
        linked_account_id=device.linked_account_id,
        provider=device.provider,  # type: ignore[arg-type]
        external_id=device.external_id,
        model=device.model,
        name=device.name,
        feeder_type=device.feeder_type,  # type: ignore[arg-type]
        online=device.online,
        last_seen_at=device.last_seen_at,
        created_at=device.created_at,
        connection_meta=sanitize_connection_meta(device.get_connection_meta()),
        last_state=device.get_last_state(),
    )


async def serialize_account(db: AsyncSession, account: LinkedAccount) -> LinkedAccountOut:
    count_stmt = select(func.count(FeederDevice.id)).where(
        FeederDevice.linked_account_id == account.id
    )
    count = (await db.execute(count_stmt)).scalar_one()
    return LinkedAccountOut(
        id=account.id,
        profile_id=account.profile_id,
        provider=account.provider,  # type: ignore[arg-type]
        email=account.email,
        region_or_country=account.region_or_country,
        status=account.status,
        last_error=account.last_error,
        last_synced_at=account.last_synced_at,
        created_at=account.created_at,
        device_count=int(count or 0),
    )


class DeviceService:
    """Coordinates account authentication, discovery, status refresh, and manual controls."""

    def __init__(
        self,
        registry: ProviderRegistry,
        secret_vault: SecretVault | None = None,
    ) -> None:
        self.registry = registry
        self.vault = secret_vault or default_vault

    def _unpack_account_credentials(
        self,
        account: LinkedAccount,
    ) -> tuple[str, dict[str, Any]]:
        password = self.vault.decrypt_str(account.encrypted_password)
        session_data = self.vault.decrypt_json(account.encrypted_session_json)
        return password, session_data

    async def get_profile_or_404(self, db: AsyncSession, profile_id: str) -> ParentProfile:
        profile = await db.get(ParentProfile, profile_id)
        if profile is None:
            raise HTTPException(status_code=404, detail=f"Profile {profile_id} not found.")
        return profile

    async def get_account_or_404(self, db: AsyncSession, account_id: str) -> LinkedAccount:
        account = await db.get(LinkedAccount, account_id)
        if account is None:
            raise HTTPException(status_code=404, detail=f"Linked account {account_id} not found.")
        return account

    async def get_device_or_404(self, db: AsyncSession, device_id: str) -> FeederDevice:
        device = await db.get(FeederDevice, device_id)
        if device is None:
            raise HTTPException(status_code=404, detail=f"Feeder device {device_id} not found.")
        return device

    async def link_account(
        self,
        db: AsyncSession,
        profile_id: str,
        payload: LinkedAccountCreate,
    ) -> LinkedAccount:
        profile = await self.get_profile_or_404(db, profile_id)
        default_region = "1" if payload.provider == "petlibro_lite" else "US"
        region = (payload.region_or_country or default_region).strip()
        email_clean = payload.email.strip()

        existing_stmt = select(LinkedAccount).where(
            LinkedAccount.profile_id == profile_id,
            LinkedAccount.provider == payload.provider,
            LinkedAccount.email == email_clean,
        )
        existing = (await db.execute(existing_stmt)).scalar_one_or_none()
        if existing is not None:
            account = existing
            account.encrypted_password = self.vault.encrypt_str(payload.password)
            account.region_or_country = region
        else:
            account = LinkedAccount(
                profile_id=profile_id,
                provider=payload.provider,
                email=email_clean,
                encrypted_password=self.vault.encrypt_str(payload.password),
                region_or_country=region,
                status="unverified",
            )
            db.add(account)
            await db.flush()

        adapter = self.registry.get(payload.provider)
        try:
            auth_res = await adapter.authenticate(
                email=email_clean,
                password=payload.password,
                region_or_country=region,
                timezone=profile.timezone,
            )
            account.encrypted_session_json = self.vault.encrypt_json(auth_res.session_data)
            account.status = "connected"
            account.last_error = None
            account.last_synced_at = _utcnow()
        except ProviderError as exc:
            account.status = "error"
            account.last_error = str(exc)
            await db.commit()
            await db.refresh(account)
            raise HTTPException(status_code=400, detail=str(exc)) from exc

        await db.commit()
        await db.refresh(account)

        if payload.auto_discover:
            try:
                await self.discover_devices(
                    db,
                    account.id,
                    manual_ip=payload.manual_ip,
                )
                await db.refresh(account)
            except HTTPException:
                # Account itself authenticated cleanly; keep account saved even if LAN scan needs manual IP
                await db.refresh(account)

        return account

    async def test_account(
        self,
        db: AsyncSession,
        account_id: str,
    ) -> tuple[LinkedAccount, bool, str]:
        account = await self.get_account_or_404(db, account_id)
        profile = await self.get_profile_or_404(db, account.profile_id)
        password, _ = self._unpack_account_credentials(account)
        adapter = self.registry.get(account.provider)

        try:
            auth_res = await adapter.authenticate(
                email=account.email,
                password=password,
                region_or_country=account.region_or_country,
                timezone=profile.timezone,
            )
            account.encrypted_session_json = self.vault.encrypt_json(auth_res.session_data)
            account.status = "connected"
            account.last_error = None
            account.last_synced_at = _utcnow()
            await db.commit()
            await db.refresh(account)
            return account, True, f"Successfully authenticated {account.email} ({account.provider})."
        except ProviderError as exc:
            account.status = "error"
            account.last_error = str(exc)
            await db.commit()
            await db.refresh(account)
            return account, False, str(exc)

    async def discover_devices(
        self,
        db: AsyncSession,
        account_id: str,
        *,
        manual_ip: str | None = None,
    ) -> list[FeederDevice]:
        account = await self.get_account_or_404(db, account_id)
        profile = await self.get_profile_or_404(db, account.profile_id)
        password, session_data = self._unpack_account_credentials(account)
        adapter = self.registry.get(account.provider)

        try:
            found, updated_session = await adapter.discover_devices(
                email=account.email,
                password=password,
                region_or_country=account.region_or_country,
                timezone=profile.timezone,
                session_data=session_data,
                manual_ip=manual_ip,
            )
        except ProviderError as exc:
            account.status = "error"
            account.last_error = str(exc)
            await db.commit()
            raise HTTPException(status_code=400, detail=str(exc)) from exc

        account.encrypted_session_json = self.vault.encrypt_json(updated_session)
        account.status = "connected"
        account.last_error = None
        account.last_synced_at = _utcnow()

        persisted: list[FeederDevice] = []
        for d in found:
            stmt = select(FeederDevice).where(
                FeederDevice.profile_id == account.profile_id,
                FeederDevice.provider == account.provider,
                FeederDevice.external_id == d.external_id,
            )
            existing = (await db.execute(stmt)).scalar_one_or_none()
            if existing is not None:
                prev_meta = existing.get_connection_meta()
                merged_meta = {**prev_meta, **d.connection_meta}
                # Preserve user-customized DP map or LAN IP if new discovery host was blank
                if prev_meta.get("dp_map"):
                    merged_meta["dp_map"] = prev_meta["dp_map"]
                if not merged_meta.get("host") and prev_meta.get("host"):
                    merged_meta["host"] = prev_meta["host"]
                existing.linked_account_id = account.id
                existing.model = d.model or existing.model
                existing.feeder_type = d.feeder_type
                existing.set_connection_meta(merged_meta)
                existing.online = d.online
                if d.online:
                    existing.last_seen_at = _utcnow()
                persisted.append(existing)
            else:
                new_dev = FeederDevice(
                    profile_id=account.profile_id,
                    linked_account_id=account.id,
                    provider=account.provider,
                    external_id=d.external_id,
                    model=d.model,
                    name=d.name,
                    feeder_type=d.feeder_type,
                    online=d.online,
                    last_seen_at=_utcnow() if d.online else None,
                )
                new_dev.set_connection_meta(d.connection_meta)
                new_dev.set_last_state(d.initial_state)
                db.add(new_dev)
                persisted.append(new_dev)

        await db.commit()
        for dev in persisted:
            await db.refresh(dev)
            # Best-effort immediate status refresh so UI gets live telemetry right away
            try:
                await self.refresh_device(db, dev.id)
            except Exception:
                pass
            await db.refresh(dev)

        return persisted

    async def update_device(
        self,
        db: AsyncSession,
        device_id: str,
        payload: DeviceUpdate,
    ) -> FeederDevice:
        device = await self.get_device_or_404(db, device_id)
        if payload.name is not None:
            device.name = payload.name.strip()

        meta = device.get_connection_meta()
        if payload.host is not None:
            meta["host"] = payload.host.strip()
        if payload.protocol is not None:
            meta["protocol"] = payload.protocol.strip()
        if payload.template_name is not None:
            meta["template_name"] = payload.template_name.strip()
        if payload.dp_map is not None:
            base_map = dict(DEFAULT_DP_MAP)
            base_map.update(meta.get("dp_map") or {})
            for k, v in payload.dp_map.items():
                if k in DEFAULT_DP_MAP and isinstance(v, int) and v > 0:
                    base_map[k] = v
            meta["dp_map"] = base_map

        device.set_connection_meta(meta)
        await db.commit()
        await db.refresh(device)
        return device

    async def refresh_device(
        self,
        db: AsyncSession,
        device_id: str,
        *,
        raise_on_error: bool = True,
    ) -> FeederDevice:
        device = await self.get_device_or_404(db, device_id)
        account = await self.get_account_or_404(db, device.linked_account_id)
        profile = await self.get_profile_or_404(db, device.profile_id)
        password, session_data = self._unpack_account_credentials(account)
        adapter = self.registry.get(device.provider)

        try:
            snap = await adapter.get_status(
                external_id=device.external_id,
                connection_meta=device.get_connection_meta(),
                email=account.email,
                password=password,
                region_or_country=account.region_or_country,
                timezone=profile.timezone,
                session_data=session_data,
            )
            device.online = snap.online
            if snap.online:
                device.last_seen_at = _utcnow()
            device.set_last_state(snap.state)
            if snap.updated_connection_meta is not None:
                device.set_connection_meta(snap.updated_connection_meta)
            if snap.updated_session_data is not None:
                account.encrypted_session_json = self.vault.encrypt_json(snap.updated_session_data)
            account.status = "connected"
            account.last_error = None
            await db.commit()
            await db.refresh(device)
            return device
        except ProviderAuthError as exc:
            device.online = False
            account.status = "error"
            account.last_error = str(exc)
            await db.commit()
            if raise_on_error:
                raise HTTPException(status_code=401, detail=str(exc)) from exc
            return device
        except ProviderError as exc:
            device.online = False
            state = device.get_last_state()
            state["last_error"] = str(exc)
            device.set_last_state(state)
            await db.commit()
            if raise_on_error:
                raise HTTPException(status_code=502, detail=str(exc)) from exc
            return device

    async def get_raw_dps(self, db: AsyncSession, device_id: str) -> dict[str, Any]:
        device = await self.get_device_or_404(db, device_id)
        if device.provider != "petlibro_lite":
            raise HTTPException(
                status_code=400,
                detail="Raw Tuya DP inspection is only applicable to PetLibro Lite devices.",
            )
        adapter = self.registry.get("petlibro_lite")
        conn_meta = device.get_connection_meta()
        try:
            if hasattr(adapter, "get_raw_dps"):
                raw_dps = await adapter.get_raw_dps(  # type: ignore[attr-defined]
                    external_id=device.external_id,
                    connection_meta=conn_meta,
                )
            else:
                raw_dps = (device.get_last_state() or {}).get("raw_dps", {})
        except ProviderError as exc:
            raise HTTPException(status_code=502, detail=str(exc)) from exc

        dp_map = PetLibroLiteAdapter.resolve_dp_map(conn_meta, raw_dps)
        return {
            "device_id": device.id,
            "external_id": device.external_id,
            "host": conn_meta.get("host"),
            "dp_map": dp_map,
            "raw_dps": raw_dps,
        }

    async def manual_feed(
        self,
        db: AsyncSession,
        device_id: str,
        *,
        portions: int | None = None,
        plate: int | None = None,
    ) -> tuple[FeederDevice, str]:
        device = await self.get_device_or_404(db, device_id)
        account = await self.get_account_or_404(db, device.linked_account_id)
        profile = await self.get_profile_or_404(db, device.profile_id)
        password, session_data = self._unpack_account_credentials(account)
        adapter = self.registry.get(device.provider)

        effective_plate = plate
        if device.feeder_type == "wet" and effective_plate is None:
            effective_plate = int(device.get_last_state().get("plate_position") or 1)

        try:
            updated_sess = await adapter.manual_feed(
                external_id=device.external_id,
                portions=portions,
                plate=effective_plate,
                connection_meta=device.get_connection_meta(),
                email=account.email,
                password=password,
                region_or_country=account.region_or_country,
                timezone=profile.timezone,
                session_data=session_data,
            )
            account.encrypted_session_json = self.vault.encrypt_json(updated_sess)
            await db.commit()
        except ProviderError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

        await self.refresh_device(db, device.id, raise_on_error=False)
        await db.refresh(device)
        if device.feeder_type == "wet":
            msg = f"Opened lid on {device.name} (Plate {effective_plate})."
        else:
            msg = f"Dispensed {portions or 1} portion(s) on {device.name}."
        return device, msg

    async def stop_feed(
        self,
        db: AsyncSession,
        device_id: str,
    ) -> tuple[FeederDevice, str]:
        device = await self.get_device_or_404(db, device_id)
        account = await self.get_account_or_404(db, device.linked_account_id)
        profile = await self.get_profile_or_404(db, device.profile_id)
        password, session_data = self._unpack_account_credentials(account)
        adapter = self.registry.get(device.provider)

        try:
            updated_sess = await adapter.stop_feed(
                external_id=device.external_id,
                last_state=device.get_last_state(),
                connection_meta=device.get_connection_meta(),
                email=account.email,
                password=password,
                region_or_country=account.region_or_country,
                timezone=profile.timezone,
                session_data=session_data,
            )
            account.encrypted_session_json = self.vault.encrypt_json(updated_sess)
            await db.commit()
        except ProviderError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

        await self.refresh_device(db, device.id, raise_on_error=False)
        await db.refresh(device)
        return device, f"Closed feeding lid on {device.name}."

    async def rotate_plate(
        self,
        db: AsyncSession,
        device_id: str,
        *,
        target_plate: int | None = None,
    ) -> tuple[FeederDevice, str]:
        device = await self.get_device_or_404(db, device_id)
        if device.provider != "petlibro_new" or device.feeder_type != "wet":
            raise HTTPException(
                status_code=400,
                detail="Bowl rotation is only supported on Polar wet food feeders (PLAF109).",
            )
        account = await self.get_account_or_404(db, device.linked_account_id)
        profile = await self.get_profile_or_404(db, device.profile_id)
        password, session_data = self._unpack_account_credentials(account)
        adapter = self.registry.get("petlibro_new")
        if not hasattr(adapter, "rotate_plate"):
            raise HTTPException(status_code=400, detail="Adapter does not support bowl rotation.")

        try:
            updated_sess = await adapter.rotate_plate(  # type: ignore[attr-defined]
                external_id=device.external_id,
                target_plate=target_plate,
                last_state=device.get_last_state(),
                email=account.email,
                password=password,
                region_or_country=account.region_or_country,
                timezone=profile.timezone,
                session_data=session_data,
            )
            account.encrypted_session_json = self.vault.encrypt_json(updated_sess)
            await db.commit()
        except ProviderError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

        await self.refresh_device(db, device.id, raise_on_error=False)
        await db.refresh(device)
        label = f"to Plate {target_plate}" if target_plate else "one step"
        return device, f"Rotated food bowl {label} on {device.name}."

    async def set_master_switch(
        self,
        db: AsyncSession,
        device_id: str,
        *,
        enabled: bool,
    ) -> tuple[FeederDevice, str]:
        device = await self.get_device_or_404(db, device_id)
        if device.provider != "petlibro_lite":
            raise HTTPException(
                status_code=400,
                detail="Hardware master switch (DP 101) is only supported on PetLibro Lite feeders.",
            )
        adapter = self.registry.get("petlibro_lite")
        if not hasattr(adapter, "set_master_switch"):
            raise HTTPException(status_code=400, detail="Adapter does not support master switch.")
        try:
            await adapter.set_master_switch(  # type: ignore[attr-defined]
                external_id=device.external_id,
                enabled=enabled,
                connection_meta=device.get_connection_meta(),
            )
        except ProviderError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

        await self.refresh_device(db, device.id, raise_on_error=False)
        await db.refresh(device)
        state_str = "ON" if enabled else "OFF"
        return device, f"Turned master switch {state_str} for {device.name}."
