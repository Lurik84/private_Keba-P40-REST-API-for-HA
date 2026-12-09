import asyncio
import logging
import time
from datetime import timedelta

from aiohttp import ClientError
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.update_coordinator import (
    DataUpdateCoordinator,
    UpdateFailed,
)
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .const import (
    CHARGING_MODE_BUDGETS,
    CHARGING_MODE_DIRECT,
    CONF_CHARGING_MODE,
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
    PHASE_COUNTS,
)
from .dashboard import async_register_dashboard, async_register_dashboard_assets
from .history import KebaHistoryCoordinator
from .session_metrics import KebaSessionMetrics
from .rfid import async_register_rfid_actions
from .migrations import async_run_migrations

PHASE_SWITCH_TIMEOUT = 30
CURRENT_SETTLE_SECONDS = 10
PHASE_SWITCH_SETTLE_SECONDS = 30
PLATFORMS = ["sensor", "binary_sensor", "select", "number", "button"]

_LOGGER = logging.getLogger(__name__)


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
    async_register_rfid_actions(hass)
    await async_register_dashboard_assets(hass)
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
        self.host = entry.data["host"]
        self.username = entry.data["username"]
        self.password = entry.data["password"]

        self.session = async_get_clientsession(hass)

        self.token = None
        self.expiry = 0
        self._charging_lock = asyncio.Lock()
        self._was_ready_for_session = False
        self.charging_power_budget = None
        self.requested_phases = None
        self.charging_progress = None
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
            update_interval=timedelta(seconds=30),
        )

    async def _get_token(self):
        url = f"https://{self.host}:8443/v2/jwt/login"

        try:
            async with self.session.post(
                url,
                json={
                    "username": self.username,
                    "password": self.password,
                },
                ssl=False,
            ) as resp:

                if resp.status != 200:
                    raise UpdateFailed(
                        f"Login fehlgeschlagen: {resp.status}"
                    )

                data = await resp.json()

        except Exception as err:
            raise UpdateFailed(f"Token Fehler: {err}")

        self.token = data.get("accessToken")
        self.expiry = time.time() + data.get("expiresIn", 900)

        if not self.token:
            raise UpdateFailed(f"Kein Token erhalten: {data}")

    async def _async_update_data(self):

        if not self.token or time.time() > self.expiry:
            await self._get_token()

        headers = {
            "Authorization": f"Bearer {self.token}"
        }

        try:
            async with self.session.get(
                f"https://{self.host}:8443/v2/wallboxes",
                headers=headers,
                ssl=False,
            ) as resp:

                if resp.status == 401:

                    _LOGGER.debug(
                        "Token abgelaufen, erneuere Token"
                    )

                    await self._get_token()

                    headers["Authorization"] = (
                        f"Bearer {self.token}"
                    )

                    async with self.session.get(
                        f"https://{self.host}:8443/v2/wallboxes",
                        headers=headers,
                        ssl=False,
                    ) as resp2:

                        data = await resp2.json()

                else:
                    data = await resp.json()

        except Exception as err:
            raise UpdateFailed(f"Update Fehler: {err}")

        try:
            async with self.session.get(
                f"https://{self.host}:8443/v2/configs/lmgmt",
                headers=headers,
                ssl=False,
            ) as cfg_resp:

                configs_data = await cfg_resp.json()

        except Exception as err:
            raise UpdateFailed(f"Config Fehler: {err}")

        try:
            async with self.session.get(
                f"https://{self.host}:8443/v2/configs/lmgmt/pvstatus",
                headers=headers,
                ssl=False,
            ) as pv_resp:
                pv_data = await pv_resp.json()
        except Exception as err:
            _LOGGER.warning("Konnte PV-Status nicht laden: %s", err)
            pv_data = {}

        wallboxes = data.get("wallboxes") or []
        configs = configs_data.get("configs") or []
        if wallboxes:
            self.metrics.observe(wallboxes[0], configs, self.requested_phases)
        return {"wallboxes": wallboxes, "configs": configs, "pvstatus": pv_data}

    def match_session_metrics(self):
        if self.history.last_update_success and self.history.data:
            if self.metrics.match_completed(self.history.data["sessions"]):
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
        for config in (self.data or {}).get("configs") or []:
            if config.get("key") == "max_available_current":
                try:
                    return int(config.get("value"))
                except (TypeError, ValueError):
                    return None
        return None

    @property
    def selected_phases(self):
        return self.requested_phases or self.reported_phases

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
            if single < self.single_phase_max or three < self.three_phase_max:
                await self.async_refresh()
                current = self.max_current
                if not self.last_update_success or current is None:
                    raise HomeAssistantError("Stromlimit konnte nicht gelesen werden")
                limit = self._phase_current_limit(self.selected_phases, single, three)
                if current > limit:
                    await self._write_max_current(limit)
                    self.charging_power_budget = None
                if (
                    self.charging_power_budget is not None
                    and self.charging_power_budget > 3 * NOMINAL_VOLTAGE * three // 1_000
                ):
                    self.charging_power_budget = None

            self.single_phase_max = single
            self.three_phase_max = three
            self.async_update_listeners()
            await self.async_refresh()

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
            self.wallbox.get("sessionActive") is not True
            and self.wallbox.get("state") in ("IDLE", "READY_FOR_CHARGING")
        )

    @callback
    def observe_charging_mode(self):
        """Arbeite Startwerte nur beim Laden der Integration oder am Sitzungsende nach."""
        if not self.last_update_success:
            return

        ready = self._ready_for_session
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
        if phases is not None and current is None:
            raise HomeAssistantError("Stromlimit konnte nicht gelesen werden")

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
                await self._request_phases(serial, phases)
                self.requested_phases = phases
                self.async_update_listeners()
                # Die P40 pausiert kurz. phaseUsed kann der Umschaltung
                # hinterherlaufen und dient hier nur als Statusanzeige.
                await asyncio.sleep(PHASE_SWITCH_SETTLE_SECONDS)

            # Nach der Umschaltzeit das Zielstromlimit setzen.
            if current != target_current:
                await self._write_max_current(target_current)
            if phases is not None:
                self.requested_phases = phases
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
                self.requested_phases = phases
            finally:
                await self.async_refresh()

    async def _request_phases(self, serial: str, phases: int):
        if not self.token or time.time() > self.expiry:
            await self._get_token()

        url = (
            f"https://{self.host}:8443/v2/wallboxes/{serial}"
            f"/phase-toggle?numberOfPhases={phases}"
        )
        headers = {
            "Authorization": f"Bearer {self.token}",
            "Accept": "application/json",
        }
        try:
            async with asyncio.timeout(PHASE_SWITCH_TIMEOUT):
                async with self.session.post(url, headers=headers, ssl=False) as response:
                    if response.status not in (200, 204):
                        detail = await response.text()
                        raise HomeAssistantError(
                            f"Phasenumschaltung fehlgeschlagen: {response.status} {detail}"
                        )
        except TimeoutError as err:
            raise HomeAssistantError(
                f"Keine REST-Antwort auf den Wechsel zu {phases} Phase(n)"
            ) from err

    async def set_max_current(self, current: int):
        """Bediene das Stromlimit über den manuellen Regler oder Pause-Button."""
        async with self._charging_lock:
            if self.charging_mode == CHARGING_MODE_DIRECT and current != 0:
                if current != MAX_CURRENT_MA:
                    raise HomeAssistantError("Im Direktladen beträgt das Limit 16.000 mA")
                await self._apply_charging_power(DIRECT_CHARGING_POWER_W)
                return
            if current != 0 and not MIN_CURRENT_MA <= current <= self.current_limit:
                raise HomeAssistantError("Stromlimit liegt außerhalb des gültigen Bereichs")
            self.charging_power_budget = None
            try:
                if current == 0:
                    self._set_charging_progress("Ladepause angefordert")
                await self._write_max_current(current)
                phases = self.selected_phases
                if current == 0:
                    self.charging_power_budget = 0
                elif phases is not None:
                    # Nach manueller Änderung die nominale Leistung der
                    # gewählten Phasenzahl statt des alten Wattbudgets zeigen.
                    self.charging_power_budget = phases * NOMINAL_VOLTAGE * current // 1_000
                self.async_update_listeners()
            finally:
                try:
                    await self.async_refresh()
                finally:
                    self._set_charging_progress(None)

    async def _write_max_current(self, current: int):
        if not self.token or time.time() > self.expiry:
            await self._get_token()

        headers = {
            "Authorization": f"Bearer {self.token}",
            "Content-Type": "application/json",
        }
        payload = {
            "configs": [
                {"key": "max_available_current", "value": str(current)},
            ]
        }

        async with self.session.put(
            f"https://{self.host}:8443/v2/configs/lmgmt",
            headers=headers,
            json=payload,
            ssl=False,
        ) as response:
            if response.status not in (200, 204):
                detail = await response.text()
                raise HomeAssistantError(
                    f"Stromlimit setzen fehlgeschlagen: {response.status} {detail}"
                )

    async def start_charging_with_selected_card(self):
        async with self._charging_lock:
            token_id = self.history.selected_card
            if token_id is None or token_id not in self.history.cards:
                raise HomeAssistantError("Bitte zuerst eine verfügbare RFID-Testkarte auswählen")
            await self.start_charging(token_id=token_id)

    async def start_charging(self, *, token_id=None):
        if not self.token or time.time() > self.expiry:
            await self._get_token()

        serial = self.wallbox.get("serialNumber")
        if not serial:
            raise UpdateFailed("Keine Wallbox gefunden")

        url = f"https://{self.host}:8443/v2/wallboxes/{serial}/start-charging"
        headers = {
            "Authorization": f"Bearer {self.token}",
            "Accept": "application/json",
        }
        try:
            async with self.session.post(
                url, headers=headers, ssl=False,
                params={"id": token_id} if token_id is not None else None,
                timeout=20,
            ) as resp:
                if resp.status not in (200, 204):
                    if token_id is not None:
                        # Fehlertext und URL können den Kartencode enthalten.
                        raise HomeAssistantError(f"RFID-Teststart fehlgeschlagen (HTTP {resp.status})")
                    text = await resp.text()
                    raise UpdateFailed(f"Start charging fehlgeschlagen: {resp.status} {text}")
        except (ClientError, TimeoutError):
            if token_id is not None:
                raise HomeAssistantError("Keine verwertbare Antwort auf den RFID-Teststart") from None
            raise

        await self.async_request_refresh()

    async def stop_charging(self):
        if not self.token or time.time() > self.expiry:
            await self._get_token()

        wallboxes = self.data.get("wallboxes") or []
        if not wallboxes:
            raise UpdateFailed("Keine Wallbox gefunden")

        serial = wallboxes[0].get("serialNumber")

        url = f"https://{self.host}:8443/v2/wallboxes/{serial}/stop-charging"

        headers = {
            "Authorization": f"Bearer {self.token}",
            "Accept": "application/json",
        }

        async with self.session.post(
            url,
            headers=headers,
            ssl=False,
        ) as resp:
            if resp.status not in [200, 204]:
                text = await resp.text()
                raise UpdateFailed(
                    f"Stop charging fehlgeschlagen: {resp.status} {text}"
                )

        await self.async_request_refresh()
