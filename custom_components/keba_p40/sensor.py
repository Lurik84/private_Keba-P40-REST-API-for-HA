from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorStateClass,
)
from homeassistant.const import EntityCategory, UnitOfElectricCurrent, UnitOfElectricPotential
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .session_metrics import measurement


async def async_setup_entry(hass, entry, async_add_entities):
    coordinator = hass.data[DOMAIN][entry.entry_id]

    async_add_entities([
        KebaSerialNumSensor(coordinator, entry),
        KebaStateSensor(coordinator, entry),
        KebaChargingControlSensor(coordinator, entry),
        KebaPhaseSelectionSensor(coordinator, entry),
        KebaActivePhasesSensor(coordinator, entry),
        KebaOfferedCurrentSensor(coordinator, entry),
        KebaDiagnosticsSensor(coordinator, entry),
        KebaHistorySensor(coordinator.history, entry),
        KebaSessionMetricsSensor(coordinator, entry),
        KebaPVState(coordinator, entry),
        KebaLeistungsfaktSensor(coordinator, entry),
        KebaPowerSensor(coordinator, entry),
        KebaEnergySensor(coordinator, entry),
        KebaTempSensor(coordinator, entry),
        # Neue Phasensensoren (Spannung)
        KebaVoltageL1Sensor(coordinator, entry),
        KebaVoltageL2Sensor(coordinator, entry),
        KebaVoltageL3Sensor(coordinator, entry),
        # Neue Phasensensoren (Strom)
        KebaCurrentL1Sensor(coordinator, entry),
        KebaCurrentL2Sensor(coordinator, entry),
        KebaCurrentL3Sensor(coordinator, entry),
    ])


class BaseSensor(CoordinatorEntity, SensorEntity):
    def __init__(self, coordinator, entry):
        super().__init__(coordinator)
        self.entry = entry

    @property
    def wb(self):
        data = self.coordinator.data or {}
        wallboxes = data.get("wallboxes") or []
        return wallboxes[0] if wallboxes else {}

    @property
    def meter(self):
        meter = self.wb.get("meter")
        return meter if isinstance(meter, dict) else {}

    @property
    def available(self):
        return super().available and bool(self.wb)

    @property
    def device_info(self):
        return {
            "identifiers": {(DOMAIN, self.entry.entry_id)},
            "name": "KEBA P40 Wallbox",
            "manufacturer": "KEBA",
            "model": "KeContact P40",
        }

    def _get_line_data(self, phase_name: str) -> dict:
        """Hilfsfunktion, um die Daten einer bestimmten Phase (L1, L2, L3) zu extrahieren."""
        lines = self.meter.get("lines") or []
        for line in lines:
            if isinstance(line, dict) and line.get("socketPhase") == phase_name:
                return line
        return {}


class KebaHistorySensor(BaseSensor):
    _attr_name = "Wallbox Ladehistorie"
    _attr_icon = "mdi:history"
    _unrecorded_attributes = frozenset({"sessions", "active_session", "month_summary"})

    def __init__(self, coordinator, entry):
        super().__init__(coordinator, entry)
        self._attr_unique_id = f"{entry.entry_id}_charging_history"

    @property
    def available(self):
        return self.coordinator.last_update_success and self.coordinator.data is not None

    @property
    def native_value(self):
        data = self.coordinator.data
        return len(data["sessions"]) if data is not None else None

    @property
    def extra_state_attributes(self):
        return dict(self.coordinator.data or {})


class KebaSessionMetricsSensor(BaseSensor):
    _attr_name = "Wallbox Sitzungsauswertung"
    _attr_icon = "mdi:chart-line"
    _unrecorded_attributes = frozenset({"active_curve", "completed_curves"})

    def __init__(self, coordinator, entry):
        super().__init__(coordinator, entry)
        self._attr_unique_id = f"{entry.entry_id}_session_metrics"

    @property
    def native_value(self):
        return "Laufend" if self.coordinator.wallbox.get("sessionActive") else "Bereit"

    @property
    def extra_state_attributes(self):
        return self.coordinator.metrics.attributes


class KebaActivePhasesSensor(BaseSensor):
    _attr_name = "Wallbox Aktive Ladephasen"
    _attr_icon = "mdi:sine-wave"

    def __init__(self, coordinator, entry):
        super().__init__(coordinator, entry)
        self._attr_unique_id = f"{entry.entry_id}_active_phases"

    @property
    def native_value(self):
        lines = self.meter.get("lines") or []
        measured = {
            line["socketPhase"]: line["current"]
            for line in lines
            if isinstance(line, dict) and line.get("socketPhase") in ("L1", "L2", "L3")
            and isinstance(line.get("current"), (int, float))
        }
        return sum(current > 500 for current in measured.values()) if measured else None


class KebaOfferedCurrentSensor(BaseSensor):
    _attr_name = "Wallbox Angebotener Ladestrom"
    _attr_device_class = SensorDeviceClass.CURRENT
    _attr_native_unit_of_measurement = UnitOfElectricCurrent.AMPERE
    _attr_state_class = SensorStateClass.MEASUREMENT

    def __init__(self, coordinator, entry):
        super().__init__(coordinator, entry)
        self._attr_unique_id = f"{entry.entry_id}_offered_current"

    @property
    def native_value(self):
        current = self.meter.get("currentOffered")
        return current / 1_000 if isinstance(current, (int, float)) else None


class KebaDiagnosticsSensor(BaseSensor):
    _attr_name = "Wallbox Firmware"
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, coordinator, entry):
        super().__init__(coordinator, entry)
        self._attr_unique_id = f"{entry.entry_id}_firmware"

    @property
    def native_value(self):
        return self.wb.get("firmwareVersion")

    @property
    def extra_state_attributes(self):
        return {
            "modell": self.wb.get("model"),
            "max_phasen": self.wb.get("maxPhases"),
            "fehlercode": self.wb.get("errorCode"),
            "autorisierung_aktiv": self.wb.get("authorizationEnabled"),
            "sitzung_aktiv": self.wb.get("sessionActive"),
        }


class KebaSerialNumSensor(BaseSensor):
    def __init__(self, coordinator, entry):
        super().__init__(coordinator, entry)
        self._attr_unique_id = f"{entry.entry_id}_serialNumber"
        self._attr_name = "Wallbox Seriennummer"

    @property
    def native_value(self):
        return self.wb.get("serialNumber", "unknown")


class KebaStateSensor(BaseSensor):
    def __init__(self, coordinator, entry):
        super().__init__(coordinator, entry)
        self._attr_unique_id = f"{entry.entry_id}_state"
        self._attr_name = "Wallbox Status"

    @property
    def native_value(self):
        return self.wb.get("state", "unknown")


class KebaChargingControlSensor(BaseSensor):
    _attr_name = "Wallbox Ladesteuerung"

    def __init__(self, coordinator, entry):
        super().__init__(coordinator, entry)
        self._attr_unique_id = f"{entry.entry_id}_charging_control"

    @property
    def available(self):
        return self.coordinator.last_update_success and bool(self.wb)

    @property
    def native_value(self):
        progress = self.coordinator.charging_progress
        if progress is not None:
            return progress

        state = self.wb.get("state")
        if state == "SUSPENDED":
            return "Laden pausiert"
        if state == "CHARGING":
            if self.coordinator.charging_power_budget == 0:
                return "Ladepause angefordert"
            return "Lädt"
        return "Bereit" if state in ("IDLE", "READY_FOR_CHARGING") else state


class KebaPhaseSelectionSensor(BaseSensor):
    _attr_name = "Wallbox Phasenauswahl"
    _attr_icon = "mdi:sine-wave"

    def __init__(self, coordinator, entry):
        super().__init__(coordinator, entry)
        self._attr_unique_id = f"{entry.entry_id}_phase_selection"

    @property
    def available(self):
        return self.coordinator.last_update_success and bool(self.wb)

    @property
    def native_value(self):
        # Zeigt die zuletzt angeforderte Auswahl. Nach einem Neustart
        # dient der von der Box gemeldete Wert als Ausgangspunkt.
        phases = self.coordinator.requested_phases or self.coordinator.reported_phases
        return {1: "1-phasig", 3: "3-phasig"}.get(phases)

    @property
    def extra_state_attributes(self):
        return {
            "gemeldete_phasen": self.coordinator.reported_phases,
            "phase_used": self.wb.get("phaseUsed"),
        }


class KebaPVState(BaseSensor):
    def __init__(self, coordinator, entry):
        super().__init__(coordinator, entry)
        self._attr_unique_id = f"{entry.entry_id}_pv_status"
        self._attr_name = "Wallbox PV Status"

    @property
    def native_value(self):
        return self.coordinator.data.get("pvstatus", {}).get("pvStatus", "unknown")


class KebaLeistungsfaktSensor(BaseSensor):
    def __init__(self, coordinator, entry):
        super().__init__(coordinator, entry)
        self._attr_unique_id = f"{entry.entry_id}_totalPowerFactor"
        self._attr_name = "Wallbox Leistungsfaktor"
        self._attr_native_unit_of_measurement = "%"
        self._attr_device_class = SensorDeviceClass.POWER_FACTOR
        self._attr_state_class = SensorStateClass.MEASUREMENT

    @property
    def native_value(self):
        value = measurement(self.meter.get("totalPowerFactor"))
        return value / 10 if value is not None else None


class KebaPowerSensor(BaseSensor):
    def __init__(self, coordinator, entry):
        super().__init__(coordinator, entry)
        self._attr_unique_id = f"{entry.entry_id}_power"
        self._attr_name = "Wallbox Leistung"
        self._attr_native_unit_of_measurement = "kW"
        self._attr_device_class = SensorDeviceClass.POWER
        self._attr_state_class = SensorStateClass.MEASUREMENT

    @property
    def native_value(self):
        value = measurement(self.meter.get("totalActivePower"))
        if value is not None:
            return value / 1_000_000
        return 0 if self.wb.get("state") == "SUSPENDED" else None


class KebaEnergySensor(BaseSensor):
    def __init__(self, coordinator, entry):
        super().__init__(coordinator, entry)
        self._attr_unique_id = f"{entry.entry_id}_energy"
        self._attr_name = "Wallbox Energie"
        self._attr_native_unit_of_measurement = "kWh"
        self._attr_device_class = SensorDeviceClass.ENERGY
        self._attr_state_class = SensorStateClass.TOTAL_INCREASING

    @property
    def native_value(self):
        value = measurement(self.meter.get("meterValue"))
        return value / 1_000_000 if value is not None else None


class KebaTempSensor(BaseSensor):
    def __init__(self, coordinator, entry):
        super().__init__(coordinator, entry)
        self._attr_unique_id = f"{entry.entry_id}_temp"
        self._attr_name = "Wallbox Temperatur"
        self._attr_native_unit_of_measurement = "°C"
        self._attr_device_class = SensorDeviceClass.TEMPERATURE

    @property
    def native_value(self):
        value = self.meter.get("temperature")
        if value is None:
            return None
        return value / 100


# ==============================================================================
# SPANNUNGSSENSOREN (VOLTAGE)
# ==============================================================================

class KebaVoltageL1Sensor(BaseSensor):
    def __init__(self, coordinator, entry):
        super().__init__(coordinator, entry)
        self._attr_unique_id = f"{entry.entry_id}_voltage_l1"
        self._attr_name = "Wallbox Spannung L1"
        self._attr_native_unit_of_measurement = UnitOfElectricPotential.VOLT
        self._attr_device_class = SensorDeviceClass.VOLTAGE
        self._attr_state_class = SensorStateClass.MEASUREMENT

    @property
    def native_value(self):
        line = self._get_line_data("L1")
        return line.get("voltage")


class KebaVoltageL2Sensor(BaseSensor):
    def __init__(self, coordinator, entry):
        super().__init__(coordinator, entry)
        self._attr_unique_id = f"{entry.entry_id}_voltage_l2"
        self._attr_name = "Wallbox Spannung L2"
        self._attr_native_unit_of_measurement = UnitOfElectricPotential.VOLT
        self._attr_device_class = SensorDeviceClass.VOLTAGE
        self._attr_state_class = SensorStateClass.MEASUREMENT

    @property
    def native_value(self):
        line = self._get_line_data("L2")
        return line.get("voltage")


class KebaVoltageL3Sensor(BaseSensor):
    def __init__(self, coordinator, entry):
        super().__init__(coordinator, entry)
        self._attr_unique_id = f"{entry.entry_id}_voltage_l3"
        self._attr_name = "Wallbox Spannung L3"
        self._attr_native_unit_of_measurement = UnitOfElectricPotential.VOLT
        self._attr_device_class = SensorDeviceClass.VOLTAGE
        self._attr_state_class = SensorStateClass.MEASUREMENT

    @property
    def native_value(self):
        line = self._get_line_data("L3")
        return line.get("voltage")


# ==============================================================================
# STROMSENSOREN (CURRENT)
# ==============================================================================

class KebaCurrentL1Sensor(BaseSensor):
    def __init__(self, coordinator, entry):
        super().__init__(coordinator, entry)
        self._attr_unique_id = f"{entry.entry_id}_current_l1"
        self._attr_name = "Wallbox Strom L1"
        self._attr_native_unit_of_measurement = UnitOfElectricCurrent.AMPERE
        self._attr_device_class = SensorDeviceClass.CURRENT
        self._attr_state_class = SensorStateClass.MEASUREMENT

    @property
    def native_value(self):
        line = self._get_line_data("L1")
        value = line.get("current")
        return (value / 1000) if value is not None else None


class KebaCurrentL2Sensor(BaseSensor):
    def __init__(self, coordinator, entry):
        super().__init__(coordinator, entry)
        self._attr_unique_id = f"{entry.entry_id}_current_l2"
        self._attr_name = "Wallbox Strom L2"
        self._attr_native_unit_of_measurement = UnitOfElectricCurrent.AMPERE
        self._attr_device_class = SensorDeviceClass.CURRENT
        self._attr_state_class = SensorStateClass.MEASUREMENT

    @property
    def native_value(self):
        line = self._get_line_data("L2")
        value = line.get("current")
        return (value / 1000) if value is not None else None


class KebaCurrentL3Sensor(BaseSensor):
    def __init__(self, coordinator, entry):
        super().__init__(coordinator, entry)
        self._attr_unique_id = f"{entry.entry_id}_current_l3"
        self._attr_name = "Wallbox Strom L3"
        self._attr_native_unit_of_measurement = UnitOfElectricCurrent.AMPERE
        self._attr_device_class = SensorDeviceClass.CURRENT
        self._attr_state_class = SensorStateClass.MEASUREMENT

    @property
    def native_value(self):
        line = self._get_line_data("L3")
        value = line.get("current")
        return (value / 1000) if value is not None else None
