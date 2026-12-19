import asyncio
import logging
import time
from dataclasses import dataclass
from datetime import timedelta

from aiohttp import ClientError
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import ConfigEntryAuthFailed, HomeAssistantError
from homeassistant.util import dt as dt_util
from homeassistant.helpers.update_coordinator import (
    DataUpdateCoordinator,
    UpdateFailed,
)
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .api import KebaApi
from .const import (
    CHARGING_MODE_BUDGETS,
    CHARGING_MODE_DIRECT,
    CONF_CHARGING_MODE,
    CONF_ACTIVE_INTERVAL,
    CONF_IDLE_INTERVAL,
    CONF_DETAIL_INTERVAL,
    CONF_DEFAULT_RFID,
    CONF_REST_TIMEOUT,
    CONF_ENABLE_20_A_SINGLE_PHASE,
    CONF_ENABLE_22_KW,
    CURRENT_STEP_MA,
    DIRECT_CHARGING_POWER_W,
    DIRECT_NOMINAL_POWER_W,
    DOMAIN,
    MAX_CURRENT_MA,
    MAX_SINGLE_PHASE_CURRENT_MA,
    MAX_THREE_PHASE_CURRENT_MA,
    MIN_CURRENT_MA,
    NOMINAL_VOLTAGE,
    NETWORK_OPTIONS,
    PHASE_COUNTS,
)
from .dashboard import async_register_dashboard, async_register_dashboard_assets
from .history import KebaHistoryCoordinator
from .session_metrics import KebaSessionMetrics, current_from_configs, phase_currents
from .rfid import async_register_actions
from .migrations import async_run_migrations

PHASE_SWITCH_TIMEOUT = 30
CURRENT_SETTLE_SECONDS = 10
PHASE_SWITCH_SETTLE_SECONDS = 30
IDLE_RETRY_SECONDS = 1800
PLATFORMS = ["sensor", "binary_sensor", "select", "number", "button", "switch"]

_LOGGER = logging.getLogger(__name__)


@dataclass(frozen=True)
class PausedCharge:
    session_id: str | int
    phases: int
    current: int
    watts: int


def charging_target(
    watts: int, single_phase_max: int, three_phase_max: int, current_phases: int | None
) -> tuple[int | None, int]:
    """Wähle die höchste nominale Stufe innerhalb des Wattbudgets."""
    if watts * 1_000 < NOMINAL_VOLTAGE * MIN_CURRENT_MA:
        return None, 0

    # Die runden Profilangaben 11 und 22 kW stehen für ihre
    # Nennleistung bei 230 V. Das kurze Intervall bleibt monoton.
    for label_w, rated_current in ((11_000, MAX_CURRENT_MA), (22_000, MAX_THREE_PHASE_CURRENT_MA)):
        rated_w = 3 * NOMINAL_VOLTAGE * rated_current // 1_000
        if rated_current <= three_phase_max and label_w <= watts < rated_w:
            watts = rated_w
            break

    candidates = []
    for phases, limit in ((1, single_phase_max), (3, three_phase_max)):
        steps = watts * 1_000 // (phases * NOMINAL_VOLTAGE * CURRENT_STEP_MA)
        current = min(limit, steps * CURRENT_STEP_MA)
        if current >= MIN_CURRENT_MA:
            # Bei gleicher Leistung auf der aktuellen Phase bleiben.
            candidates.append((phases * current, phases == current_phases, phases, current))

    _, _, phases, current = max(candidates)
    return phases, current


async def async_setup(hass: HomeAssistant, config: dict):
    async_register_actions(hass)
    try:
        await async_register_dashboard_assets(hass)
    except Exception:
        _LOGGER.exception("KEBA-Dashboard-Karten konnten nicht registriert werden")
    return True


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry):
    async_run_migrations(hass, entry)

    coordinator = KebaCoordinator(hass, entry)
    await coordinator.metrics.async_load()

    await coordinator.async_config_entry_first_refresh()

    hass.data.setdefault(DOMAIN, {})
    hass.data[DOMAIN][entry.entry_id] = coordinator

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    entry.async_on_unload(coordinator.history.async_add_listener(coordinator.match_session_metrics))
    coordinator.history.async_start_monitoring(entry)
    entry.async_on_unload(coordinator.async_add_listener(coordinator.observe_charging_mode))
    coordinator.observe_charging_mode()

    try:
        await async_register_dashboard(hass, entry)
    except Exception:
        _LOGGER.exception("KEBA-Dashboard konnte nicht registriert werden")

    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry):
    unload_ok = await hass.config_entries.async_unload_platforms(
        entry,
        PLATFORMS,
    )

    if unload_ok:
        coordinator = hass.data[DOMAIN].pop(entry.entry_id)
        await coordinator.metrics.async_save()

    return unload_ok


class KebaCoordinator(DataUpdateCoordinator):

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry):
        self.entry = entry
        self.poll_settings = {
            key: entry.options.get(key, default)
            for key, (default, _, _) in NETWORK_OPTIONS.items()
        }
        self.api = KebaApi(async_get_clientsession(hass), entry.data, self.poll_settings[CONF_REST_TIMEOUT])
        self._details_requested = True
        self._last_details_read = 0
        self._idle_retry_at: dict[str, float] = {}
        self._polling_active = False
        self.last_status_at = None
        self.status_latency_ms = None
        self._charging_lock = asyncio.Lock()
        self._paused_charge: PausedCharge | None = None
        self.default_rfid = entry.options.get(CONF_DEFAULT_RFID)
        self._was_ready_for_session = False
        self.charging_power_budget = None
        self.requested_phases = None
        self.charging_progress = None
        # None nach Neustart: Ein bereits gestecktes Auto könnte zuvor geladen haben.
        self.connection_had_session: bool | None = None
        self.history = KebaHistoryCoordinator(hass, self)
        self.metrics = KebaSessionMetrics(hass, entry.entry_id)
        self.single_phase_max = (
            MAX_SINGLE_PHASE_CURRENT_MA
            if entry.options.get(CONF_ENABLE_20_A_SINGLE_PHASE)
            else MAX_CURRENT_MA
        )
        self.three_phase_max = (
            MAX_THREE_PHASE_CURRENT_MA if entry.options.get(CONF_ENABLE_22_KW)
            else MAX_CURRENT_MA
        )

        super().__init__(
            hass,
            _LOGGER,
            name="keba_p40",
            config_entry=entry,
            update_interval=timedelta(seconds=self.poll_settings[CONF_IDLE_INTERVAL]),
        )

    async def async_refresh(self):
        """Refresh status and details for a manual action or an explicit update."""
        self._details_requested = True
        await super().async_refresh()

    async def set_poll_settings(self, settings):
        if settings != self.poll_settings:
            self.poll_settings = settings
            self.api.timeout = settings[CONF_REST_TIMEOUT]
            await self.async_refresh()

    async def _read_optional_json(self, path):
        try:
            return await self.api.async_read_json(path)
        except (UpdateFailed, ConfigEntryAuthFailed) as err:
            _LOGGER.debug("Optionale KEBA-Abfrage fehlgeschlagen: %s", err)
            return {}

    def _track_detail_result(self, key, success):
        """Retry just the missing detail at the next idle poll, then back off."""
        if success:
            self._idle_retry_at.pop(key, None)
        elif key not in self._idle_retry_at:
            self._idle_retry_at[key] = 0
        else:
            self._idle_retry_at[key] = time.monotonic() + IDLE_RETRY_SECONDS

    async def _async_update_data(self):
        started = time.monotonic()
        data = await self.api.async_read_json("/v2/wallboxes")
        wallboxes = data.get("wallboxes")
        if not isinstance(wallboxes, list):
            raise UpdateFailed("KEBA lieferte keine gültige Wallbox-Liste")
        wallboxes = [wallbox for wallbox in wallboxes if isinstance(wallbox, dict)]
        if not wallboxes or not wallboxes[0].get("serialNumber"):
            raise UpdateFailed("KEBA lieferte keine verfügbare Wallbox")
        self.status_latency_ms = round((time.monotonic() - started) * 1_000)

        wallbox = wallboxes[0]
        # Sample the HA meter together with KEBA, before optional REST requests.
        sampled_at = int(time.time())
        sample = self.metrics.snapshot(wallbox, self.entry.options, sampled_at)
        session_active = wallbox.get("sessionActive")
        active = session_active is True or (
            session_active is None and wallbox.get("state") in ("CHARGING", "SUSPENDED")
        )
        # Bei geschlossenem Dashboard weiter beobachten. Eine beendete
        # Sitzung gilt nur bis zum nächsten beobachteten Abstecken.
        if wallbox.get("vehiclePlugged") is False:
            self.connection_had_session = False
        elif active and wallbox.get("vehiclePlugged") is True:
            self.connection_had_session = True
        interval_key = CONF_ACTIVE_INTERVAL if active else CONF_IDLE_INTERVAL
        self.update_interval = timedelta(seconds=self.poll_settings[interval_key])

        previous = self.data or {}
        configs = previous.get("configs", [])
        pv_data = previous.get("pvstatus", {})
        now = time.monotonic()
        read_both = self._details_requested or active != self._polling_active or (
            active and now >= self._last_details_read + self.poll_settings[CONF_DETAIL_INTERVAL]
        )
        if read_both:
            self._details_requested = False
            self._last_details_read = now
        # No new timers or calls during normal idle operation.
        retry = set() if active else {key for key, due in self._idle_retry_at.items() if now >= due}
        if read_both or "configs" in retry:
            configs_data = await self._read_optional_json("/v2/configs/lmgmt")
            configs = configs_data.get("configs")
            configs = (
                [item for item in configs if isinstance(item, dict)] if isinstance(configs, list) else []
            )
            self._track_detail_result("configs", current_from_configs(configs) is not None)
        if read_both or "pvstatus" in retry:
            pv_data = await self._read_optional_json("/v2/configs/lmgmt/pvstatus")
            self._track_detail_result("pvstatus", "pvStatus" in pv_data)
        self._polling_active = active

        if session_active is False:
            self._paused_charge = None
        self.metrics.observe(
            wallbox, configs, self.requested_phases,
            now=sampled_at, sample=sample,
            interrupted=not self.last_update_success,
            poll_interval=self.poll_settings[CONF_ACTIVE_INTERVAL],
        )
        self.last_status_at = dt_util.utcnow()
        return {"wallboxes": wallboxes, "configs": configs, "pvstatus": pv_data}

    def match_session_metrics(self):
        if self.history.last_update_success and self.history.data:
            self.metrics.match_completed(self.history.data["sessions"])
        self.async_update_listeners()


    @property
    def wallbox(self):
        wallboxes = (self.data or {}).get("wallboxes") or []
        return wallboxes[0] if wallboxes else {}

    @property
    def reported_phases(self):
        return PHASE_COUNTS.get(self.wallbox.get("phaseUsed"))

    @property
    def max_current(self):
        return current_from_configs((self.data or {}).get("configs") or [])

    @property
    def native_pv_enabled(self):
        for config in (self.data or {}).get("configs") or []:
            if config.get("key") == "pv_enable":
                value = config.get("value")
                if isinstance(value, bool):
                    return value
                if str(value).lower() in ("true", "1", "false", "0"):
                    return str(value).lower() in ("true", "1")
        return None

    def _require_ha_control(self, *, pause=False):
        if self.native_pv_enabled is True:
            raise HomeAssistantError("Deaktiviere das interne KEBA-PV-Laden für die HA-Ladesteuerung")
        if not self.last_update_success or (not pause and self.max_current is None):
            raise HomeAssistantError("Wallbox oder Stromlimit momentan nicht verfügbar")

    @property
    def selected_phases(self):
        return self.requested_phases or self.reported_phases

    @property
    def nominal_charging_power(self):
        current = self.max_current
        phases = self.selected_phases
        if current == 0:
            return 0
        if current is None or current < 0 or phases is None:
            return None
        return phases * NOMINAL_VOLTAGE * current // 1_000

    @property
    def max_charging_power(self):
        if self.charging_mode == CHARGING_MODE_DIRECT:
            return DIRECT_NOMINAL_POWER_W
        return 3 * NOMINAL_VOLTAGE * self.three_phase_max // 1_000

    @staticmethod
    def _phase_current_limit(phases, single_phase_max, three_phase_max):
        if phases == 3:
            return three_phase_max
        if phases == 1:
            return single_phase_max
        # Falls der Phasenmodus fehlt, gilt die niedrigere Grenze.
        return min(single_phase_max, three_phase_max)

    @property
    def current_limit(self):
        if self.charging_mode == CHARGING_MODE_DIRECT:
            return MAX_CURRENT_MA
        return self._phase_current_limit(
            self.selected_phases, self.single_phase_max, self.three_phase_max
        )

    async def set_power_limits(self, enable_22_kw: bool, enable_20_a: bool):
        """Übernimm HA-Optionen und begrenze bei einer Absenkung den laufenden Strom."""
        single = MAX_SINGLE_PHASE_CURRENT_MA if enable_20_a else MAX_CURRENT_MA
        three = MAX_THREE_PHASE_CURRENT_MA if enable_22_kw else MAX_CURRENT_MA

        async with self._charging_lock:
            wrote_current = False
            if single < self.single_phase_max or three < self.three_phase_max:
                await self.async_refresh()
                current = self.max_current
                if not self.last_update_success or current is None:
                    raise HomeAssistantError("Stromlimit konnte nicht gelesen werden")
                limit = self._phase_current_limit(self.selected_phases, single, three)
                if current > limit and not self.native_pv_enabled:
                    await self._write_max_current(limit)
                    wrote_current = True
                    self.charging_power_budget = None
                if (
                    self.charging_power_budget is not None
                    and self.charging_power_budget > 3 * NOMINAL_VOLTAGE * three // 1_000
                ):
                    self.charging_power_budget = None

            self.single_phase_max = single
            self.three_phase_max = three
            if wrote_current:
                await self.async_refresh()
            else:
                self.async_update_listeners()

    def _set_charging_progress(self, progress: str | None):
        self.charging_progress = progress
        # Die Anzeige aktualisieren, ohne auf den nächsten REST-Poll zu warten.
        self.async_update_listeners()

    @property
    def charging_mode(self):
        mode = self.entry.options.get(CONF_CHARGING_MODE)
        return mode if mode in CHARGING_MODE_BUDGETS else None

    @property
    def _ready_for_session(self):
        return (
            not self.native_pv_enabled
            and self.wallbox.get("sessionActive") is not True
            and self.wallbox.get("state") in ("IDLE", "READY_FOR_CHARGING")
        )

    @callback
    def observe_charging_mode(self):
        """Arbeite Startwerte nur beim Laden der Integration oder am Sitzungsende nach."""
        if not self.last_update_success:
            return

        ready = self._ready_for_session
        if ready and self.max_current is None:
            # Wait for the regular retry before preparing an idle box.
            return
        became_ready = ready and not self._was_ready_for_session
        self._was_ready_for_session = ready
        if became_ready and self.charging_mode is not None:
            self.entry.async_create_background_task(
                self.hass, self._prepare_next_session(), "keba_prepare_next_session"
            )

    async def _prepare_next_session(self):
        async with self._charging_lock:
            mode = self.charging_mode
            if mode is None or not self._ready_for_session:
                return

            budget = CHARGING_MODE_BUDGETS[mode]
            target = charging_target(
                budget, self.single_phase_max, self.three_phase_max, self.selected_phases
            )
            if target == (self.selected_phases, self.max_current):
                return

            try:
                await self._apply_charging_power(budget, idle_only=True)
            except (HomeAssistantError, ClientError, TimeoutError) as err:
                _LOGGER.warning("KEBA-Startwerte konnten nicht gesetzt werden: %s", err)

    async def set_charging_mode(self, mode: str):
        if mode not in CHARGING_MODE_BUDGETS:
            raise HomeAssistantError("Dieser Lademodus ist nicht verfügbar")

        async with self._charging_lock:
            await self._apply_charging_power(CHARGING_MODE_BUDGETS[mode])
            self.hass.config_entries.async_update_entry(
                self.entry, options={**self.entry.options, CONF_CHARGING_MODE: mode}
            )
            self.async_update_listeners()

    async def set_charging_power(self, watts: int):
        """Setze die Wattgrenze für die Wallbox."""
        async with self._charging_lock:
            if (
                self.charging_mode == CHARGING_MODE_DIRECT
                and watts != 0
                and not DIRECT_CHARGING_POWER_W <= watts <= DIRECT_NOMINAL_POWER_W
            ):
                raise HomeAssistantError("Im Direktladen beträgt die Ladegrenze 11 kW")
            await self._apply_charging_power(watts)

    async def _apply_charging_power(self, watts: int, *, idle_only=False):
        if not 0 <= watts <= self.max_charging_power:
            raise HomeAssistantError("Wattbudget liegt außerhalb des gültigen Bereichs")

        # Auch Änderungen außerhalb von Home Assistant berücksichtigen.
        await self.async_refresh()
        serial = self.wallbox.get("serialNumber")
        if not self.last_update_success or not serial:
            raise HomeAssistantError("Wallbox-Daten konnten nicht gelesen werden")
        if idle_only and not self._ready_for_session:
            return
        current = self.max_current
        # Der letzte erfolgreiche Phasenbefehl zählt für die nächste
        # Auswahl, da phaseUsed noch den alten Modus melden kann.
        current_phases = self.selected_phases
        phases, target_current = charging_target(
            watts, self.single_phase_max, self.three_phase_max, current_phases
        )
        self._require_ha_control(pause=target_current == 0)

        try:
            if target_current == 0:
                self._set_charging_progress("Ladepause angefordert")
            if phases is not None and phases != current_phases:
                # Beim Wechsel auf eine Phase zuerst auf Mindeststrom
                # absenken. Eine laufende 0-mA-Pause bleibt bestehen.
                switch_current = MIN_CURRENT_MA if phases == 1 else target_current
                if current > switch_current:
                    await self._write_max_current(switch_current)
                    current = switch_current
                    self._set_charging_progress("Strom abgesenkt – Phasenwechsel folgt")
                    await asyncio.sleep(CURRENT_SETTLE_SECONDS)
                self._set_charging_progress(
                    "Schaltet auf 1 Phase um" if phases == 1 else "Schaltet auf 3 Phasen um"
                )
                previous_currents = phase_currents(self.wallbox)
                can_confirm = (
                    current > 0
                    and current_phases in (1, 3)
                    and len(previous_currents) == 3
                    and sum(value > 500 for value in previous_currents.values()) == current_phases
                )
                await self._request_phases(serial, phases)
                self.requested_phases = phases
                self.async_update_listeners()
                if can_confirm:
                    await self._wait_for_measured_phases(phases)
                else:
                    await asyncio.sleep(PHASE_SWITCH_SETTLE_SECONDS)

            # Nach der Umschaltzeit das Zielstromlimit setzen.
            if current != target_current:
                await self._write_max_current(target_current)
            if phases is not None:
                self.requested_phases = phases
                self._paused_charge = None
            self.charging_power_budget = watts if target_current else 0
            if target_current:
                self._set_charging_progress("Zielstrom gesetzt")
            else:
                self.async_update_listeners()
        except (Exception, asyncio.CancelledError):
            # Die Wallbox kann einen Teil der Befehle übernommen haben.
            self.charging_power_budget = None
            raise
        finally:
            # Auch einen teilweise ausgeführten Auftrag in HA sichtbar machen.
            try:
                await self.async_refresh()
            finally:
                self._set_charging_progress(None)

    async def set_phases(self, phases: int):
        if phases not in (1, 3):
            raise ValueError("Nur 1 oder 3 Phasen erlaubt")

        async with self._charging_lock:
            if self.charging_mode == CHARGING_MODE_DIRECT and phases != 3:
                raise HomeAssistantError("Direktladen verwendet drei Phasen")
            await self.async_refresh()
            serial = self.wallbox.get("serialNumber")
            current = self.max_current
            if not self.last_update_success or not serial or current is None:
                raise HomeAssistantError("Wallbox-Daten konnten nicht gelesen werden")
            self._require_ha_control()

            self.charging_power_budget = None
            try:
                # Bei einem manuellen Wechsel zuerst die Grenze des
                # Zielmodus anwenden, falls das bisherige Limit höher ist.
                limit = self._phase_current_limit(
                    phases, self.single_phase_max, self.three_phase_max
                )
                if current > limit:
                    await self._write_max_current(limit)
                    await asyncio.sleep(CURRENT_SETTLE_SECONDS)
                await self._request_phases(serial, phases)
                if phases != self.selected_phases:
                    self._paused_charge = None
                self.requested_phases = phases
            finally:
                await self.async_refresh()

    async def _request_phases(self, serial: str, phases: int):
        await self.api.async_write(
            "post", f"/v2/wallboxes/{serial}/phase-toggle?numberOfPhases={phases}",
            request_timeout=PHASE_SWITCH_TIMEOUT,
        )

    async def _wait_for_measured_phases(self, phases):
        """Use fresh electrical measurements as an optional shortcut."""
        last_sample = self.last_status_at
        matching = 0
        confirmed = asyncio.Event()

        @callback
        def observe():
            nonlocal last_sample, matching
            if not self.last_update_success:
                matching = 0
                return
            if self.last_status_at == last_sample:
                return
            last_sample = self.last_status_at
            currents = phase_currents(self.wallbox)
            matches = (
                self.wallbox.get("sessionActive") is True
                and self.reported_phases == phases
                and len(currents) == 3
                and sum(value > 500 for value in currents.values()) == phases
            )
            matching = matching + 1 if matches else 0
            if matching >= 2:
                confirmed.set()

        remove_listener = self.async_add_listener(observe)
        try:
            async with asyncio.timeout(PHASE_SWITCH_SETTLE_SECONDS):
                await confirmed.wait()
        except TimeoutError:
            pass
        finally:
            remove_listener()

    async def set_max_current(self, current: int):
        """Bediene das Stromlimit über den manuellen Regler oder Pause-Button."""
        async with self._charging_lock:
            self._require_ha_control(pause=current == 0)
            if self.charging_mode == CHARGING_MODE_DIRECT and current != 0:
                if current != MAX_CURRENT_MA:
                    raise HomeAssistantError("Im Direktladen beträgt das Limit 16.000 mA")
                await self._apply_charging_power(DIRECT_CHARGING_POWER_W)
                return
            if current != 0 and not MIN_CURRENT_MA <= current <= self.current_limit:
                raise HomeAssistantError("Stromlimit liegt außerhalb des gültigen Bereichs")
            try:
                if current == 0:
                    self._set_charging_progress("Ladepause angefordert")
                await self._write_max_current(current)
                phases = self.selected_phases
                self.charging_power_budget = 0 if current == 0 else None
                if current and phases is not None:
                    self.charging_power_budget = phases * NOMINAL_VOLTAGE * current // 1_000
                self.async_update_listeners()
            except (Exception, asyncio.CancelledError):
                self.charging_power_budget = None
                raise
            finally:
                try:
                    await self.async_refresh()
                finally:
                    self._set_charging_progress(None)

    def _pause_target(self):
        if not self.last_update_success or self.wallbox.get("sessionActive") is not True:
            return None
        session_id = self.history.active_session_id
        current = self.max_current
        phases = self.selected_phases
        if session_id is None or phases is None or current is None or current < MIN_CURRENT_MA:
            return None
        watts = self.nominal_charging_power
        budget = self.charging_power_budget
        if budget and charging_target(
            budget, self.single_phase_max, self.three_phase_max, phases
        ) == (phases, current):
            watts = budget
        return PausedCharge(session_id, phases, current, watts)

    @property
    def resume_available(self):
        target = self._paused_charge
        return (
            target is not None
            and not self.native_pv_enabled
            and self.last_update_success
            and self.charging_progress is None
            and self.wallbox.get("sessionActive") is True
            and self.wallbox.get("vehiclePlugged") is not False
            and self.max_current == 0
            and target.phases == self.selected_phases
            and target.current <= self.current_limit
            and (
                self.charging_mode != CHARGING_MODE_DIRECT
                or (target.phases, target.current) == (3, MAX_CURRENT_MA)
            )
        )

    async def resume_charging(self, current_ma=None):
        """Restore the saved limit after verifying the same open session."""
        async with self._charging_lock:
            await self.async_refresh()
            if not self.resume_available:
                raise HomeAssistantError("Kein passendes Stromlimit zum Fortsetzen gespeichert")
            target = self._paused_charge
            try:
                session_id = await self.history.async_check_active_session_id()
            except UpdateFailed as err:
                raise HomeAssistantError("Die offene Ladesitzung konnte nicht geprüft werden") from err
            if session_id != target.session_id:
                self._paused_charge = None
                self.async_update_listeners()
                raise HomeAssistantError("Die ursprüngliche Ladesitzung ist nicht mehr offen")
            if self._paused_charge is not target or not self.resume_available:
                raise HomeAssistantError("Die Ladesitzung kann nicht mehr fortgesetzt werden")

            current = target.current if current_ma is None else current_ma
            if not MIN_CURRENT_MA <= current <= self.current_limit or (
                self.charging_mode == CHARGING_MODE_DIRECT and current != MAX_CURRENT_MA
            ):
                raise HomeAssistantError("Stromlimit liegt außerhalb des gültigen Bereichs")
            self._set_charging_progress("Laden wird fortgesetzt")
            try:
                await self._write_max_current(current)
                self.charging_power_budget = (
                    target.watts if current == target.current
                    else target.phases * NOMINAL_VOLTAGE * current // 1_000
                )
            finally:
                try:
                    await self.async_refresh()
                finally:
                    self._set_charging_progress(None)

    async def _write_max_current(self, current: int):
        pause_target = None
        if current == 0 and (self._paused_charge is None or self.charging_power_budget != 0):
            pause_target = self._pause_target()
        await self.api.async_write(
            "put", "/v2/configs/lmgmt", payload={"configs": [
                {"key": "max_available_current", "value": str(current)},
            ]},
        )
        if current:
            self._paused_charge = None
        elif pause_target is not None and self.wallbox.get("sessionActive") is True:
            self._paused_charge = pause_target

    async def start_charging_with_selected_card(self):
        async with self._charging_lock:
            token_id = self.rfid_test_code
            if token_id is None or token_id not in self.history.cards:
                raise HomeAssistantError("Bitte zuerst eine verfügbare RFID-Testkarte auswählen")
            await self._start_charging(token_id)

    @property
    def rfid_test_code(self):
        return self.history.selected_card or self.default_rfid or None

    def _wallbox_path(self, command):
        serial = self.wallbox.get("serialNumber")
        if not serial:
            raise HomeAssistantError("Keine Wallbox gefunden")
        return f"/v2/wallboxes/{serial}/{command}"

    async def start_charging(self, *, token_id):
        async with self._charging_lock:
            await self._start_charging(token_id)

    async def _start_charging(self, token_id):
        if not isinstance(token_id, str) or not token_id.strip():
            raise HomeAssistantError("Zum Starten ist ein RFID-Code erforderlich")
        await self.api.async_write(
            "post", self._wallbox_path("start-charging"),
            params={"id": token_id.strip()}, request_timeout=20,
        )
        await self.async_refresh()

    async def stop_charging(self):
        async with self._charging_lock:
            await self.api.async_write("post", self._wallbox_path("stop-charging"))
            self._paused_charge = None
            await self.async_refresh()

    async def set_native_pv(self, enabled):
        async with self._charging_lock:
            await self.api.async_write("put", "/v2/configs/lmgmt", payload={
                "configs": [{"key": "pv_enable", "value": enabled}],
            })
            self._paused_charge = None
            self.charging_power_budget = None
            self.requested_phases = None
            await self.async_refresh()

    async def boost_native_pv(self, duration=1800):
        async with self._charging_lock:
            if duration and self.native_pv_enabled is not True:
                raise HomeAssistantError("Aktiviere zuerst das interne KEBA-PV-Laden")
            await self.api.async_write(
                "post" if duration else "delete", "/v2/configs/lmgmt/boost",
                payload={"duration": duration} if duration else None,
            )
            await self.async_refresh()

    async def unlock_connector(self):
        async with self._charging_lock:
            await self.api.async_write("post", self._wallbox_path("unlock"))
            await self.async_refresh()

    async def set_connector_lock(self, locked):
        async with self._charging_lock:
            await self.api.async_write(
                "post" if locked else "delete", self._wallbox_path("permanently-lock"),
                payload={} if locked else None,
            )
            await self.async_refresh()
