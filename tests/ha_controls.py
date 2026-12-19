"""Exercise the HA controls and REST client with a fake KEBA HTTP session."""

import asyncio
import tempfile
from pathlib import Path
from unittest.mock import patch

from homeassistant import bootstrap, config_entries, loader
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.util import dt as dt_util


class Reply:
    status = 200

    def __init__(self, data=None, status=200):
        self.data = data
        self.status = status

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        pass

    async def json(self, **kwargs):
        return self.data


class Wallbox:
    sessions_fail = False
    plugged = True
    session_active = True
    history_requests = 0
    commands = []
    current = 16000
    phase = "L1_L2_L3"
    idle = True
    active_session_id = 8
    status_read_error = None
    config_read_error = None
    omit_meter_values = False
    current_write_error = None
    phase_currents = []
    refresh_tokens = 0
    refresh_error = False
    login_error = False
    native_pv = False
    locked = False
    brightness = 50

    def __init__(self):
        self.logins = 0
        self.reads = []
        self.current_write_attempts = 0
        self.session_start_ms = (
            int(dt_util.now().replace(day=1, hour=0, minute=0, second=0, microsecond=0).timestamp())
            * 1_000
        )

    def snapshot(self):
        meter = {"temperature": 2230, "lines": self.phase_currents, "currentOffered": 16000}
        if not self.omit_meter_values:
            meter["totalActivePower"] = 0 if self.idle else 3800000
            meter["meterValue"] = 96_980_000
        return {
            "serialNumber": "123",
            "phaseUsed": self.phase,
            "state": "IDLE" if self.idle else ("CHARGING" if self.current else "SUSPENDED"),
            "vehiclePlugged": self.plugged,
            "x2active": True,
            "permanentlyLocked": self.locked,
            "sessionActive": self.session_active,
            "firmwareVersion": "1.4.4",
            "meter": meter,
        }

    def get(self, url, **kwargs):
        self.reads.append(url)
        if url.endswith("/v2/rfids"):
            return Reply({"tokens": [{"id": "1234A2D8", "name": "DKV | ID.7"}]})
        if url.endswith("/v2/sessions"):
            self.history_requests += 1
            assert kwargs["params"]["filters"] == "SOCKET_SERIAL_NUMBER=123"
            if self.sessions_fail:
                result = Reply()
                result.status = 403
                return result
            return Reply(
                {
                    "sessions": [
                        {
                            "id": self.active_session_id,
                            "wallboxSerialNumber": "123",
                            "status": "PWM_CHARGING",
                            "startDate": self.session_start_ms + 14400000,
                            "duration": 120000,
                            "energyConsumedInKwh": 0.3,
                        },
                        {
                            "id": 7,
                            "wallboxSerialNumber": "123",
                            "status": "CLOSED",
                            "startDate": self.session_start_ms + 1,
                            "endDate": self.session_start_ms + 14400000,
                            "startingMeterValue": 10000000,
                            "endingMeterValue": 40000000,
                            "tokenId": "1234A2D8",
                            "terminationReason": "test",
                        },
                        {
                            "id": 6,
                            "wallboxSerialNumber": "123",
                            "status": "CLOSED",
                            "startDate": self.session_start_ms,
                            "duration": 3600000,
                            "energyConsumed": 4000000,
                            "tokenId": "123456789B2F",
                        },
                        {"id": 99, "wallboxSerialNumber": "other", "status": "CLOSED"},
                    ]
                }
            )
        if url.endswith("/wallboxes"):
            if self.status_read_error:
                status = self.status_read_error
                self.status_read_error = None
                return Reply(status=status)
            return Reply({"wallboxes": [self.snapshot()]})
        if url.endswith("/wallboxes/123"):
            return Reply(self.snapshot())
        if url.endswith("/lmgmt"):
            if self.config_read_error:
                return Reply(status=self.config_read_error)
            return Reply(
                {
                    "configs": [
                        {"key": "max_available_current", "value": str(self.current)},
                        {"key": "pv_enable", "value": self.native_pv},
                    ]
                }
            )
        if url.endswith("/hmi"):
            return Reply({"configs": [{"key": "hmi_light_intensity", "value": self.brightness}]})
        if url.endswith("/pvstatus"):
            return Reply({"pvStatus": "TEST"})
        raise AssertionError(url)

    def put(self, url, *, json, **kwargs):
        if url.endswith("/hmi"):
            self.brightness = json["configs"][0]["value"]
            return Reply()
        assert url.endswith("/lmgmt")
        if json["configs"][0]["key"] == "pv_enable":
            self.native_pv = json["configs"][0]["value"]
            return Reply()
        self.current_write_attempts += 1
        if self.current_write_error == "timeout":
            raise TimeoutError
        if self.current_write_error:
            return Reply({"acceptStatus": self.current_write_error})
        self.current = int(json["configs"][0]["value"])
        self.commands.append(("current", self.current))
        return Reply()

    def post(self, url, **kwargs):
        if url.endswith("/jwt/login"):
            self.logins += 1
            if self.login_error:
                return Reply(status=401)
            return Reply({"accessToken": f"fake-{self.logins}", "refreshToken": "refresh"})
        if url.endswith("/jwt/refresh"):
            self.refresh_tokens += 1
            assert kwargs["headers"]["Authorization"] == "Bearer refresh"
            if self.refresh_error:
                return Reply(status=401)
            return Reply({"accessToken": f"refreshed-{self.refresh_tokens}"})
        if url.endswith("/permanently-lock"):
            self.locked = True
            return Reply()
        if url.endswith("/unlock"):
            self.commands.append(("unlock", None))
            return Reply()
        if url.endswith("/boost"):
            self.commands.append(("boost", kwargs["json"]["duration"]))
            return Reply()
        if url.endswith("/stop-charging"):
            self.commands.append(("stop", None))
            self.session_active = False
            self.idle = True
            return Reply()
        if url.endswith("/start-charging"):
            self.commands.append(("start", kwargs["params"]))
            return Reply()
        if "/phase-toggle?numberOfPhases=" in url:
            self.phase = "L1" if url.endswith("=1") else "L1_L2_L3"
            self.commands.append(("phase", self.phase))
            return Reply()
        raise AssertionError(url)

    def delete(self, url, **kwargs):
        if url.endswith("/permanently-lock"):
            self.locked = False
            return Reply()
        if url.endswith("/boost"):
            self.commands.append(("boost", 0))
            return Reply()
        raise AssertionError(url)


async def main(folder):
    hass = HomeAssistant(folder)
    loader.async_setup(hass)
    assert (
        await bootstrap.async_from_config_dict(
            {
                "frontend": {},
                "lovelace": {},
                "http": {"server_host": "127.0.0.1", "server_port": 8138},
            },
            hass,
        )
        is hass
    )
    from custom_components import keba_p40
    from custom_components.keba_p40.config_flow import Flow
    from custom_components.keba_p40 import history as history_module
    from homeassistant.components.lovelace.const import LOVELACE_DATA
    from homeassistant.components.frontend import DATA_PANELS
    from homeassistant.helpers import entity_registry as er

    box = Wallbox()
    history_module.SESSION_END_DELAY_SECONDS = 0.01
    keba_p40.PHASE_SWITCH_SETTLE_SECONDS = 0.01
    keba_p40.CURRENT_SETTLE_SECONDS = 0.01

    with (
        patch.object(keba_p40, "async_get_clientsession", return_value=box),
        patch.object(Flow, "_test", return_value=True),
    ):
        result = await hass.config_entries.flow.async_init(
            "keba_p40",
            context={"source": "user"},
            data={"host": "wallbox.test", "username": "test", "password": "test"},
        )
        assert result["type"] is FlowResultType.CREATE_ENTRY, result
        await hass.async_start()
        await hass.async_block_till_done()
        entry = result["result"]
        assert entry.state is config_entries.ConfigEntryState.LOADED, entry.state
        entity = next(
            e.entity_id
            for e in hass.states.async_all("number")
            if "ladeleistungsgrenze" in e.entity_id
        )
        # Reproduce the screenshot on component start: 3 x 16 A, no draw and no saved watt budget.
        assert hass.states.get(entity).state == "11040", hass.states.get(entity)
        assert float(hass.states.get("sensor.wallbox_leistung").state) == 0
        box.idle = False
        from homeassistant.helpers.template import Template

        history_id = "sensor.wallbox_ladehistorie"
        for _ in range(50):
            state = hass.states.get(history_id)
            if state and state.state == "2":
                break
            await asyncio.sleep(0.01)
        assert state.state == "2", state
        first, second = state.attributes["sessions"]
        assert (first["id"], first["energy_kwh"], first["average_kw"], first["card"]) == (
            7,
            30,
            7.5,
            "DKV | ID.7",
        )
        assert second["card"] == "Karte …9B2F"
        assert state.attributes["active_session"]["id"] == 8
        assert hass.states.get("sensor.wallbox_angebotener_ladestrom").state == "16.0"
        assert hass.states.get("sensor.wallbox_firmware").state == "1.4.4"
        path = f"keba-p40-{entry.entry_id.lower()}"
        assert path in hass.data[DATA_PANELS]
        dashboard = hass.data[LOVELACE_DATA].dashboards[path]
        yaml = await dashboard.async_load(False)
        registry = er.async_get(hass)
        # Upgrade: remove both forms of the obsolete start button, never another box.
        from custom_components.keba_p40.migrations import button_unique_ids

        assert hass.states.get("button.laden_starten") is None
        old_id = f"{entry.entry_id}_start_charging"
        assert not registry.async_get_entity_id("button", "keba_p40", old_id)
        legacy = registry.async_get_or_create("button", "keba_p40", "keba_p40_start_charging")
        old = registry.async_get_or_create("button", "keba_p40", old_id, config_entry=entry)
        button_unique_ids.migrate(hass, entry)
        assert not registry.async_get(old.entity_id)
        assert registry.async_get(legacy.entity_id)
        registry.async_remove(legacy.entity_id)
        old = registry.async_get_or_create(
            "button", "keba_p40", "keba_p40_start_charging", config_entry=entry
        )
        button_unique_ids.migrate(hass, entry)
        assert not registry.async_get(old.entity_id)
        renamed = "sensor.vorgarten_keba_p40_wallbox_wallbox_ladehistorie"
        registry.async_update_entity(history_id, new_entity_id=renamed)
        await hass.async_block_till_done()
        rewritten = await dashboard.async_load(False)
        assert renamed in rewritten["views"][1]["cards"][0]["cards"][1]["content"]
        registry.async_update_entity(renamed, new_entity_id=history_id)
        await hass.async_block_till_done()
        assert "sensor.wallbox_ladehistorie" in yaml["views"][1]["cards"][0]["cards"][1]["content"]
        coordinator = hass.data["keba_p40"][entry.entry_id]
        for _ in range(3):
            await coordinator.async_refresh()
        assert box.history_requests == 1, box.history_requests
        box.session_active = False
        await coordinator.async_refresh()
        for _ in range(50):
            if box.history_requests == 2:
                break
            await asyncio.sleep(0.01)
        assert box.history_requests == 2, box.history_requests
        content = yaml["views"][1]["cards"][0]["cards"][1]["content"]
        rendered = Template(content, hass).async_render(parse_result=False)
        assert "DKV / ID.7" in rendered and "30.0 kWh" in rendered and "7.5 kW" in rendered, (
            rendered
        )
        box.sessions_fail = True
        metrics = coordinator.metrics
        from datetime import UTC, datetime

        t = 1765200000
        # A separate curve seeded from three realistic status reads.
        metrics._data["active"] = None
        box_data = {
            "sessionActive": True,
            "phaseUsed": "L1",
            "meter": {
                "meterValue": 10_000_000,
                "totalActivePower": 3_600_000,
                "lines": [{"socketPhase": "L1", "current": 15650}],
            },
        }
        configs = [{"key": "max_available_current", "value": 16000}]
        metrics.observe(box_data, configs, 1, now=t)
        box_data["meter"]["totalActivePower"] = 0
        box_data["meter"]["meterValue"] = 10_030_000
        metrics.observe(box_data, configs, 1, now=t + 30)
        box_data["meter"]["totalActivePower"] = 4_600_000
        metrics.observe(box_data, configs, 1, now=t + 60)
        active_curve = metrics.attributes["active_curve"]
        assert active_curve["observed_energy_kwh"] == 0.03
        assert active_curve["charging_s"] == active_curve["paused_s"] == 30
        assert active_curve["peak_kw"] == 4.6
        metrics.observe({"sessionActive": False}, [], 1, now=t + 90)
        record = {
            "id": 71,
            "start": datetime.fromtimestamp(t, UTC).isoformat(),
            "end": datetime.fromtimestamp(t + 90, UTC).isoformat(),
        }
        assert metrics.match_completed([record])
        assert metrics.attributes["completed_curves"]["71"]["charging_s"] == 60
        await metrics.async_save()
        from custom_components.keba_p40.session_metrics import KebaSessionMetrics

        clone = KebaSessionMetrics(hass, entry.entry_id)
        await clone.async_load()
        assert "71" in clone.attributes["completed_curves"]
        print("Sitzungskennzahlen, Zuordnung der Kurve und Persistenz geprüft.")
        from homeassistant.auth.const import GROUP_ID_USER
        from homeassistant.core import Context
        from homeassistant.exceptions import Unauthorized

        await hass.auth.async_create_user("Testinhaber")
        normal_user = await hass.auth.async_create_user("Normal", group_ids=[GROUP_ID_USER])
        assert not normal_user.is_admin
        try:
            await hass.services.async_call(
                "keba_p40",
                "list_rfid_cards",
                {},
                blocking=True,
                return_response=True,
                context=Context(user_id=normal_user.id),
            )
        except Unauthorized:
            pass
        else:
            raise AssertionError("Raw RFID lookup must be admin-only")

        cards = await hass.services.async_call(
            "keba_p40",
            "list_rfid_cards",
            {},
            blocking=True,
            return_response=True,
        )
        assert {card["code"] for card in cards["cards"]} == {"1234A2D8", "123456789B2F"}, cards
        select_id = "select.rfid_testkarte"
        rfid_button = "button.laden_starten_mit_rfid_test"
        assert hass.states.get(rfid_button).state == "unavailable"
        import voluptuous as vol

        for data in ({}, {"rfid_tag": "   "}):
            try:
                await hass.services.async_call("keba_p40", "start_charging", data, blocking=True)
            except vol.Invalid:
                pass
            else:
                raise AssertionError("Start without RFID must be rejected")
        options = hass.states.get(select_id).attributes["options"]
        assert any("DKV" in label for label in options)
        assert not any("1234A2D8" in label or "123456789B2F" in label for label in options)
        await hass.services.async_call(
            "select",
            "select_option",
            {"entity_id": select_id, "option": next(label for label in options if "DKV" in label)},
            blocking=True,
        )
        assert not any(command[0] == "start" for command in box.commands)
        await hass.services.async_call("button", "press", {"entity_id": rfid_button}, blocking=True)
        assert box.commands[-1] == ("start", {"id": "1234A2D8"}), box.commands
        print(
            "RFID-Liste, Admin-Prüfung, Maskierung und Start mit exakt gewähltem RFID-Code geprüft."
        )
        observed = []
        hass.bus.async_listen(
            "state_changed",
            lambda event: (
                observed.append(event.data["new_state"].state)
                if event.data["entity_id"] == "sensor.wallbox_ladesteuerung"
                and event.data["new_state"] is not None
                else None
            ),
        )
        for watts, phase, current in [
            (2000, "L1", 8500),
            (6900, "L1_L2_L3", 10000),
            (3000, "L1", 13000),
            (0, "L1", 0),
            (1380, "L1", 6000),
        ]:
            await hass.services.async_call(
                "number", "set_value", {"entity_id": entity, "value": watts}, blocking=True
            )
            assert (box.phase, box.current) == (phase, current), watts
            sensor = hass.states.get("sensor.wallbox_phasenauswahl")
            assert sensor.state == ("1-phasig" if phase == "L1" else "3-phasig")
            assert sensor.attributes["phase_used"] == phase
            if watts == 3000:
                assert box.commands[-3:] == [
                    ("current", 6000),
                    ("phase", "L1"),
                    ("current", 13000),
                ], box.commands
        await hass.services.async_call(
            "button", "press", {"entity_id": "button.laden_pausieren"}, blocking=True
        )
        assert box.current == 0
        assert hass.states.get(entity).state == "0"
        assert hass.states.get("sensor.wallbox_ladesteuerung").state == "Laden pausiert"
        await hass.async_block_till_done()
        assert {
            "Strom abgesenkt – Phasenwechsel folgt",
            "Schaltet auf 1 Phase um",
            "Schaltet auf 3 Phasen um",
            "Zielstrom gesetzt",
            "Ladepause angefordert",
        }.issubset(observed), observed
        await hass.services.async_call(
            "number",
            "set_value",
            {"entity_id": "number.wallbox_maximalstrom", "value": 6500},
            blocking=True,
        )
        assert box.current == 6500
        await hass.services.async_call(
            "select",
            "select_option",
            {"entity_id": "select.wallbox_phasen", "option": "3-phasig"},
            blocking=True,
        )
        assert box.phase == "L1_L2_L3"

        async def change_options(enable_22_kw, enable_20_a, aliases_text="", **network):
            flow = await hass.config_entries.options.async_init(
                entry.entry_id, context={"source": "init"}
            )
            assert flow["type"] is FlowResultType.FORM, flow
            result = await hass.config_entries.options.async_configure(
                flow["flow_id"],
                {
                    "enable_22_kw": enable_22_kw,
                    "enable_20_a_single_phase": enable_20_a,
                    "rfid_aliases": aliases_text,
                    **network,
                },
            )
            assert result["type"] is FlowResultType.CREATE_ENTRY, result

        async def set_watts(value):
            await hass.services.async_call(
                "number", "set_value", {"entity_id": entity, "value": value}, blocking=True
            )

        await set_watts(11000)
        assert (box.phase, box.current) == ("L1_L2_L3", 16000)
        for ma, expected in ((15500, 10695), (16000, 11040)):
            await hass.services.async_call(
                "number",
                "set_value",
                {"entity_id": "number.wallbox_maximalstrom", "value": ma},
                blocking=True,
            )
            assert box.current == ma
            assert hass.states.get(entity).state == str(expected), hass.states.get(entity)
        assert hass.states.get(entity).attributes["max"] == 11040
        await change_options(False, True)
        await set_watts(4600)
        assert (box.phase, box.current) == ("L1", 20000)
        assert hass.states.get("number.wallbox_maximalstrom").attributes["max"] == 20000
        assert hass.states.get(entity).attributes["max"] == 11040
        await set_watts(4830)
        assert (box.phase, box.current) == ("L1_L2_L3", 7000)
        await change_options(True, True)
        assert hass.states.get(entity).attributes["max"] == 22080
        await set_watts(22000)
        assert (box.phase, box.current) == ("L1_L2_L3", 32000)
        await change_options(False, True)
        assert box.current == 16000
        assert hass.states.get(entity).attributes["max"] == 11040
        assert hass.states.get("number.wallbox_maximalstrom").attributes["max"] == 16000
        await set_watts(4600)
        await hass.services.async_call(
            "select",
            "select_option",
            {"entity_id": "select.wallbox_phasen", "option": "3-phasig"},
            blocking=True,
        )
        assert box.commands[-2:] == [("current", 16000), ("phase", "L1_L2_L3")]
        assert hass.states.get(entity).state == "11040"
        box.idle = True
        assert await hass.config_entries.async_reload(entry.entry_id)
        await hass.async_block_till_done()
        assert entry.state is config_entries.ConfigEntryState.LOADED
        assert hass.states.get(entity).state == "11040"
        assert float(hass.states.get("sensor.wallbox_leistung").state) == 0
        print(
            "11040 W bei 3 x 16000 mA im Leerlauf nach Start, manueller Phasenwahl und Reload geprüft."
        )
        from homeassistant.exceptions import HomeAssistantError

        mode_id = "select.wallbox_lademodus"
        assert hass.states.get(mode_id).state == "unknown"
        assert hass.states.get(mode_id).attributes["options"] == ["Direktladen", "PV-Laden"]
        coordinator = hass.data["keba_p40"][entry.entry_id]
        dashboard = hass.data[LOVELACE_DATA].dashboards[path]
        config = await dashboard.async_load(False)
        flow_card = config["views"][0]["cards"][0]["cards"][0]
        assert flow_card["entities"]["mode"] == mode_id
        for key in ("plug", "session", "state", "control", "charging", "rfid_start"):
            assert hass.states.get(flow_card["entities"][key]) is not None, key
        assert "start" not in flow_card["entities"]
        assert flow_card["sources"]["grid"] is None
        assert flow_card["type"] == "custom:keba-energy-flow"
        assert flow_card["entities"]["power"] == "sensor.wallbox_leistung"
        dashboard_updates = []
        from homeassistant.components.lovelace.const import EVENT_LOVELACE_UPDATED

        hass.bus.async_listen(
            EVENT_LOVELACE_UPDATED, lambda event: dashboard_updates.append(event.data["url_path"])
        )
        await change_options(
            False,
            True,
            pv_power_entity="sensor.huawei_pv",
            grid_power_entity="sensor.hauptzaehler",
            emma_power_entity="sensor.emma_haus",
            battery_soc_entity="sensor.akku_prozent",
            battery_charge_entity="sensor.akku_ein",
            battery_discharge_entity="sensor.akku_aus",
            grid_import_positive=False,
        )
        await hass.async_block_till_done()
        configured_flow = (await dashboard.async_load(False))["views"][0]["cards"][0]["cards"][0]
        assert configured_flow["sources"] == {
            "pv": "sensor.huawei_pv",
            "grid": "sensor.hauptzaehler",
            "house": "sensor.emma_haus",
            "battery_soc": "sensor.akku_prozent",
            "battery_charge": "sensor.akku_ein",
            "battery_discharge": "sensor.akku_aus",
            "grid_import_positive": False,
        }
        assert path in dashboard_updates, dashboard_updates
        assert await hass.config_entries.async_reload(entry.entry_id)
        await hass.async_block_till_done()
        dashboard = hass.data[LOVELACE_DATA].dashboards[path]
        assert (await dashboard.async_load(False))["views"][0]["cards"][0]["cards"][0][
            "sources"
        ] == configured_flow["sources"]
        await change_options(False, True)
        cleared = (await dashboard.async_load(False))["views"][0]["cards"][0]["cards"][0]["sources"]
        assert all(cleared[key] is None for key in (
            "pv", "grid", "house", "battery_soc", "battery_charge", "battery_discharge"
        ))
        print(
            "Sechs Energie-Entitäten, Vorzeichen, Dashboard-Update, Neustart und Entfernen der Auswahl geprüft."
        )
        coordinator = hass.data["keba_p40"][entry.entry_id]

        async def set_mode(mode):
            await hass.services.async_call(
                "select",
                "select_option",
                {"entity_id": mode_id, "option": mode},
                blocking=True,
            )

        box.session_active = False
        await coordinator.async_refresh()
        start_calls = sum(item[0] == "start" for item in box.commands)
        await set_mode("PV-Laden")
        assert box.commands[-2:] == [("current", 6000), ("phase", "L1")]
        assert (box.phase, box.current) == ("L1", 6000)
        assert hass.states.get(entity).state == "1380"
        assert entry.options["charging_mode"] == "PV-Laden"

        box.idle = False
        box.session_active = True
        await coordinator.async_refresh()
        await set_watts(2000)
        assert box.current == 8500
        await hass.services.async_call(
            "button",
            "press",
            {"entity_id": "button.laden_pausieren"},
            blocking=True,
        )
        await coordinator.async_refresh()
        assert box.current == 0
        assert hass.states.get(entity).state == "0"

        # No retry or restart of an authorized pause.
        assert await hass.config_entries.async_reload(entry.entry_id)
        await hass.async_block_till_done()
        coordinator = hass.data["keba_p40"][entry.entry_id]
        assert box.current == 0
        assert hass.states.get(mode_id).state == "PV-Laden"
        assert hass.states.get(entity).state == "0"

        # Re-arm only after the previous session has ended.
        box.session_active = False
        box.idle = True
        await coordinator.async_refresh()
        for _ in range(50):
            if box.current == 6000 and hass.states.get(entity).state == "1380":
                break
            await asyncio.sleep(0.01)
        assert box.current == 6000
        assert hass.states.get(entity).state == "1380"

        await change_options(True, True)
        await set_mode("Direktladen")
        assert box.commands[-2:] == [("phase", "L1_L2_L3"), ("current", 16000)]
        assert (box.phase, box.current) == ("L1_L2_L3", 16000)
        assert hass.states.get(entity).state == "11000"
        assert hass.states.get(entity).attributes["max"] == 11040
        try:
            await set_watts(2000)
        except HomeAssistantError:
            pass
        else:
            raise AssertionError("Direct mode should restrict positive limits to 11 kW")
        await set_watts(0)
        assert box.current == 0
        await set_watts(11000)
        assert box.current == 16000
        assert sum(item[0] == "start" for item in box.commands) == start_calls
        print(
            "PV-/Direktmodus, 22-kW-Option mit 11-kW-Direktlimit, Neustart bei Pause und Startwert nach Sitzungsende geprüft."
        )

        box.sessions_fail = False
        await set_mode("PV-Laden")
        box.session_active = True
        box.idle = False
        await coordinator.async_refresh()
        await coordinator.history.async_refresh()

        power_id = "sensor.wallbox_leistung"
        energy_id = "sensor.wallbox_energie"
        assert float(hass.states.get(energy_id).state) == 96.98
        box.omit_meter_values = True
        await coordinator.async_refresh()
        assert hass.states.get(energy_id).state == "unknown"
        assert hass.states.get(power_id).state == "unknown"

        async def press_button(button):
            await hass.services.async_call(
                "button",
                "press",
                {"entity_id": f"button.{button}"},
                blocking=True,
            )

        await set_watts(3000)
        await press_button("laden_pausieren")
        await press_button("laden_pausieren")
        assert box.current == 0 and hass.states.get(entity).state == "0"
        assert float(hass.states.get(power_id).state) == 0
        assert hass.states.get(energy_id).state == "unknown"
        assert hass.states.get("button.laden_fortsetzen").state != "unavailable"
        reads = box.history_requests
        await press_button("laden_fortsetzen")
        assert box.history_requests == reads + 1
        assert (box.current, box.phase) == (13000, "L1")
        assert hass.states.get(entity).state == "3000"
        assert box.commands[-1] == ("current", 13000)
        assert sum(item[0] == "start" for item in box.commands) == start_calls

        await set_watts(0)
        box.active_session_id += 1
        commands = box.commands.copy()
        try:
            await press_button("laden_fortsetzen")
        except HomeAssistantError as error:
            assert "ursprüngliche" in str(error)
        else:
            raise AssertionError("A different open session must not be resumed")
        assert box.commands == commands
        assert hass.states.get("button.laden_fortsetzen").state == "unavailable"

        await coordinator.history.async_refresh()
        await set_watts(3000)
        await press_button("laden_pausieren")
        assert hass.states.get("button.laden_fortsetzen").state != "unavailable"
        control = "sensor.wallbox_ladesteuerung"
        assert hass.states.get(control).attributes["sitzung_beendet"] is False
        await press_button("laden_stoppen")
        assert hass.states.get(control).attributes["sitzung_beendet"] is True
        assert hass.states.get("button.laden_fortsetzen").state == "unavailable"
        for _ in range(50):
            if box.current == 6000:
                break
            await asyncio.sleep(0.01)
        assert box.current == 6000
        await hass.async_block_till_done()
        print(
            "Fortsetzen stellt 3000 W und exakt 13000 mA wieder her. Anderer Sitzungs-ID und Stop sperren Fortsetzen."
        )

        for plugged in (False, True):
            box.plugged = plugged
            await coordinator.async_refresh()
            assert hass.states.get(control).attributes["sitzung_beendet"] is False
        print("Sitzungsende, Abstecken und erneutes Einstecken geprüft.")
        box.omit_meter_values = False
        box.config_read_error = 403
        box.status_read_error = 401
        logins = box.logins
        reads = len(box.reads)
        await coordinator.async_refresh()
        assert box.logins == logins + 1
        assert len(box.reads) == reads + 4
        assert hass.states.get("sensor.wallbox_status").state == "IDLE"
        assert hass.states.get("number.wallbox_maximalstrom").state == "unavailable"
        assert float(hass.states.get(energy_id).state) == 96.98
        box.status_read_error = 503
        logins = box.logins
        reads = len(box.reads)
        await coordinator.async_refresh()
        assert len(box.reads) == reads + 1 and box.logins == logins
        assert hass.states.get(energy_id).state == "unavailable"
        box.config_read_error = None
        await coordinator.async_refresh()
        assert float(hass.states.get(energy_id).state) == 96.98

        for error in ("REJECTED", "timeout"):
            box.current_write_error = error
            writes = box.current_write_attempts
            try:
                await coordinator.set_max_current(8500)
            except HomeAssistantError:
                pass
            else:
                raise AssertionError(error)
            assert box.current_write_attempts == writes + 1, (
                error,
                writes,
                box.current_write_attempts,
            )
        box.current_write_error = None
        print(
            "Messlücken, Wiederanmeldung nach 401, Teilfehler und einzelne Schreibversuche geprüft."
        )

        await hass.async_block_till_done()
        await coordinator.history.async_refresh()
        reads = len(box.reads)
        await change_options(True, True, "1234A2D8 = Dienstwagen\n123456789B2F = Privat")
        assert len(box.reads) == reads
        history = hass.states.get(history_id)
        assert history.attributes["sessions"][0]["card"] == "Dienstwagen"
        assert history.attributes["sessions"][1]["card"] == "Privat"
        summary = history.attributes["month_summary"]
        assert summary["month"] == dt_util.now().strftime("%m.%Y")
        assert {(item["card"], item["count"], item["kwh"]) for item in summary["cards"]} == {
            ("Dienstwagen (…A2D8)", 1, 30),
            ("Privat (…9B2F)", 1, 4),
        }
        config = await dashboard.async_load(False)
        month_content = config["views"][1]["cards"][0]["cards"][2]["content"]
        output = Template(month_content, hass).async_render(parse_result=False)
        assert "Dienstwagen (…A2D8)" in output and "30.0 kWh" in output, output
        assert "1234A2D8" not in repr(dict(history.attributes))
        assert "123456789B2F" not in repr(dict(history.attributes))
        print("RFID-Aliasse ohne REST-Zugriff, Monatswerte und gerenderte Dashboard-Karte geprüft.")

        def reads_since(start):
            return [url.rsplit("/", 1)[-1] for url in box.reads[start:]]

        assert coordinator.update_interval.total_seconds() == 120
        read_start = len(box.reads)
        await coordinator._async_refresh(scheduled=True)
        assert reads_since(read_start) == ["wallboxes"], reads_since(read_start)
        box.idle = False
        box.session_active = True
        read_start = len(box.reads)
        await coordinator._async_refresh(scheduled=True)
        assert reads_since(read_start)[:3] == ["wallboxes", "lmgmt", "pvstatus"]
        await hass.async_block_till_done()
        assert coordinator.update_interval.total_seconds() == 15
        read_start = len(box.reads)
        await coordinator._async_refresh(scheduled=True)
        assert reads_since(read_start) == ["wallboxes"]
        coordinator._last_details_read = 0
        await coordinator._async_refresh(scheduled=True)
        assert reads_since(read_start) == ["wallboxes", "wallboxes", "lmgmt", "pvstatus"]

        await change_options(
            True, True, idle_interval=180, active_interval=20, detail_interval=90, rest_timeout=7
        )
        assert coordinator.update_interval.total_seconds() == 20
        assert coordinator.api.timeout == 7
        coordinator.api._renew_at = 0
        logins = box.logins
        await coordinator._async_refresh(scheduled=True)
        assert box.logins == logins and box.refresh_tokens == 1
        coordinator.api._renew_at = 0
        box.refresh_error = True
        await coordinator._async_refresh(scheduled=True)
        assert box.logins == logins + 1 and box.refresh_tokens == 2
        print(
            "Leerlauf und aktive Sitzung, begrenzte Detailabfragen, einstellbare Intervalle und Token-Refresh geprüft."
        )

        with patch.object(keba_p40, "PHASE_SWITCH_SETTLE_SECONDS", 0.4):
            task = asyncio.create_task(coordinator._wait_for_measured_phases(1))
            await asyncio.sleep(0)
            box.phase = "L1"
            box.phase_currents = [
                {"socketPhase": f"L{phase}", "current": 8500 if phase == 1 else 0}
                for phase in (1, 2, 3)
            ]
            await coordinator._async_refresh(scheduled=True)
            await asyncio.sleep(0)
            assert not task.done()
            await coordinator._async_refresh(scheduled=True)
            await asyncio.wait_for(task, timeout=0.2)
        with patch.object(keba_p40, "PHASE_SWITCH_SETTLE_SECONDS", 0.03):
            await asyncio.wait_for(coordinator._wait_for_measured_phases(3), timeout=0.2)

        # Exercise the shortcut through the normal watt-number service.
        box.phase = "L1_L2_L3"
        box.current = 10000
        coordinator.requested_phases = 3
        box.phase_currents = [{"socketPhase": f"L{phase}", "current": 10000} for phase in (1, 2, 3)]
        with patch.object(keba_p40, "PHASE_SWITCH_SETTLE_SECONDS", 0.6):
            task = asyncio.create_task(set_watts(3000))
            for _ in range(50):
                if box.phase == "L1":
                    break
                await asyncio.sleep(0.01)
            assert box.phase == "L1" and box.current == 6000
            box.phase_currents = [
                {"socketPhase": f"L{phase}", "current": 6000 if phase == 1 else 0}
                for phase in (1, 2, 3)
            ]
            await coordinator._async_refresh(scheduled=True)
            await asyncio.sleep(0)
            assert not task.done() and box.current == 6000
            await coordinator._async_refresh(scheduled=True)
            await asyncio.wait_for(task, timeout=0.2)
            assert box.current == 13000

        print(
            "Zwei passende Phasenmessungen ziehen den Folgeschritt vor. Ohne Bestätigung läuft der Timer weiter."
        )

        await hass.services.async_call(
            "switch", "turn_on", {"entity_id": "switch.keba_internes_pv_laden"}, blocking=True
        )
        assert box.native_pv
        try:
            await set_watts(3000)
        except HomeAssistantError as error:
            assert "intern" in str(error)
        else:
            raise AssertionError("Native PV must be the only controller")
        await hass.services.async_call("keba_p40", "pv_boost", {"duration": 120}, blocking=True)
        assert box.commands[-1] == ("boost", 120)
        await hass.services.async_call("keba_p40", "pv_boost", {"duration": 0}, blocking=True)
        assert box.commands[-1] == ("boost", 0)
        await hass.services.async_call(
            "switch", "turn_off", {"entity_id": "switch.keba_internes_pv_laden"}, blocking=True
        )
        assert not box.native_pv
        await hass.services.async_call(
            "switch",
            "turn_on",
            {"entity_id": "switch.wallbox_kabel_dauerhaft_verriegeln"},
            blocking=True,
        )
        assert box.locked
        await hass.services.async_call(
            "switch",
            "turn_off",
            {"entity_id": "switch.wallbox_kabel_dauerhaft_verriegeln"},
            blocking=True,
        )
        assert not box.locked
        await hass.services.async_call(
            "number",
            "set_value",
            {
                "entity_id": "number.wallbox_led_helligkeit",
                "value": 55,
            },
            blocking=True,
        )
        assert box.brightness == 55
        print(
            "PV-Boost, gegenseitiger Ausschluss der PV-Steuerungen, Kabelverriegelung und LED-Helligkeit geprüft."
        )

        coordinator.api._renew_at = 0
        box.login_error = True
        await coordinator._async_refresh(scheduled=True)
        assert not coordinator.last_update_success
        await hass.async_block_till_done()
        flows = hass.config_entries.flow.async_progress_by_handler("keba_p40")
        reauth = next(flow for flow in flows if flow["context"]["source"] == "reauth")
        box.login_error = False
        result = await hass.config_entries.flow.async_configure(
            reauth["flow_id"],
            {
                "username": "updated",
                "password": "simulated",
            },
        )
        assert result["type"] is FlowResultType.ABORT and result["reason"] == "reauth_successful", (
            result
        )
        assert entry.data["username"] == "updated"
        await hass.async_block_till_done()
        assert entry.state is config_entries.ConfigEntryState.LOADED
        print("Neuanmeldung aktualisiert Zugangsdaten und lädt die Integration.")

        await hass.config_entries.async_unload(entry.entry_id)
        assert path not in hass.data[DATA_PANELS]
        await hass.async_stop()
        print("HA Config Flow, Plattformen, Start, Wattsteuerung und Entladen geprüft.")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as folder:
        (Path(folder) / "custom_components").symlink_to(
            Path(__file__).resolve().parents[1] / "custom_components", target_is_directory=True
        )
        asyncio.run(main(folder))
