"""Start HA with a simulated KEBA, without contacting any charging device."""

import asyncio
from pathlib import Path
import tempfile
from unittest.mock import patch

from homeassistant import bootstrap, config_entries, loader
from homeassistant.components.lovelace.const import LOVELACE_DATA
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import entity_registry as er


class TestApi:
    def __init__(self, *args):
        self.counter = 50_000_000
        self.reads = []

    async def async_read_json(self, path, **kwargs):
        self.reads.append(path)
        if path == "/v2/wallboxes":
            return {
                "wallboxes": [
                    {
                        "serialNumber": "123",
                        "vehiclePlugged": True,
                        "phaseUsed": "L1",
                        "state": "CHARGING",
                        "sessionActive": True,
                        "meter": {"meterValue": self.counter, "totalActivePower": 3_000_000},
                    }
                ]
            }
        if path == "/v2/configs/lmgmt":
            return {"configs": [{"key": "max_available_current", "value": "13000"}]}
        if path == "/v2/configs/lmgmt/pvstatus":
            return {"pvStatus": "TEST"}
        if path == "/v2/configs/hmi":
            return {"configs": []}
        if path == "/v2/rfids":
            return {"tokens": []}
        if path == "/v2/sessions":
            return {"sessions": []}
        raise AssertionError(path)

    async def async_write(self, *args, **kwargs):
        raise AssertionError("Accounting must never write to the wallbox")


async def run(folder):
    hass = HomeAssistant(folder)
    loader.async_setup(hass)
    assert (
        await bootstrap.async_from_config_dict(
            {
                "frontend": {},
                "lovelace": {},
                "http": {"server_host": "127.0.0.1", "server_port": 8147},
            },
            hass,
        )
        is hass
    )
    from custom_components import keba_p40
    from custom_components.keba_p40.config_flow import Flow

    api = TestApi()
    with (
        patch.object(keba_p40, "KebaApi", return_value=api),
        patch.object(Flow, "_test", return_value=True),
    ):
        result = await hass.config_entries.flow.async_init(
            "keba_p40",
            context={"source": "user"},
            data={"host": "wallbox.test", "username": "demo", "password": "demo"},
        )
        assert result["type"] is FlowResultType.CREATE_ENTRY, result
        await hass.async_start()
        await hass.async_block_till_done()
        entry = result["result"]
        assert entry.state is config_entries.ConfigEntryState.LOADED
        key = entry.entry_id
        co = hass.data["keba_p40"][key]
        entity = "sensor.wallbox_energiebilanz"
        assert hass.states.get(entity).state == "Hauptzähler auswählen"
        hass.states.async_set("sensor.grid", "-1", {"unit_of_measurement": "kW"})

        async def change(**options):
            flow = await hass.config_entries.options.async_init(key, context={"source": "init"})
            assert flow["type"] is FlowResultType.FORM
            inputs = {
                "enable_22_kw": False,
                "enable_20_a_single_phase": False,
                "grid_power_entity": "sensor.grid",
                "grid_import_positive": False,
                "feed_in_ct_per_kwh": 8,
                **options,
            }
            saved = await hass.config_entries.options.async_configure(flow["flow_id"], inputs)
            assert saved["type"] is FlowResultType.CREATE_ENTRY, saved
            await hass.async_block_till_done()

        await change(dkv_ct_per_kwh=30)
        assert entry.options["dkv_ct_per_kwh"] == 30
        initial = len(api.reads)
        await co._async_refresh(scheduled=True)
        assert hass.states.get("sensor.wallbox_pv_ladeleistung").state == "2000.0"
        assert hass.states.get("sensor.wallbox_netz_ladeleistung").state == "1000.0"
        assert hass.states.get("sensor.wallbox_pv_anteil").state == "66.7"
        await asyncio.sleep(1.05)
        api.counter += 1500
        await co._async_refresh(scheduled=True)
        assert api.reads[initial:] == ["/v2/wallboxes"] * 2, api.reads[initial:]
        for period in ("sitzung", "monat", "jahr"):
            assert float(hass.states.get(f"sensor.wallbox_pv_energie_{period}").state) == 0.001
            assert float(hass.states.get(f"sensor.wallbox_pv_mehrertrag_{period}").state) == 0.00022
        dashboard = hass.data[LOVELACE_DATA].dashboards[f"keba-p40-{key.lower()}"]
        config = await dashboard.async_load(False)
        assert config["views"][-1]["cards"][0]["entity"] == entity
        assert "keba_p40_missing_" not in str(config)
        registry = er.async_get(hass)
        renamed = "sensor.frontgarden_balance"
        registry.async_update_entity(entity, new_entity_id=renamed)
        await hass.async_block_till_done()
        assert (await dashboard.async_load(False))["views"][-1]["cards"][0]["entity"] == renamed
        await change(dkv_ct_per_kwh=33.125)
        assert entry.options["dkv_ct_per_kwh"] == 33.125
        assert await hass.config_entries.async_reload(key)
        await hass.async_block_till_done()
        attrs = hass.states.get(renamed).attributes
        assert attrs["dkv_ct"] == 33.125
        assert attrs["months"][attrs["month"]]["benefit_eur"] == 0.00022
        assert attrs["session"]["benefit_eur"] == 0.00022
        await change()
        assert "dkv_ct_per_kwh" not in entry.options
        hass.states.async_set("sensor.grid", "unavailable", {"unit_of_measurement": "W"})
        await hass.data["keba_p40"][key].async_refresh()
        assert hass.states.get("sensor.wallbox_pv_ladeleistung").state == "unknown"
        assert hass.states.get(renamed).attributes["dkv_ct"] is None
        assert await hass.config_entries.async_unload(key)
        await hass.async_stop()
        print(
            "HA OK: setup, tariff options, live and period sensors, polling, registry, persistence, unload"
        )


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as folder:
        (Path(folder) / "custom_components").symlink_to(
            Path(__file__).resolve().parents[1] / "custom_components", target_is_directory=True
        )
        asyncio.run(run(folder))
