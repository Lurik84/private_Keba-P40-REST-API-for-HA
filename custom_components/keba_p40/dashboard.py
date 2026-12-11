"""Integration-managed Lovelace dashboard for one configured wallbox."""

import re
from pathlib import Path

from homeassistant.components import frontend
from homeassistant.components.http import StaticPathConfig
from homeassistant.components.lovelace.const import LOVELACE_DATA, MODE_YAML
from homeassistant.components.lovelace.dashboard import LovelaceConfig
from homeassistant.core import callback
from homeassistant.helpers import device_registry as dr, entity_registry as er
from homeassistant.helpers.json import json_bytes, json_fragment
from homeassistant.util.yaml import load_yaml_dict

from .const import DOMAIN

_TEMPLATE = Path(__file__).with_name("dashboard.yaml")
_ENTITY_IDS = {
    "binary_sensor.ladesitzung_aktiv": "session_active",
    "binary_sensor.wallbox_ladt": "charging",
    "binary_sensor.wallbox_api_erreichbar": "connectivity",
    "binary_sensor.wallbox_x2_kontakt_aktiv": "x2_active",
    "sensor.wallbox_ladesteuerung": "charging_control",
    "number.wallbox_ladeleistungsgrenze": "charging_power_limit",
    "number.wallbox_maximalstrom": "max_current",
    "select.wallbox_lademodus": "charging_mode",
    "select.wallbox_phasen": "phase_select",
    "button.laden_pausieren": "pause_charging",
    "button.laden_fortsetzen": "resume_charging",
    "select.rfid_testkarte": "rfid_test_card",
    "button.laden_starten_mit_rfid_test": "rfid_test_start",
    "sensor.wallbox_leistung": "power",
    "sensor.wallbox_energie": "energy",
    "sensor.wallbox_phasenauswahl": "phase_selection",
    "sensor.wallbox_aktive_ladephasen": "active_phases",
    "sensor.wallbox_angebotener_ladestrom": "offered_current",
    "sensor.wallbox_strom_l1": "current_l1",
    "sensor.wallbox_strom_l2": "current_l2",
    "sensor.wallbox_strom_l3": "current_l3",
    "sensor.wallbox_status": "state",
    "sensor.wallbox_firmware": "firmware",
    "sensor.wallbox_fehlercode": "error_code",
    "sensor.wallbox_api_latenz": "api_latency",
    "sensor.wallbox_abfrageintervall": "polling_interval",
    "sensor.wallbox_letzter_statusabruf": "last_status_at",
    "sensor.wallbox_energie_der_laufenden_sitzung": "live_session_energy",
    "sensor.wallbox_dauer_der_laufenden_sitzung": "live_session_duration",
    "sensor.wallbox_karte_der_laufenden_sitzung": "live_session_card",
    "sensor.wallbox_temperatur": "temp",
    "sensor.wallbox_leistungsfaktor": "totalPowerFactor",
    "sensor.wallbox_spannung_l1": "voltage_l1",
    "sensor.wallbox_spannung_l2": "voltage_l2",
    "sensor.wallbox_spannung_l3": "voltage_l3",
    "sensor.wallbox_ladehistorie": "charging_history",
    "sensor.wallbox_sitzungsauswertung": "session_metrics",
}
_ENTITY_PATTERN = re.compile(
    r"(?<![\w.])(?:" + "|".join(re.escape(key) for key in _ENTITY_IDS) + r")(?![\w.])"
)


def _replace_entities(value, entity_ids):
    if isinstance(value, dict):
        return {key: _replace_entities(item, entity_ids) for key, item in value.items()}
    if isinstance(value, list):
        return [_replace_entities(item, entity_ids) for item in value]
    if isinstance(value, str):
        return _ENTITY_PATTERN.sub(lambda match: entity_ids[match.group()], value)
    return value


class KebaDashboard(LovelaceConfig):
    """Resolve registry IDs each time Home Assistant opens the dashboard."""

    def __init__(self, hass, entry, url_path, title, template):
        super().__init__(hass, url_path, {
            "id": url_path,
            "title": title,
            "show_in_sidebar": True,
            "require_admin": False,
            "icon": "mdi:ev-station",
            "mode": MODE_YAML,
        })
        self._entry = entry
        self._template = template

    @property
    def mode(self):
        return MODE_YAML

    async def async_get_info(self):
        return {"mode": self.mode, "views": len(self._template["views"])}

    async def async_load(self, force):
        registry = er.async_get(self.hass)
        entity_ids = {}
        for placeholder, suffix in _ENTITY_IDS.items():
            domain = placeholder.split(".", 1)[0]
            unique_id = f"{self._entry.entry_id}_{suffix}"
            # Even before entity registration finishes, never fall back to
            # an unprefixed ID that could belong to another wallbox.
            entity_ids[placeholder] = registry.async_get_entity_id(
                domain, DOMAIN, unique_id
            ) or f"{domain}.keba_p40_missing_{unique_id.lower()}"

        return _replace_entities(self._template, entity_ids)

    async def async_json(self, force):
        return json_fragment(json_bytes(await self.async_load(force)))


async def async_register_dashboard_assets(hass):
    if hass.http is None or LOVELACE_DATA not in hass.data:
        return

    url = "/keba-p40-session-chart.js"
    script = Path(__file__).with_name("session_chart.js")
    await hass.http.async_register_static_paths([StaticPathConfig(url, str(script), False)])
    frontend.add_extra_js_url(hass, f"{url}?v=0.3.3")


async def async_register_dashboard(hass, entry):
    lovelace = hass.data.get(LOVELACE_DATA)
    if lovelace is None or hass.config.recovery_mode:
        return

    url_path = f"keba-p40-{entry.entry_id.lower()}"
    if url_path in lovelace.dashboards:
        return

    device = dr.async_get(hass).async_get_device(identifiers={(DOMAIN, entry.entry_id)})
    title = device.name_by_user if device and device.name_by_user else "KEBA P40"
    template = await hass.async_add_executor_job(load_yaml_dict, str(_TEMPLATE))
    config = KebaDashboard(hass, entry, url_path, title, template)

    frontend.async_register_built_in_panel(
        hass, "lovelace",
        sidebar_title=title,
        sidebar_icon="mdi:ev-station",
        frontend_url_path=url_path,
        config={"mode": MODE_YAML},
    )
    lovelace.dashboards[url_path] = config

    @callback
    def remove_dashboard():
        if lovelace.dashboards.get(url_path) is config:
            lovelace.dashboards.pop(url_path)
            frontend.async_remove_panel(hass, url_path)

    entry.async_on_unload(remove_dashboard)
