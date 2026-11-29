"""Unit tests for PetLibro New REST client (auto re-login on 1009) and PLAF109 Polar adapter."""

from __future__ import annotations

import json
from typing import Any

import httpx

from app.providers.base import NormalizedScheduleSlot
from app.providers.petlibro_new.adapter import PetLibroNewAdapter


async def test_petlibro_new_auto_relogin_and_polar_schedule_and_controls() -> None:
    state: dict[str, Any] = {
        "login_calls": 0,
        "expired_once": False,
        "plate_position": 1,
        "rotate_calls": 0,
        "manual_feed_plate": None,
        "stopped_feed_id": None,
        "reposition_payload": None,
        "wet_plan": {
            "templateName": "PolarSchedule",
            "manualFeedId": 555,
            "plan": [
                {
                    "id": 101,
                    "plate": 1,
                    "label": "Breakfast",
                    "executionStartTime": "07:30",
                    "executionEndTime": "08:15",
                }
            ],
        },
    }

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        body = json.loads(request.content.decode("utf-8")) if request.content else {}
        token = request.headers.get("token")

        if path == "/member/auth/login":
            state["login_calls"] += 1
            return httpx.Response(
                200,
                json={"code": 0, "msg": None, "data": {"token": f"tok_{state['login_calls']}"}},
            )

        # Simulate token expiry (code 1009) on first authenticated call with stale token
        if token == "stale_token" and not state["expired_once"]:
            state["expired_once"] = True
            return httpx.Response(200, json={"code": 1009, "msg": "NOT_YET_LOGIN", "data": None})

        assert token and token.startswith("tok_")

        if path == "/device/device/list":
            return httpx.Response(
                200,
                json={
                    "code": 0,
                    "data": [
                        {
                            "deviceSn": "PLAF109SN001",
                            "productName": "Polar Wet Food Feeder",
                            "productIdentifier": "PLAF109",
                            "name": "Polar Wet Feeder",
                            "online": True,
                        },
                        {
                            "deviceSn": "PLWF105SN999",
                            "productName": "Dockstream Smart Fountain",
                            "productIdentifier": "PLWF105",
                            "name": "Water Fountain",
                            "online": True,
                        },
                    ],
                },
            )
        if path == "/device/device/baseInfo":
            return httpx.Response(
                200,
                json={"code": 0, "data": {"online": True, "batteryState": "normal", "electricQuantity": 95}},
            )
        if path == "/device/device/realInfo":
            return httpx.Response(
                200,
                json={
                    "code": 0,
                    "data": {
                        "online": True,
                        "platePosition": state["plate_position"],
                        "temperature": 4.0,  # 39.2 F
                        "barnDoorError": False,
                        "wifiSsid": "CatNet",
                    },
                },
            )
        if path == "/device/setting/getAttributeSetting":
            return httpx.Response(200, json={"code": 0, "data": {"enableSleepMode": False}})
        if path == "/device/feedingPlan/todayNew":
            return httpx.Response(200, json={"code": 0, "data": {"allSkipped": False}})
        if path == "/device/wetFeedingPlan/wetListV3":
            return httpx.Response(200, json={"code": 0, "data": state["wet_plan"]})
        if path == "/device/wetFeedingPlan/reposition":
            state["reposition_payload"] = body
            state["wet_plan"]["plan"] = [
                {**item, "id": item.get("id") or (200 + item["plate"])}
                for item in body["plan"]
            ]
            return httpx.Response(200, json={"code": 0, "data": True})
        if path == "/device/wetFeedingPlan/manualFeedNow":
            state["manual_feed_plate"] = body["plate"]
            return httpx.Response(200, json={"code": 0, "data": True})
        if path == "/device/wetFeedingPlan/stopFeedNow":
            state["stopped_feed_id"] = body["feedId"]
            return httpx.Response(200, json={"code": 0, "data": True})
        if path == "/device/wetFeedingPlan/platePositionChange":
            state["rotate_calls"] += 1
            state["plate_position"] = (state["plate_position"] % 3) + 1
            return httpx.Response(200, json={"code": 0, "data": state["plate_position"]})

        raise AssertionError(f"Unhandled path: {path}")

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        adapter = PetLibroNewAdapter(http_client=http, rotate_cooldown_sec=0.0)

        # Discovery should auto-recover from stale_token (1009) and filter out fountains
        devs, sess = await adapter.discover_devices(
            email="new@example.com",
            password="secret",
            region_or_country="US",
            timezone="America/Los_Angeles",
            session_data={"token": "stale_token"},
        )
        assert state["login_calls"] == 1
        assert sess["token"] == "tok_1"
        assert len(devs) == 1
        assert devs[0].external_id == "PLAF109SN001"
        assert devs[0].feeder_type == "wet"

        # Status snapshot checks temperature conversion & active manualFeedId
        snap = await adapter.get_status(
            external_id="PLAF109SN001",
            connection_meta=devs[0].connection_meta,
            email="new@example.com",
            password="secret",
            region_or_country="US",
            timezone="America/Los_Angeles",
            session_data=sess,
        )
        assert snap.state["temperature_f"] == 39.2
        assert snap.state["plate_position"] == 1
        assert snap.state["manual_feed_active"] is True

        # Sync schedule with 2 enabled plates and 1 disabled plate -> only enabled sent to reposition
        desired = [
            NormalizedScheduleSlot(
                external_slot_id="101",
                label="Breakfast",
                enabled=True,
                start_time="07:30",
                end_time="08:15",
                plate=1,
            ),
            NormalizedScheduleSlot(
                external_slot_id=None,
                label="Dinner",
                enabled=True,
                start_time="18:00",
                end_time="19:00",
                plate=2,
            ),
            NormalizedScheduleSlot(
                external_slot_id=None,
                label="LateSnack",
                enabled=False,
                start_time="22:00",
                end_time="22:30",
                plate=3,
            ),
        ]
        synced, updated_conn, _ = await adapter.sync_schedules(
            external_id="PLAF109SN001",
            slots=desired,
            connection_meta=devs[0].connection_meta,
            email="new@example.com",
            password="secret",
            region_or_country="US",
            timezone="America/Los_Angeles",
            session_data=sess,
        )
        assert updated_conn["template_name"] == "PolarSchedule"
        assert len(state["reposition_payload"]["plan"]) == 2
        assert state["reposition_payload"]["plan"][1]["plate"] == 2
        assert synced[1].external_slot_id == "202"

        # Rotate from plate 1 -> target plate 3 requires 2 steps
        await adapter.rotate_plate(
            external_id="PLAF109SN001",
            target_plate=3,
            last_state=snap.state,
            email="new@example.com",
            password="secret",
            region_or_country="US",
            timezone="America/Los_Angeles",
            session_data=sess,
        )
        assert state["rotate_calls"] == 2
        assert state["plate_position"] == 3

        # Manual feed & stop feed
        await adapter.manual_feed(
            external_id="PLAF109SN001",
            portions=None,
            plate=2,
            connection_meta=devs[0].connection_meta,
            email="new@example.com",
            password="secret",
            region_or_country="US",
            timezone="America/Los_Angeles",
            session_data=sess,
        )
        assert state["manual_feed_plate"] == 2

        await adapter.stop_feed(
            external_id="PLAF109SN001",
            last_state=snap.state,
            connection_meta=devs[0].connection_meta,
            email="new@example.com",
            password="secret",
            region_or_country="US",
            timezone="America/Los_Angeles",
            session_data=sess,
        )
        assert state["stopped_feed_id"] == 555


async def test_polar_wetlistv3_dated_timestamps_and_reposition_format() -> None:
    """Verify live PLAF109 `YYYY-MM-DD HH:MM` executionStartTime/EndTime parsing & sync."""
    captured_reposition: dict[str, Any] = {}
    live_wet_plan = {
        "templateName": "MEAL SCHEDULE 1",
        "groupId": "8841bfca008d4ff38707c52b9fc47723",
        "baseTime": 1795982631622,
        "allCancelState": False,
        "manualFeedId": None,
        "platePosition": 3,
        "plan": [
            {
                "id": 56879860,
                "executionTime": "16:30",
                "executionDay": "2026-11-29",
                "plate": 1,
                "label": "",
                "cancelState": False,
                "executionStartTime": "2026-11-29 16:30",
                "executionEndTime": "2026-11-29 17:30",
                "feedingDuration": 60,
            },
            {
                "id": 56879861,
                "executionTime": "16:30",
                "executionDay": "2026-11-30",
                "plate": 2,
                "label": "",
                "cancelState": False,
                "executionStartTime": "2026-11-30 16:30",
                "executionEndTime": "2026-11-30 17:31",
                "feedingDuration": 61,
            },
        ],
    }

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        body = json.loads(request.content.decode("utf-8")) if request.content else {}
        if path == "/device/wetFeedingPlan/wetListV3":
            return httpx.Response(200, json={"code": 0, "data": live_wet_plan})
        if path == "/device/wetFeedingPlan/reposition":
            captured_reposition.update(body)
            return httpx.Response(200, json={"code": 0, "data": True})
        raise AssertionError(f"Unexpected path: {path}")

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        adapter = PetLibroNewAdapter(http_client=http)
        slots, conn, _ = await adapter.read_schedules(
            external_id="AF050431000D6502574375",
            connection_meta={"feeder_type": "wet"},
            email="u@example.com",
            password="pw",
            region_or_country="US",
            timezone="America/Los_Angeles",
            session_data={"token": "valid_tok"},
        )

        assert len(slots) == 2
        assert slots[0].start_time == "16:30"
        assert slots[0].end_time == "17:30"
        assert slots[0].days == ["sun"]
        assert slots[1].start_time == "16:30"
        assert slots[1].end_time == "17:31"
        assert slots[1].days == ["mon"]

        synced, _, _ = await adapter.sync_schedules(
            external_id="AF050431000D6502574375",
            slots=slots,
            connection_meta=conn,
            email="u@example.com",
            password="pw",
            region_or_country="US",
            timezone="America/Los_Angeles",
            session_data={"token": "valid_tok"},
        )
        assert len(synced) == 2
        assert captured_reposition["plan"][0]["executionStartTime"] == "2026-11-29 16:30"
        assert captured_reposition["plan"][0]["executionEndTime"] == "2026-11-29 17:30"
        assert captured_reposition["plan"][0]["feedingDuration"] == 60
        assert captured_reposition["plan"][1]["executionStartTime"] == "2026-11-30 16:30"
        assert captured_reposition["plan"][1]["executionEndTime"] == "2026-11-30 17:31"

