"""Integration-managed Lovelace dashboard for one configured wallbox."""

import re
from pathlib import Path

from homeassistant.components import frontend
from homeassistant.components.http import StaticPathConfig
from homeassistant.components.lovelace.const import LOVELACE_DATA, MODE_YAML
from homeassistant.components.lovelace.dashboard import LovelaceConfig
from homeassistant.components.lovelace.resources import ResourceStorageCollection
from homeassistant.core import callback
from homeassistant.helpers import device_registry as dr, entity_registry as er
from homeassistant.helpers.json import json_bytes, json_fragment
from homeassistant.util.yaml import load_yaml_dict

from .const import DOMAIN

_TEMPLATE = Path(__file__).with_name("dashboard.yaml")
_CHART_PATH = "/keba-p40-session-chart.js"
_CHART_RESOURCE = f"{_CHART_PATH}?v=0.3.4"

_ENTITY_IDS = {
    "sensor.wallbox_ladesteuerung": "charging_control",
    "number.wallbox_ladeleistungsgrenze": "charging_power_limit",
    "number.wallbox_maximalstrom": "max_current",
    "select.wallbox_phasen": "phase_select",
    "button.laden_pausieren": "pause_charging",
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
    lovelace = hass.data.get(LOVELACE_DATA)
    if hass.http is None or lovelace is None:
        return

    script = Path(__file__).with_name("session_chart.js")
    await hass.http.async_register_static_paths([StaticPathConfig(_CHART_PATH, str(script), False)])

    frontend.add_extra_js_url(hass, _CHART_RESOURCE)

    # Lovelace also needs a resource when the running frontend did not
    # receive the global module, for example after an integration update.
    resources = lovelace.resources
    await resources.async_get_info()
    existing = next(
        (resource for resource in resources.async_items()
         if resource.get("url", "").split("?", 1)[0] == _CHART_PATH),
        None,
    )
    if isinstance(resources, ResourceStorageCollection):
        if existing is None:
            await resources.async_create_item({"url": _CHART_RESOURCE, "res_type": "module"})
        elif existing["url"] != _CHART_RESOURCE:
            await resources.async_update_item(existing["id"], {"url": _CHART_RESOURCE})
    elif existing is None:
        resources.async_items().append({
            "id": "keba-p40-session-chart", "url": _CHART_RESOURCE, "type": "module"
        })
    else:
        existing["url"] = _CHART_RESOURCE


async def async_remove_dashboard_assets(hass):
    lovelace = hass.data.get(LOVELACE_DATA)
    if lovelace is None:
        return
    resources = lovelace.resources
    await resources.async_get_info()
    for resource in list(resources.async_items()):
        if resource.get("url") != _CHART_RESOURCE:
            continue
        if isinstance(resources, ResourceStorageCollection):
            await resources.async_delete_item(resource["id"])
        else:
            resources.async_items().remove(resource)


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
