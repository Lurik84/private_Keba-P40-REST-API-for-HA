from homeassistant.components.binary_sensor import BinarySensorDeviceClass, BinarySensorEntity
from homeassistant.const import EntityCategory
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .session_metrics import measurement


async def async_setup_entry(hass, entry, async_add_entities):
    coordinator = hass.data[DOMAIN][entry.entry_id]

    async_add_entities([
        KebaPlugSensor(coordinator, entry),
        KebaWallboxFlag(coordinator, entry, "session_active", "Ladesitzung aktiv", "sessionActive"),
        KebaWallboxFlag(
            coordinator, entry, "x2_active", "Wallbox X2-Kontakt aktiv", "x2active",
            category=EntityCategory.DIAGNOSTIC,
        ),
        KebaChargingSensor(coordinator, entry),
        KebaConnectivitySensor(coordinator, entry),
    ])


class BaseBinarySensor(CoordinatorEntity, BinarySensorEntity):
    def __init__(self, coordinator, entry):
        super().__init__(coordinator)
        self.entry = entry

    @property
    def wb(self):
        data = self.coordinator.data or {}
        wallboxes = data.get("wallboxes") or []
        return wallboxes[0] if wallboxes else {}

    @property
    def device_info(self):
        return {
            "identifiers": {(DOMAIN, self.entry.entry_id)},
            "name": "KEBA P40 Wallbox",
            "manufacturer": "KEBA",
            "model": "KeContact P40",
        }


class KebaPlugSensor(BaseBinarySensor):
    def __init__(self, coordinator, entry):
        super().__init__(coordinator, entry)
        self._attr_unique_id = f"{entry.entry_id}_plug"
        self._attr_name = "Fahrzeug verbunden"

    @property
    def is_on(self):
        return self.wb.get("vehiclePlugged", False)


class KebaWallboxFlag(BaseBinarySensor):
    def __init__(self, coordinator, entry, unique_id, name, key, *, category=None):
        super().__init__(coordinator, entry)
        self._attr_unique_id = f"{entry.entry_id}_{unique_id}"
        self._attr_name = name
        self._attr_entity_category = category
        self._key = key

    @property
    def is_on(self):
        value = self.wb.get(self._key)
        return value if isinstance(value, bool) else None


class KebaChargingSensor(BaseBinarySensor):
    _attr_name = "Wallbox lädt"
    _attr_device_class = BinarySensorDeviceClass.BATTERY_CHARGING

    def __init__(self, coordinator, entry):
        super().__init__(coordinator, entry)
        self._attr_unique_id = f"{entry.entry_id}_charging"

    @property
    def is_on(self):
        meter = self.wb.get("meter")
        power = measurement(meter.get("totalActivePower")) if isinstance(meter, dict) else None
        if power is not None:
            return power >= 100_000
        state = self.wb.get("state")
        return state == "CHARGING" if state is not None else None


class KebaConnectivitySensor(BaseBinarySensor):
    _attr_name = "Wallbox API erreichbar"
    _attr_device_class = BinarySensorDeviceClass.CONNECTIVITY
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, coordinator, entry):
        super().__init__(coordinator, entry)
        self._attr_unique_id = f"{entry.entry_id}_connectivity"

    @property
    def available(self):
        return True

    @property
    def is_on(self):
        return self.coordinator.last_update_success and bool(self.wb)
