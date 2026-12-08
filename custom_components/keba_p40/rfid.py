"""Admin lookup for the complete RFID codes, without exposing them as states."""

import voluptuous as vol
from homeassistant.core import SupportsResponse, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.service import async_register_admin_service
from homeassistant.helpers.update_coordinator import UpdateFailed

from .const import DOMAIN


@callback
def async_register_rfid_actions(hass):
    async def list_rfid_cards(call):
        coordinators = hass.data.get(DOMAIN, {})
        device_id = call.data.get("device_id")
        if device_id:
            device = dr.async_get(hass).async_get(device_id)
            matches = [
                coordinator for entry_id, coordinator in coordinators.items()
                if device and (DOMAIN, entry_id) in device.identifiers
            ]
        else:
            matches = list(coordinators.values())

        if len(matches) != 1:
            raise HomeAssistantError("Bitte genau eine eingerichtete KEBA-Wallbox auswählen")
        history = matches[0].history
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

    async_register_admin_service(
        hass, DOMAIN, "list_rfid_cards", list_rfid_cards,
        schema=vol.Schema({vol.Optional("device_id"): str}),
        supports_response=SupportsResponse.ONLY,
    )
