"""End-to-end FastAPI integration tests unifying PLAF103 (Lite) and PLAF109 (New)."""

from __future__ import annotations

from typing import Any

import httpx
import pytest
from httpx import ASGITransport
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.api.deps import get_registry
from app.database import Base, build_engine, get_db
from app.main import create_app
from app.providers.base import (
    AuthSessionResult,
    DeviceStatusSnapshot,
    DiscoveredDevice,
    NormalizedScheduleSlot,
    ProviderAdapter,
)
from app.providers.registry import ProviderRegistry
from app.security import SecretVault


class FakeLiteAdapter(ProviderAdapter):
    provider_name = "petlibro_lite"

    def __init__(self, vault: SecretVault) -> None:
        self.vault = vault
        self.master_on = True
        self.fed_portions: list[int] = []
        self.device_slots: list[NormalizedScheduleSlot] = [
            NormalizedScheduleSlot(
                external_slot_id="0",
                label="Slot 1",
                enabled=True,
                start_time="08:00",
                days=["mon", "tue", "wed", "thu", "fri", "sat", "sun"],
                portions=2,
            )
        ]

    async def authenticate(self, **kwargs: Any) -> AuthSessionResult:
        return AuthSessionResult(session_data={"sid": "lite_sid", "ecode": "lite_ecode", "uid": "u1"})

    async def discover_devices(self, **kwargs: Any) -> tuple[list[DiscoveredDevice], dict[str, Any]]:
        return (
            [
                DiscoveredDevice(
                    external_id="tuya_plaf103_01",
                    model="PLAF103",
                    name="Granary Dry Feeder",
                    feeder_type="dry",
                    online=True,
                    connection_meta={
                        "host": kwargs.get("manual_ip") or "192.168.1.50",
                        "protocol": "3.4",
                        "encrypted_local_key": self.vault.encrypt_str("supersecretlocalkey"),
                    },
                )
            ],
            {"sid": "lite_sid", "ecode": "lite_ecode", "uid": "u1"},
        )

    async def get_status(self, **kwargs: Any) -> DeviceStatusSnapshot:
        return DeviceStatusSnapshot(
            online=True,
            state={
                "master_on": self.master_on,
                "device_state": "standby",
                "food_level": "full",
                "warning": "ok",
                "portions_today": sum(self.fed_portions),
                "feeding_plan_active": any(s.enabled for s in self.device_slots),
            },
        )

    async def get_raw_dps(self, **kwargs: Any) -> dict[str, Any]:
        return {"101": self.master_on, "231": "7f08000201", "241": "full"}

    async def read_schedules(
        self, **kwargs: Any
    ) -> tuple[list[NormalizedScheduleSlot], dict[str, Any], dict[str, Any]]:
        return list(self.device_slots), dict(kwargs["connection_meta"]), dict(kwargs["session_data"])

    async def sync_schedules(
        self, **kwargs: Any
    ) -> tuple[list[NormalizedScheduleSlot], dict[str, Any], dict[str, Any]]:
        slots: list[NormalizedScheduleSlot] = kwargs["slots"]
        self.device_slots = [
            NormalizedScheduleSlot(
                external_slot_id=str(i),
                label=s.label,
                enabled=s.enabled,
                start_time=s.start_time,
                days=list(s.days),
                portions=s.portions,
            )
            for i, s in enumerate(slots)
        ]
        return list(self.device_slots), dict(kwargs["connection_meta"]), dict(kwargs["session_data"])

    async def manual_feed(self, **kwargs: Any) -> dict[str, Any]:
        self.fed_portions.append(int(kwargs.get("portions") or 1))
        return dict(kwargs["session_data"])

    async def stop_feed(self, **kwargs: Any) -> dict[str, Any]:
        raise AssertionError("Not called on dry feeder")

    async def set_master_switch(self, *, external_id: str, enabled: bool, connection_meta: dict[str, Any]) -> None:
        self.master_on = enabled


class FakeNewAdapter(ProviderAdapter):
    provider_name = "petlibro_new"

    def __init__(self) -> None:
        self.plate_position = 1
        self.manual_feed_active = False
        self.device_slots: list[NormalizedScheduleSlot] = [
            NormalizedScheduleSlot(
                external_slot_id="901",
                label="WetBreakfast",
                enabled=True,
                start_time="08:00",
                end_time="08:45",
                days=["mon", "tue", "wed", "thu", "fri", "sat", "sun"],
                plate=1,
            )
        ]

    async def authenticate(self, **kwargs: Any) -> AuthSessionResult:
        return AuthSessionResult(session_data={"token": "new_tok_xyz"})

    async def discover_devices(self, **kwargs: Any) -> tuple[list[DiscoveredDevice], dict[str, Any]]:
        return (
            [
                DiscoveredDevice(
                    external_id="SN_PLAF109_01",
                    model="PLAF109",
                    name="Polar Wet Feeder",
                    feeder_type="wet",
                    online=True,
                    connection_meta={"feeder_type": "wet", "template_name": "PolarPlan"},
                )
            ],
            {"token": "new_tok_xyz"},
        )

    async def get_status(self, **kwargs: Any) -> DeviceStatusSnapshot:
        return DeviceStatusSnapshot(
            online=True,
            state={
                "online": True,
                "plate_position": self.plate_position,
                "temperature_c": 3.5,
                "temperature_f": 38.3,
                "manual_feed_id": 777 if self.manual_feed_active else None,
                "manual_feed_active": self.manual_feed_active,
                "feeding_plan_active": any(s.enabled for s in self.device_slots),
            },
        )

    async def read_schedules(
        self, **kwargs: Any
    ) -> tuple[list[NormalizedScheduleSlot], dict[str, Any], dict[str, Any]]:
        return list(self.device_slots), dict(kwargs["connection_meta"]), dict(kwargs["session_data"])

    async def sync_schedules(
        self, **kwargs: Any
    ) -> tuple[list[NormalizedScheduleSlot], dict[str, Any], dict[str, Any]]:
        slots: list[NormalizedScheduleSlot] = kwargs["slots"]
        synced: list[NormalizedScheduleSlot] = []
        for s in slots:
            ext_id = f"90{s.plate}" if s.enabled else s.external_slot_id
            synced.append(
                NormalizedScheduleSlot(
                    external_slot_id=ext_id,
                    label=s.label,
                    enabled=s.enabled,
                    start_time=s.start_time,
                    end_time=s.end_time,
                    days=list(s.days),
                    plate=s.plate,
                )
            )
        self.device_slots = [s for s in synced if s.enabled]
        return synced, dict(kwargs["connection_meta"]), dict(kwargs["session_data"])

    async def manual_feed(self, **kwargs: Any) -> dict[str, Any]:
        self.manual_feed_active = True
        self.plate_position = int(kwargs.get("plate") or 1)
        return dict(kwargs["session_data"])

    async def stop_feed(self, **kwargs: Any) -> dict[str, Any]:
        self.manual_feed_active = False
        return dict(kwargs["session_data"])

    async def rotate_plate(self, **kwargs: Any) -> dict[str, Any]:
        target = kwargs.get("target_plate")
        self.plate_position = int(target) if target else (self.plate_position % 3) + 1
        return dict(kwargs["session_data"])


@pytest.fixture
async def api_env(tmp_path):
    db_file = (tmp_path / "test.db").as_posix()
    test_engine = build_engine(f"sqlite+aiosqlite:///{db_file}")
    async with test_engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    TestSession = async_sessionmaker(bind=test_engine, class_=AsyncSession, expire_on_commit=False)
    vault = SecretVault()
    lite = FakeLiteAdapter(vault)
    new = FakeNewAdapter()
    reg = ProviderRegistry(lite_adapter=lite, new_adapter=new)

    app = create_app()
    app.state.poller = None

    async def _override_db():
        async with TestSession() as s:
            yield s

    app.dependency_overrides[get_db] = _override_db
    app.dependency_overrides[get_registry] = lambda: reg

    async with httpx.AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        yield client, lite, new

    await test_engine.dispose()


async def test_health_and_spa_serving(api_env) -> None:
    client, _, _ = api_env
    res = await client.get("/api/health")
    assert res.status_code == 200
    assert res.json() == {"status": "ok"}

    spa = await client.get("/")
    assert spa.status_code == 200
    assert "PetLibro Uni" in spa.text


async def test_full_parent_profile_dual_accounts_and_unified_schedule_flow(api_env) -> None:
    client, lite, new = api_env

    # 1. Create Parent Profile
    resp = await client.post(
        "/api/profiles",
        json={"name": "Mochi & Yuzu Household", "timezone": "America/Los_Angeles"},
    )
    assert resp.status_code == 201
    profile = resp.json()
    pid = profile["id"]

    # 2. Link both PetLibro Lite and PetLibro New accounts (auto-discovers + pulls existing schedules)
    r_lite = await client.post(
        f"/api/profiles/{pid}/accounts",
        json={"provider": "petlibro_lite", "email": "lite@cat.io", "password": "pw1"},
    )
    assert r_lite.status_code == 201
    assert r_lite.json()["device_count"] == 1

    r_new = await client.post(
        f"/api/profiles/{pid}/accounts",
        json={"provider": "petlibro_new", "email": "new@cat.io", "password": "pw2"},
    )
    assert r_new.status_code == 201
    assert r_new.json()["device_count"] == 1

    # 3. Inspect discovered devices & verify localKey secret is sanitized
    devs_resp = await client.get(f"/api/profiles/{pid}/devices")
    assert devs_resp.status_code == 200
    devs = devs_resp.json()
    assert len(devs) == 2
    dry_dev = next(d for d in devs if d["feeder_type"] == "dry")
    wet_dev = next(d for d in devs if d["feeder_type"] == "wet")
    assert "encrypted_local_key" not in dry_dev["connection_meta"]
    assert dry_dev["connection_meta"]["has_local_key"] is True

    # 4. Verify pulled schedules appear in unified view AND detect cross-feeder overlap at 08:00
    sched_resp = await client.get(f"/api/profiles/{pid}/schedules")
    assert sched_resp.status_code == 200
    overview = sched_resp.json()
    assert len(overview["entries"]) == 2
    assert overview["next_feed"] is not None
    # Both dry 08:00 and wet 08:00-08:45 occur at 08:00 -> conflict_with populated!
    assert len(overview["upcoming"][0]["conflict_with"]) >= 1

    # 5. Validate feeder-specific constraints
    bad_wet_dup_plate = await client.post(
        f"/api/profiles/{pid}/schedules",
        json={
            "device_id": wet_dev["id"],
            "label": "DuplicatePlate1",
            "enabled": True,
            "start_time": "12:00",
            "end_time": "12:30",
            "plate": 1,
        },
    )
    assert bad_wet_dup_plate.status_code == 422

    bad_wet_overlap = await client.post(
        f"/api/profiles/{pid}/schedules",
        json={
            "device_id": wet_dev["id"],
            "label": "OverlappingPlate2",
            "enabled": True,
            "start_time": "08:30",
            "end_time": "09:00",
            "plate": 2,
        },
    )
    assert bad_wet_overlap.status_code == 422

    # 6. Add valid wet dinner on Plate 2 & dry evening snack on PLAF103
    ok_wet = await client.post(
        f"/api/profiles/{pid}/schedules",
        json={
            "device_id": wet_dev["id"],
            "label": "Wet Dinner",
            "enabled": True,
            "start_time": "18:00",
            "end_time": "18:45",
            "plate": 2,
        },
    )
    assert ok_wet.status_code == 201
    assert ok_wet.json()["sync_state"] == "synced"
    assert len(new.device_slots) == 2

    ok_dry = await client.post(
        f"/api/profiles/{pid}/schedules",
        json={
            "device_id": dry_dev["id"],
            "label": "Evening Crunch",
            "enabled": True,
            "start_time": "21:30",
            "days": ["mon", "wed", "fri"],
            "portions": 3,
        },
    )
    assert ok_dry.status_code == 201
    dry_entry_id = ok_dry.json()["id"]
    assert len(lite.device_slots) == 2

    # 7. Reassign meal from dry feeder (PLAF103) to wet feeder (PLAF109) Plate 3!
    reassigned = await client.patch(
        f"/api/schedules/{dry_entry_id}",
        json={
            "device_id": wet_dev["id"],
            "label": "Late Wet Supper",
            "start_time": "22:00",
            "end_time": "22:40",
            "plate": 3,
        },
    )
    assert reassigned.status_code == 200
    assert reassigned.json()["feeder_type"] == "wet"
    assert len(lite.device_slots) == 1  # Removed from PLAF103!
    assert len(new.device_slots) == 3  # Synced to PLAF109!

    # 8. Test manual feed, stop feed, rotate plate, master switch, and raw DP inspector
    r_feed_dry = await client.post(f"/api/devices/{dry_dev['id']}/feed", json={"portions": 4})
    assert r_feed_dry.status_code == 200
    assert lite.fed_portions == [4]

    r_master = await client.post(
        f"/api/devices/{dry_dev['id']}/master-switch",
        json={"enabled": False},
    )
    assert r_master.status_code == 200
    assert lite.master_on is False

    r_dps = await client.get(f"/api/devices/{dry_dev['id']}/raw-dps")
    assert r_dps.status_code == 200
    assert r_dps.json()["raw_dps"]["241"] == "full"

    r_feed_wet = await client.post(f"/api/devices/{wet_dev['id']}/feed", json={"plate": 2})
    assert r_feed_wet.status_code == 200
    assert new.manual_feed_active is True

    r_stop_wet = await client.post(f"/api/devices/{wet_dev['id']}/stop-feed")
    assert r_stop_wet.status_code == 200
    assert new.manual_feed_active is False

    r_rot = await client.post(f"/api/devices/{wet_dev['id']}/rotate-plate", json={"target_plate": 3})
    assert r_rot.status_code == 200
    assert new.plate_position == 3

    # 9. Test updating device LAN IP + custom DP map override & account test endpoint
    r_patch_dev = await client.patch(
        f"/api/devices/{dry_dev['id']}",
        json={"name": "Kitchen Granary PLAF103", "host": "192.168.1.77", "dp_map": {"food_level": 242}},
    )
    assert r_patch_dev.status_code == 200
    assert r_patch_dev.json()["name"] == "Kitchen Granary PLAF103"
    assert r_patch_dev.json()["connection_meta"]["host"] == "192.168.1.77"
    assert r_patch_dev.json()["connection_meta"]["dp_map"]["food_level"] == 242

    acc_id = r_lite.json()["id"]
    r_test_acc = await client.post(f"/api/accounts/{acc_id}/test")
    assert r_test_acc.status_code == 200
    assert r_test_acc.json()["ok"] is True

    # 10. Delete schedule entry & verify push removes slot on device
    r_del = await client.delete(f"/api/schedules/{dry_entry_id}")
    assert r_del.status_code == 204
    assert len(new.device_slots) == 2

