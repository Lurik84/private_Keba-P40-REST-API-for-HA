"""Regression tests for the KEBA integration. No network or wallbox needed."""

import tempfile
import unittest
from bisect import bisect_right
from unittest.mock import AsyncMock, MagicMock, Mock, patch

from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.update_coordinator import UpdateFailed

from custom_components.keba_p40 import KebaCoordinator, charging_target
from custom_components.keba_p40.const import CONF_ACTIVE_INTERVAL
from custom_components.keba_p40.select import KebaPhaseSelect
from custom_components.keba_p40.sensor import (
    KebaChargingControlSensor,
    KebaCurrentL1Sensor,
    KebaSessionMetricsSensor,
    KebaTempSensor,
)
from custom_components.keba_p40.session_metrics import phase_currents


class PowerTests(unittest.TestCase):
    def test_every_watt_uses_the_highest_allowed_step(self):
        # Build the reference table from the possible 500 mA steps at 230 V.
        for single in (16_000, 20_000):
            for three in (16_000, 32_000):
                levels = sorted(
                    {0}
                    | {
                        230 * phases * ma // 1000
                        for phases, limit in ((1, single), (3, three))
                        for ma in range(6000, limit + 1, 500)
                    }
                )
                for previous in (None, 1, 3):
                    for watts in range(levels[-1] + 1):
                        budget = watts
                        if 11_000 <= watts < 11_040:
                            budget = 11_040
                        if 22_000 <= watts < 22_080:
                            budget = 22_080
                        target = levels[bisect_right(levels, budget) - 1]
                        phases, ma = charging_target(watts, single, three, previous)
                        self.assertEqual(
                            (phases or 0) * 230 * ma // 1000, target, (watts, previous)
                        )
                        self.assertIn(phases, (None, 1, 3))
                        self.assertLessEqual(ma, single if phases == 1 else three)
                        self.assertEqual(ma % 500, 0)

    def test_power_profiles(self):
        for single in (16_000, 20_000):
            for three in (16_000, 32_000):
                for phases in (1, 3):
                    self.assertEqual(charging_target(1379, single, three, phases), (None, 0))
                    self.assertEqual(charging_target(1380, single, three, phases), (1, 6000))
                    self.assertEqual(charging_target(3000, single, three, phases), (1, 13_000))
                    self.assertEqual(charging_target(11_000, single, three, phases), (3, 16_000))
                    self.assertEqual(charging_target(22_000, single, three, phases), (3, three))
        self.assertEqual(charging_target(4140, 20_000, 16_000, 1), (1, 18_000))
        self.assertEqual(charging_target(4140, 20_000, 16_000, 3), (3, 6000))


class CoordinatorTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        hass = HomeAssistant(folder.name)
        self.entry = Mock(entry_id="test", options={CONF_ACTIVE_INTERVAL: 120})
        self.entry.data = {"host": "wallbox.test", "username": "demo", "password": "demo"}
        self.client = MagicMock()
        with patch("custom_components.keba_p40.async_get_clientsession", return_value=self.client):
            self.coordinator = KebaCoordinator(hass, self.entry)
        self.box = {
            "serialNumber": "123",
            "phaseUsed": "L1_L2_L3",
            "sessionActive": False,
            "state": "IDLE",
            "meter": {"totalActivePower": 3_000_000},
        }
        self.responses = {
            "/v2/wallboxes": {"wallboxes": [self.box]},
            "/v2/configs/lmgmt": {
                "configs": [
                    {"key": "max_available_current", "value": "16000"},
                    {"key": "pv_enable", "value": False},
                ]
            },
            "/v2/configs/lmgmt/pvstatus": {"pvStatus": "TEST"},
        }
        self.calls = []

        async def read(path, **kwargs):
            self.calls.append(path)
            reply = self.responses[path]
            if isinstance(reply, Exception):
                raise reply
            return reply

        self.coordinator.api.async_read_json = read
        self.coordinator.api.async_get_token = AsyncMock(return_value="demo")

    async def poll(self):
        self.calls.clear()
        await self.coordinator._async_refresh(scheduled=True)

    async def test_session_history_only_for_observed_connection(self):
        control = KebaChargingControlSensor(self.coordinator, self.entry)
        self.box.update(vehiclePlugged=True, meter={"totalActivePower": 0})
        await self.poll()
        self.assertIsNone(control.extra_state_attributes["sitzung_beendet"])
        for plugged, active, ended in (
            (False, False, False),
            (True, False, False),
            (True, True, False),
            (True, None, False),
            (True, False, True),
            (True, True, False),
            (True, False, True),
            (False, False, False),
            (True, False, False),
        ):
            self.box.update(vehiclePlugged=plugged, sessionActive=active)
            await self.poll()
            self.assertIs(control.extra_state_attributes["sitzung_beendet"], ended)
        self.assertEqual(self.calls, ["/v2/wallboxes"])

    async def test_start_requires_rfid_even_when_called_directly(self):
        self.coordinator.api.async_write = AsyncMock()
        for value in (None, "", "   ", 123):
            with self.assertRaises(HomeAssistantError):
                await self.coordinator.start_charging(token_id=value)
        self.coordinator.api.async_write.assert_not_awaited()

    async def test_only_failed_details_are_retried_while_idle(self):
        key = "/v2/configs/lmgmt"
        response = self.responses[key]
        self.responses[key] = UpdateFailed("Unavailable")
        await self.poll()
        self.assertTrue(self.coordinator.last_update_success)
        self.assertIsNone(self.coordinator.max_current)
        self.responses[key] = response
        await self.poll()
        self.assertEqual(self.calls, ["/v2/wallboxes", key])
        self.assertEqual(self.coordinator.nominal_charging_power, 11040)
        await self.poll()
        self.assertEqual(self.calls, ["/v2/wallboxes"])

    async def test_persistent_detail_failure_backs_off(self):
        key = "/v2/configs/lmgmt/pvstatus"
        self.responses[key] = UpdateFailed("Unavailable")
        await self.poll()
        await self.poll()
        self.assertEqual(self.calls, ["/v2/wallboxes", key])
        await self.poll()
        self.assertEqual(self.calls, ["/v2/wallboxes"])

    async def test_unavailable_wallbox(self):
        await self.poll()
        phase = KebaPhaseSelect(self.coordinator, self.entry)
        self.assertTrue(phase.available)
        self.responses["/v2/wallboxes"] = {"wallboxes": []}
        with self.assertLogs("custom_components.keba_p40", level="ERROR"):
            await self.poll()
        self.assertFalse(phase.available)
        self.assertFalse(self.coordinator.last_update_success)

    async def test_missing_session_flag_is_unknown(self):
        del self.box["sessionActive"]
        await self.poll()
        sensor = KebaSessionMetricsSensor(self.coordinator, self.entry)
        self.assertIsNone(sensor.native_value)

    async def test_local_limits_need_no_reads_when_raised(self):
        await self.poll()
        self.calls.clear()
        await self.coordinator.set_power_limits(True, True)
        self.assertEqual(self.calls, [])
        self.assertEqual(self.coordinator.max_charging_power, 22080)
        await self.coordinator.set_power_limits(False, False)
        self.assertEqual(self.calls.count("/v2/wallboxes"), 1)
        self.client.put.assert_not_called()

    async def test_missing_current_limits_control_but_allows_pause(self):
        self.responses["/v2/configs/lmgmt"] = UpdateFailed("Unavailable")
        await self.poll()
        with self.assertRaises(HomeAssistantError):
            await self.coordinator.set_max_current(16_000)
        self.client.put.assert_not_called()
        self.client.put.return_value.__aenter__.return_value.status = 204
        await self.coordinator.set_max_current(0)
        self.client.put.assert_called_once()
        self.assertEqual(self.client.put.call_args.kwargs["json"]["configs"][0]["value"], "0")

    async def test_rejected_token_invalidated_without_replaying_command(self):
        api = self.coordinator.api
        api._access_token = "demo"
        api._refresh_token = "refresh"
        self.client.post.return_value.__aenter__.return_value.status = 401
        with self.assertRaises(HomeAssistantError):
            await self.coordinator._request_phases("123", 1)
        self.client.post.assert_called_once()
        self.assertFalse(self.client.post.call_args.kwargs["allow_redirects"])
        self.assertIsNone(api._access_token)
        self.assertIsNone(api._refresh_token)

    async def test_explicit_phase_rejection_never_raises_current(self):
        response = self.client.post.return_value.__aenter__.return_value
        response.status = 200
        response.json.return_value = {"acceptStatus": "REJECTED"}
        put = self.client.put.return_value.__aenter__.return_value
        put.status = 204
        with (
            patch("custom_components.keba_p40.CURRENT_SETTLE_SECONDS", 0),
            patch("custom_components.keba_p40.PHASE_SWITCH_SETTLE_SECONDS", 0),
            self.assertRaises(HomeAssistantError),
        ):
            await self.coordinator.set_charging_power(3000)
        self.client.post.assert_called_once()
        self.client.put.assert_called_once()
        self.assertEqual(self.client.put.call_args.kwargs["json"]["configs"][0]["value"], "6000")
        self.assertIsNone(self.coordinator.requested_phases)
        self.assertIsNone(self.coordinator.charging_progress)

    async def test_empty_phase_response_is_allowed(self):
        response = self.client.post.return_value.__aenter__.return_value
        for status in (200, 204):
            response.status = status
            response.json.return_value = None
            await self.coordinator._request_phases("123", 1)

    async def test_invalid_meter_fields_are_isolated(self):
        self.box["meter"].update(temperature="unknown", lines=1)
        await self.poll()
        self.assertEqual(phase_currents(self.box), {})
        self.assertIsNone(KebaTempSensor(self.coordinator, self.entry).native_value)
        self.assertIsNone(KebaCurrentL1Sensor(self.coordinator, self.entry).native_value)
        self.box["meter"]["lines"] = [{"socketPhase": "L1", "current": "bad"}]
        self.assertIsNone(KebaCurrentL1Sensor(self.coordinator, self.entry).native_value)

    async def test_long_poll_intervals_and_gaps(self):
        self.box.update(sessionActive=True, state="CHARGING")
        with patch("custom_components.keba_p40.session_metrics.time.time", return_value=1000):
            await self.poll()
        with patch("custom_components.keba_p40.session_metrics.time.time", return_value=1121):
            await self.poll()
        with patch("custom_components.keba_p40.session_metrics.time.time", return_value=1500):
            await self.poll()
        curve = self.coordinator.metrics.attributes["active_curve"]
        self.assertEqual(curve["charging_s"], 121)
        self.assertEqual([p[4] for p in curve["points"]], [0, 0, 1])

    async def test_suspended_with_missing_power_is_a_pause(self):
        self.box.update(sessionActive=True, state="SUSPENDED", meter={})
        metrics = self.coordinator.metrics
        for now in (1000, 1015):
            metrics.observe(self.box, [], 1, now=now)
        self.assertEqual(metrics.attributes["active_curve"]["paused_s"], 15)

    async def test_regular_samples_do_not_postpone_saving_forever(self):
        metrics = self.coordinator.metrics
        metrics._store = Mock()
        self.box.update(sessionActive=True, state="CHARGING")
        for now in (1000, 1015, 1030):
            metrics.observe(self.box, [], 1, now=now)
        metrics._store.async_delay_save.assert_called_once()
        snapshot = metrics._store.async_delay_save.call_args.args[0]()
        self.assertEqual(snapshot["active"]["charging_s"], 30)
        metrics.observe(self.box, [], 1, now=1045)
        self.assertEqual(metrics._store.async_delay_save.call_count, 2)

    async def test_card_id_inside_name_stays_private(self):
        self.responses["/v2/rfids"] = {"tokens": [{"id": "1234ABCD", "name": "DKV 1234abcd"}]}
        history = self.coordinator.history
        await history.async_refresh_cards()
        self.assertNotIn("1234abcd", str(list(history.card_options)).lower())
