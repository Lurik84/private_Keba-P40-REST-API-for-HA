"""Home Assistant actions, including admin-only operations with raw RFID codes."""

import voluptuous as vol
from homeassistant.core import SupportsResponse, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.service import async_register_admin_service
from homeassistant.helpers.update_coordinator import UpdateFailed

from .const import DOMAIN, MAX_THREE_PHASE_CURRENT_MA, MIN_CURRENT_MA

_DEVICE_SCHEMA = vol.Schema({vol.Optional("device_id"): str})


def _resolve_coordinator(hass, device_id):
    entries = hass.data.get(DOMAIN, {})
    if device_id:
        device = dr.async_get(hass).async_get(device_id)
        matches = [
            coordinator for entry_id, coordinator in entries.items()
            if device and (DOMAIN, entry_id) in device.identifiers
        ]
    else:
        matches = list(entries.values())
    if len(matches) != 1:
        raise HomeAssistantError("Bitte genau eine eingerichtete KEBA-Wallbox auswählen")
    return matches[0]


@callback
def async_register_actions(hass):
    def coordinator(call):
        return _resolve_coordinator(hass, call.data.get("device_id"))

    async def list_rfid_cards(call):
        history = coordinator(call).history
        try:
            await history.async_refresh_cards()
        except UpdateFailed:
            if not history.cards:
                raise
            card_list_available = False
        else:
            card_list_available = True

        return {
            "wallbox_card_list_available": card_list_available,
            "cards": [{"code": token, **details} for token, details in sorted(history.cards.items())],
        }

    async def start_charging(call):
        await coordinator(call).start_charging(token_id=call.data.get("rfid_tag"))

    async def stop_charging(call):
        await coordinator(call).stop_charging()

    async def pause_charging(call):
        await coordinator(call).set_max_current(0)

    async def resume_charging(call):
        await coordinator(call).resume_charging(call.data.get("current_ma"))

    async def pv_boost(call):
        await coordinator(call).boost_native_pv(call.data["duration"])

    async def unlock_connector(call):
        await coordinator(call).unlock_connector()

    async_register_admin_service(
        hass, DOMAIN, "list_rfid_cards", list_rfid_cards,
        schema=_DEVICE_SCHEMA,
        supports_response=SupportsResponse.ONLY,
    )
    async_register_admin_service(
        hass, DOMAIN, "start_charging", start_charging,
        schema=_DEVICE_SCHEMA.extend({
            vol.Optional("rfid_tag"): vol.All(str, str.strip, vol.Length(min=1)),
        }),
    )
    hass.services.async_register(DOMAIN, "stop_charging", stop_charging, schema=_DEVICE_SCHEMA)
    hass.services.async_register(DOMAIN, "pause_charging", pause_charging, schema=_DEVICE_SCHEMA)
    hass.services.async_register(DOMAIN, "unlock_connector", unlock_connector, schema=_DEVICE_SCHEMA)
    hass.services.async_register(
        DOMAIN, "resume_charging", resume_charging, schema=_DEVICE_SCHEMA.extend({
            vol.Optional("current_ma"): vol.All(
                vol.Coerce(int), vol.Range(min=MIN_CURRENT_MA, max=MAX_THREE_PHASE_CURRENT_MA),
            ),
        }),
    )
    hass.services.async_register(
        DOMAIN, "pv_boost", pv_boost, schema=_DEVICE_SCHEMA.extend({
            vol.Optional("duration", default=1800): vol.All(vol.Coerce(int), vol.Range(min=0, max=43200)),
        }),
    )
