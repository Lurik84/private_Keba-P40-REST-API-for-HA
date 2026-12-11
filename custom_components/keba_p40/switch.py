from homeassistant.components.switch import SwitchEntity
from homeassistant.const import EntityCategory
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN


async def async_setup_entry(hass, entry, async_add_entities):
    coordinator = hass.data[DOMAIN][entry.entry_id]
    async_add_entities([
        KebaNativePvSwitch(coordinator, entry),
        KebaCableLockSwitch(coordinator, entry),
    ])


class KebaConfigSwitch(CoordinatorEntity, SwitchEntity):
    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, coordinator, entry, suffix):
        super().__init__(coordinator)
        self._attr_unique_id = f"{entry.entry_id}_{suffix}"
        self._attr_device_info = {"identifiers": {(DOMAIN, entry.entry_id)}}

    @property
    def available(self):
        return super().available and self.is_on is not None


class KebaNativePvSwitch(KebaConfigSwitch):
    _attr_name = "KEBA-internes PV-Laden"

    def __init__(self, coordinator, entry):
        super().__init__(coordinator, entry, "pv_enable")

    @property
    def is_on(self):
        return self.coordinator.native_pv_enabled

    async def async_turn_on(self, **kwargs):
        await self.coordinator.set_native_pv(True)

    async def async_turn_off(self, **kwargs):
        await self.coordinator.set_native_pv(False)


class KebaCableLockSwitch(KebaConfigSwitch):
    _attr_name = "Wallbox Kabel dauerhaft verriegeln"

    def __init__(self, coordinator, entry):
        super().__init__(coordinator, entry, "permanently_locked")

    @property
    def is_on(self):
        value = self.coordinator.wallbox.get("permanentlyLocked")
        return value if isinstance(value, bool) else None

    async def async_turn_on(self, **kwargs):
        await self.coordinator.set_connector_lock(True)

    async def async_turn_off(self, **kwargs):
        await self.coordinator.set_connector_lock(False)
