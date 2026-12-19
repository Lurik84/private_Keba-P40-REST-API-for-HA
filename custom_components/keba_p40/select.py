from homeassistant.components.select import SelectEntity
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import CHARGING_MODE_BUDGETS, DOMAIN


async def async_setup_entry(hass, entry, async_add_entities):
    coordinator = hass.data[DOMAIN][entry.entry_id]

    async_add_entities([
        KebaChargingModeSelect(coordinator, entry),
        KebaPhaseSelect(coordinator, entry),
        KebaRfidSelect(coordinator.history, entry),
    ])


class KebaPhaseSelect(CoordinatorEntity, SelectEntity):
    def __init__(self, coordinator, entry):
        super().__init__(coordinator)

        self.entry = entry

        self._attr_unique_id = f"{entry.entry_id}_phase_select"
        self._attr_name = "Wallbox Phasen"

        self._attr_options = [
            "1-phasig",
            "3-phasig",
        ]

    @property
    def current_option(self):
        # Nach einer Auswahl zeigt HA den zuletzt angeforderten Modus.
        phases = self.coordinator.requested_phases or self.coordinator.reported_phases
        return {1: "1-phasig", 3: "3-phasig"}.get(phases)

    async def async_select_option(self, option: str):
        await self.coordinator.set_phases({"1-phasig": 1, "3-phasig": 3}[option])

    @property
    def available(self):
        return super().available and bool(self.coordinator.wallbox)

    @property
    def device_info(self):
        return {
            "identifiers": {(DOMAIN, self.entry.entry_id)},
            "name": "KEBA P40 Wallbox",
            "manufacturer": "KEBA",
            "model": "KeContact P40",
        }



class KebaChargingModeSelect(CoordinatorEntity, SelectEntity):
    _attr_name = "Wallbox Lademodus"
    _attr_icon = "mdi:ev-station"
    _attr_options = list(CHARGING_MODE_BUDGETS)

    def __init__(self, coordinator, entry):
        super().__init__(coordinator)
        self._attr_unique_id = f"{entry.entry_id}_charging_mode"
        self._attr_device_info = {
            "identifiers": {(DOMAIN, entry.entry_id)},
            "name": "KEBA P40 Wallbox",
            "manufacturer": "KEBA",
            "model": "KeContact P40",
        }

    @property
    def current_option(self):
        return self.coordinator.charging_mode

    async def async_select_option(self, option: str):
        await self.coordinator.set_charging_mode(option)


class KebaRfidSelect(CoordinatorEntity, SelectEntity):
    _attr_name = "RFID-Testkarte"
    _attr_icon = "mdi:card-account-details-outline"

    def __init__(self, history, entry):
        super().__init__(history)
        self._attr_unique_id = f"{entry.entry_id}_rfid_test_card"
        self._attr_device_info = {
            "identifiers": {(DOMAIN, entry.entry_id)},
            "name": "KEBA P40 Wallbox",
            "manufacturer": "KEBA",
            "model": "KeContact P40",
        }

    @property
    def available(self):
        return bool(self.coordinator.card_options)

    @property
    def options(self):
        return list(self.coordinator.card_options)

    @property
    def current_option(self):
        return next(
            (label for label, token in self.coordinator.card_options.items()
             if token == self.coordinator.selected_card),
            None,
        )

    async def async_select_option(self, option):
        token = self.coordinator.card_options.get(option)
        if token is None:
            raise HomeAssistantError("Diese RFID-Testkarte ist nicht verfügbar")
        self.coordinator.selected_card = token
        self.coordinator.async_update_listeners()
