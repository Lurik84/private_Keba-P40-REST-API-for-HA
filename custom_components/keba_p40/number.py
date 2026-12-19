from contextlib import suppress

from homeassistant.components.number import (
    NumberEntity,
    NumberMode,
)
from homeassistant.const import EntityCategory, PERCENTAGE, UnitOfPower
from homeassistant.helpers.update_coordinator import (
    CoordinatorEntity,
)

from .const import (
    CURRENT_STEP_MA,
    DOMAIN,
    MIN_CURRENT_MA,
)


async def async_setup_entry(
    hass,
    entry,
    async_add_entities,
):
    coordinator = hass.data[DOMAIN][entry.entry_id]

    async_add_entities([
        KebaMaxCurrentNumber(coordinator, entry),
        KebaChargingPowerNumber(coordinator, entry),
        KebaLedBrightnessNumber(coordinator, entry),
    ])


class KebaMaxCurrentNumber(
    CoordinatorEntity,
    NumberEntity,
):

    def __init__(self, coordinator, entry):
        super().__init__(coordinator)

        self.entry = entry

        self._attr_unique_id = (
            f"{entry.entry_id}_max_current"
        )

        self._attr_name = (
            "Wallbox Maximalstrom"
        )

        self._attr_native_min_value = MIN_CURRENT_MA
        self._attr_native_step = CURRENT_STEP_MA

        self._attr_native_unit_of_measurement = "mA"

    @property
    def native_max_value(self):
        return self.coordinator.current_limit

    @property
    def native_value(self):
        return self.coordinator.max_current

    async def async_set_native_value(
        self,
        value: float,
    ):

        await self.coordinator.set_max_current(
            int(value)
        )

    @property
    def available(self):
        return super().available and self.coordinator.max_current is not None

    @property
    def device_info(self):
        return {
            "identifiers": {
                (DOMAIN, self.entry.entry_id)
            },
            "name": "KEBA P40 Wallbox",
            "manufacturer": "KEBA",
            "model": "KeContact P40",
        }


class KebaChargingPowerNumber(CoordinatorEntity, NumberEntity):
    _attr_name = "Wallbox Ladeleistungsgrenze"
    _attr_native_unit_of_measurement = UnitOfPower.WATT
    _attr_native_min_value = 0
    _attr_native_step = 1
    _attr_mode = NumberMode.BOX

    def __init__(self, coordinator, entry):
        super().__init__(coordinator)
        self._attr_unique_id = f"{entry.entry_id}_charging_power_limit"
        self._attr_device_info = {
            "identifiers": {(DOMAIN, entry.entry_id)},
            "name": "KEBA P40 Wallbox",
            "manufacturer": "KEBA",
            "model": "KeContact P40",
        }

    @property
    def native_max_value(self):
        return self.coordinator.max_charging_power

    @property
    def native_value(self):
        budget = self.coordinator.charging_power_budget
        if budget is not None:
            return budget

        if (
            self.coordinator.charging_progress is None
            and self.coordinator.wallbox.get("state") == "SUSPENDED"
        ):
            return 0

        # Nach einem Neustart oder einer manuellen Phasenwahl ist kein
        # Wattbudget gesetzt. Dann zählt das von der Box gelesene Stromlimit.
        return self.coordinator.nominal_charging_power

    async def async_set_native_value(self, value: float):
        await self.coordinator.set_charging_power(int(value))


class KebaLedBrightnessNumber(CoordinatorEntity, NumberEntity):
    _attr_name = "Wallbox LED-Helligkeit"
    _attr_entity_category = EntityCategory.CONFIG
    _attr_mode = NumberMode.SLIDER
    _attr_native_min_value = 0
    _attr_native_max_value = 100
    _attr_native_step = 1
    _attr_native_unit_of_measurement = PERCENTAGE

    def __init__(self, coordinator, entry):
        super().__init__(coordinator)
        self._attr_unique_id = f"{entry.entry_id}_led_brightness"
        self._attr_device_info = {"identifiers": {(DOMAIN, entry.entry_id)}}

    async def async_added_to_hass(self):
        await super().async_added_to_hass()
        # HMI is read once when the entity is loaded.
        config = await self.coordinator._read_optional_json("/v2/configs/hmi")
        items = config.get("configs")
        if not isinstance(items, list):
            return
        for item in items:
            if isinstance(item, dict) and item.get("key") == "hmi_light_intensity":
                with suppress(KeyError, ValueError, TypeError, OverflowError):
                    self._attr_native_value = int(item["value"])
                break

    async def async_set_native_value(self, value):
        await self.coordinator.api.async_write("put", "/v2/configs/hmi", payload={
            "configs": [{"key": "hmi_light_intensity", "value": int(value)}],
        })
        self._attr_native_value = int(value)
        self.async_write_ha_state()
