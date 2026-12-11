from homeassistant.components.button import ButtonEntity
from homeassistant.const import EntityCategory
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN


async def async_setup_entry(hass, entry, async_add_entities):
    coordinator = hass.data[DOMAIN][entry.entry_id]

    async_add_entities([
        KebaStartChargingButton(coordinator, entry),
        KebaRfidStartButton(coordinator, entry),
        KebaStopChargingButton(coordinator, entry),
        KebaPauseChargingButton(coordinator, entry),
        KebaResumeChargingButton(coordinator, entry),
        KebaUnlockConnectorButton(coordinator, entry),
        KebaNativePvBoostButton(coordinator, entry),
    ])


class BaseKebaButton(CoordinatorEntity, ButtonEntity):

    def __init__(self, coordinator, entry):
        super().__init__(coordinator)
        self.entry = entry

    @property
    def wallboxes(self):
        return (self.coordinator.data or {}).get("wallboxes") or []

    @property
    def serial(self):
        if not self.wallboxes:
            return None
        return self.wallboxes[0].get("serialNumber")

    @property
    def device_info(self):
        return {
            "identifiers": {(DOMAIN, self.entry.entry_id)},
            "name": "KEBA P40 Wallbox",
            "manufacturer": "KEBA",
            "model": "KeContact P40",
        }


class KebaStartChargingButton(BaseKebaButton):

    _attr_name = "Laden starten"

    def __init__(self, coordinator, entry):
        super().__init__(coordinator, entry)
        self._attr_unique_id = f"{entry.entry_id}_start_charging"

    async def async_press(self):
        if self.serial:
            await self.coordinator.start_charging()


class KebaStopChargingButton(BaseKebaButton):

    _attr_name = "Laden stoppen"

    def __init__(self, coordinator, entry):
        super().__init__(coordinator, entry)
        self._attr_unique_id = f"{entry.entry_id}_stop_charging"

    async def async_press(self):
        if self.serial:
            await self.coordinator.stop_charging()


class KebaPauseChargingButton(BaseKebaButton):

    _attr_name = "Laden pausieren"
    _attr_icon = "mdi:pause-circle"

    def __init__(self, coordinator, entry):
        super().__init__(coordinator, entry)
        self._attr_unique_id = f"{entry.entry_id}_pause_charging"

    async def async_press(self):
        if self.serial:
            await self.coordinator.set_max_current(0)


class KebaResumeChargingButton(BaseKebaButton):
    _attr_name = "Laden fortsetzen"
    _attr_icon = "mdi:play-circle"

    def __init__(self, coordinator, entry):
        super().__init__(coordinator, entry)
        self._attr_unique_id = f"{entry.entry_id}_resume_charging"

    @property
    def available(self):
        return super().available and self.coordinator.resume_available

    async def async_press(self):
        await self.coordinator.resume_charging()


class KebaRfidStartButton(BaseKebaButton):
    _attr_name = "Laden starten mit RFID (Test)"
    _attr_icon = "mdi:play-circle-outline"

    def __init__(self, coordinator, entry):
        super().__init__(coordinator, entry)
        self._attr_unique_id = f"{entry.entry_id}_rfid_test_start"

    async def async_added_to_hass(self):
        await super().async_added_to_hass()
        self.async_on_remove(
            self.coordinator.history.async_add_listener(self.async_write_ha_state)
        )

    @property
    def available(self):
        history = self.coordinator.history
        return super().available and bool(self.serial) and self.coordinator.rfid_test_code in history.cards

    async def async_press(self):
        await self.coordinator.start_charging_with_selected_card()


class KebaUnlockConnectorButton(BaseKebaButton):
    _attr_name = "Stecker entriegeln"
    _attr_icon = "mdi:ev-plug-type2"
    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, coordinator, entry):
        super().__init__(coordinator, entry)
        self._attr_unique_id = f"{entry.entry_id}_unlock_connector"

    async def async_press(self):
        await self.coordinator.unlock_connector()


class KebaNativePvBoostButton(BaseKebaButton):
    _attr_name = "KEBA-PV-Boost für 30 Minuten"
    _attr_icon = "mdi:flash"

    def __init__(self, coordinator, entry):
        super().__init__(coordinator, entry)
        self._attr_unique_id = f"{entry.entry_id}_pv_boost"

    @property
    def available(self):
        return super().available and self.coordinator.native_pv_enabled is True

    async def async_press(self):
        await self.coordinator.boost_native_pv()
