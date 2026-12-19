from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorStateClass,
)
from homeassistant.const import (
    EntityCategory, UnitOfElectricCurrent, UnitOfElectricPotential, UnitOfEnergy, UnitOfTime,
)
from homeassistant.helpers.update_coordinator import CoordinatorEntity
from homeassistant.util import dt as dt_util

from .const import DOMAIN
from .session_metrics import measurement, meter_lines, phase_currents, power_kw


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
        KebaDiagnosticValue(
            coordinator, entry, "error_code", "Wallbox Fehlercode",
            lambda coordinator: coordinator.wallbox.get("errorCode"),
        ),
        KebaDiagnosticValue(
            coordinator, entry, "api_latency", "Wallbox API-Latenz",
            lambda coordinator: coordinator.status_latency_ms, unit=UnitOfTime.MILLISECONDS,
        ),
        KebaDiagnosticValue(
            coordinator, entry, "polling_interval", "Wallbox Abfrageintervall",
            lambda coordinator: coordinator.update_interval.total_seconds(), unit=UnitOfTime.SECONDS,
        ),
        KebaDiagnosticValue(
            coordinator, entry, "last_status_at", "Wallbox Letzter Statusabruf",
            lambda coordinator: coordinator.last_status_at, device_class=SensorDeviceClass.TIMESTAMP,
        ),
        *_balance_sensors(coordinator, entry),
        KebaHistorySensor(coordinator.history, entry),
        KebaSessionMetricsSensor(coordinator, entry),
        KebaLiveSessionEnergy(coordinator, entry),
        KebaLiveSessionDuration(coordinator, entry),
        KebaLiveSessionCard(coordinator, entry),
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
        for line in meter_lines(self.wb):
            if isinstance(line, dict) and line.get("socketPhase") == phase_name:
                return line
        return {}


def _balance_sensors(coordinator, entry):
    """Expose the same estimates as the dashboard for automations and history."""
    for key, name, unit, kind in (
        ("pv_w", "PV-Ladeleistung", "W", SensorDeviceClass.POWER),
        ("grid_w", "Netz-Ladeleistung", "W", SensorDeviceClass.POWER),
        ("pv_percent", "PV-Anteil", "%", None),
    ):
        yield KebaBalanceValue(coordinator, entry, "live", key, name, unit, kind)
    for period, label in (("session", "Sitzung"), ("month", "Monat"), ("year", "Jahr")):
        for key, name in (
            ("pv_kwh", "PV-Energie"), ("grid_kwh", "Netzenergie"),
            ("unknown_kwh", "Energie ohne Zuordnung"),
        ):
            yield KebaBalanceValue(
                coordinator, entry, period, key, f"{name} {label}", "kWh", SensorDeviceClass.ENERGY
            )
        yield KebaBalanceValue(
            coordinator, entry, period, "benefit_eur", f"PV-Mehrertrag {label}",
            "EUR", SensorDeviceClass.MONETARY,
        )
    yield KebaBalanceSensor(coordinator, entry)


class KebaBalanceValue(BaseSensor):
    def __init__(self, coordinator, entry, period, key, name, unit, kind):
        super().__init__(coordinator, entry)
        self._period = period
        self._key = key
        self._attr_unique_id = f"{entry.entry_id}_balance_{period}_{key}"
        self._attr_name = f"Wallbox {name}"
        self._attr_native_unit_of_measurement = unit
        self._attr_device_class = kind
        self._attr_suggested_display_precision = {"W": 0, "%": 1, "EUR": 2, "kWh": 3}[unit]
        if period == "live":
            self._attr_state_class = SensorStateClass.MEASUREMENT

    @property
    def native_value(self):
        metrics = self.coordinator.metrics
        if self._period == "live":
            return metrics.sample.live[self._key] if metrics.sample else None
        if self._period == "session":
            return (metrics.session or {}).get(self._key)
        balance = metrics.balance
        return balance[f"{self._period}s"][balance[self._period]][self._key]


class KebaBalanceSensor(BaseSensor):
    _attr_name = "Wallbox Energiebilanz"
    _attr_icon = "mdi:solar-power"
    _unrecorded_attributes = frozenset({"months", "years", "session"})

    def __init__(self, coordinator, entry):
        super().__init__(coordinator, entry)
        self._attr_unique_id = f"{entry.entry_id}_energy_balance"

    @property
    def native_value(self):
        sample = self.coordinator.metrics.sample
        if sample is None or not sample.source:
            return "Hauptzähler auswählen"
        if sample.grid is None:
            return "Netzwert fehlt oder ist veraltet"
        if sample.meter is None or sample.pv is None:
            return "KEBA-Messwert fehlt"
        return "Erfassung aktiv" if self.wb.get("sessionActive") else "Bereit"

    @property
    def extra_state_attributes(self):
        metrics = self.coordinator.metrics
        sample = metrics.sample
        return {
            **metrics.balance, "session": metrics.session,
            "dkv_ct": sample.dkv if sample else None, "feed_ct": sample.feed if sample else None,
        }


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
        active = self.coordinator.wallbox.get("sessionActive")
        if not isinstance(active, bool):
            return None
        return "Laufend" if active else "Bereit"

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
        measured = phase_currents(self.wb)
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
        current = measurement(self.meter.get("currentOffered"))
        return current / 1_000 if current is not None else None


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


class KebaDiagnosticValue(BaseSensor):
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, coordinator, entry, unique_id, name, value, *, unit=None, device_class=None):
        super().__init__(coordinator, entry)
        self._attr_unique_id = f"{entry.entry_id}_{unique_id}"
        self._attr_name = name
        self._attr_native_unit_of_measurement = unit
        self._attr_device_class = device_class
        self._value = value

    @property
    def native_value(self):
        return self._value(self.coordinator)


class BaseLiveSessionSensor(BaseSensor):
    @property
    def details(self):
        if self.wb.get("sessionActive") is True and self.coordinator.history.last_update_success:
            return self.coordinator.history.live_details or {}
        return {}


class KebaLiveSessionEnergy(BaseLiveSessionSensor):
    _attr_name = "Wallbox Energie der laufenden Sitzung"
    _attr_device_class = SensorDeviceClass.ENERGY
    _attr_native_unit_of_measurement = UnitOfEnergy.KILO_WATT_HOUR
    _attr_suggested_display_precision = 2

    def __init__(self, coordinator, entry):
        super().__init__(coordinator, entry)
        self._attr_unique_id = f"{entry.entry_id}_live_session_energy"

    @property
    def native_value(self):
        details = self.details
        start = details.get("starting_meter_mwh")
        current = measurement(self.meter.get("meterValue"))
        if start is not None and current is not None and current >= start:
            return round((current - start) / 1_000_000, 3)
        return details.get("energy_kwh")


class KebaLiveSessionDuration(BaseLiveSessionSensor):
    _attr_name = "Wallbox Dauer der laufenden Sitzung"
    _attr_device_class = SensorDeviceClass.DURATION
    _attr_native_unit_of_measurement = UnitOfTime.MINUTES

    def __init__(self, coordinator, entry):
        super().__init__(coordinator, entry)
        self._attr_unique_id = f"{entry.entry_id}_live_session_duration"

    @property
    def native_value(self):
        start = self.details.get("start")
        if start:
            elapsed = dt_util.utcnow() - dt_util.parse_datetime(start)
            return round(max(0, elapsed.total_seconds()) / 60, 1)
        return self.details.get("duration_min")


class KebaLiveSessionCard(BaseLiveSessionSensor):
    _attr_name = "Wallbox Karte der laufenden Sitzung"

    def __init__(self, coordinator, entry):
        super().__init__(coordinator, entry)
        self._attr_unique_id = f"{entry.entry_id}_live_session_card"

    @property
    def native_value(self):
        return self.details.get("card")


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
    def extra_state_attributes(self):
        return {
            "sitzung_beendet": (
                self.coordinator.connection_had_session
                and self.wb.get("vehiclePlugged") is True
                and self.wb.get("sessionActive") is False
            ),
            "vorgang": self.coordinator.charging_progress,
        }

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
        return power_kw(self.wb)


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
        value = measurement(self.meter.get("temperature"))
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
        return measurement(line.get("voltage"))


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
        return measurement(line.get("voltage"))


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
        return measurement(line.get("voltage"))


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
        value = measurement(line.get("current"))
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
        value = measurement(line.get("current"))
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
        value = measurement(line.get("current"))
        return (value / 1000) if value is not None else None
