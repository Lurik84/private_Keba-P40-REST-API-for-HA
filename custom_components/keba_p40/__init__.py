import asyncio
import logging
import time
from datetime import timedelta

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.update_coordinator import (
    DataUpdateCoordinator,
    UpdateFailed,
)
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .const import (
    CURRENT_STEP_MA,
    DOMAIN,
    MAX_CHARGING_POWER_W,
    MAX_CURRENT_MA,
    MIN_CURRENT_MA,
    NOMINAL_VOLTAGE,
    PHASE_COUNTS,
)
from .migrations import async_run_migrations

PHASE_SWITCH_TIMEOUT = 30
CURRENT_SETTLE_SECONDS = 10
PHASE_SWITCH_SETTLE_SECONDS = 30
PLATFORMS = ["sensor", "binary_sensor", "select", "number", "button"]

_LOGGER = logging.getLogger(__name__)


def charging_target(watts: int) -> tuple[int | None, int]:
    """Runde die nominale Ladeleistung auf eine 500-mA-Stufe ab."""
    if watts * 1_000 < NOMINAL_VOLTAGE * MIN_CURRENT_MA:
        # Für eine Ladepause muss die Phasenzahl nicht geändert werden.
        return None, 0

    phases = 3 if watts * 1_000 >= 3 * NOMINAL_VOLTAGE * MIN_CURRENT_MA else 1
    steps = watts * 1_000 // (phases * NOMINAL_VOLTAGE * CURRENT_STEP_MA)
    return phases, min(MAX_CURRENT_MA, steps * CURRENT_STEP_MA)


async def async_setup(hass: HomeAssistant, config: dict):
    return True


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry):
    async_run_migrations(hass, entry)

    coordinator = KebaCoordinator(hass, entry)

    await coordinator.async_config_entry_first_refresh()

    hass.data.setdefault(DOMAIN, {})
    hass.data[DOMAIN][entry.entry_id] = coordinator

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)

    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry):
    unload_ok = await hass.config_entries.async_unload_platforms(
        entry,
        PLATFORMS,
    )

    if unload_ok:
        hass.data[DOMAIN].pop(entry.entry_id)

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
        self.charging_power_budget = None
        self.requested_phases = None
        self.charging_progress = None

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

        return {
            "wallboxes": data.get("wallboxes") or [],
            "configs": configs_data.get("configs") or [],
            "pvstatus": pv_data
        }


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

    def _set_charging_progress(self, progress: str | None):
        self.charging_progress = progress
        # Die Anzeige aktualisieren, ohne auf den nächsten REST-Poll zu warten.
        self.async_update_listeners()

    async def set_charging_power(self, watts: int):
        """Setze die Wattgrenze innerhalb der von DKV freigegebenen Sitzung."""
        if not 0 <= watts <= MAX_CHARGING_POWER_W:
            raise HomeAssistantError("Wattbudget liegt außerhalb des gültigen Bereichs")

        phases, target_current = charging_target(watts)
        async with self._charging_lock:
            # Auch Änderungen außerhalb von Home Assistant berücksichtigen.
            await self.async_refresh()
            serial = self.wallbox.get("serialNumber")
            if not self.last_update_success or not serial:
                raise HomeAssistantError("Wallbox-Daten konnten nicht gelesen werden")

            current = self.max_current
            # Der letzte erfolgreiche Phasenbefehl zählt für die nächste
            # Auswahl, da phaseUsed noch den alten Modus melden kann.
            current_phases = self.requested_phases or self.reported_phases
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
            serial = self.wallbox.get("serialNumber")
            if not serial:
                raise HomeAssistantError("Keine Wallbox gefunden")

            self.charging_power_budget = None
            try:
                # Wie im Original genügt beim manuellen Wechsel ein
                # erfolgreicher POST. Dabei wird kein Strom erhöht.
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
            self.charging_power_budget = None
            try:
                if current == 0:
                    self._set_charging_progress("Ladepause angefordert")
                await self._write_max_current(current)
                if current == 0:
                    self.charging_power_budget = 0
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

    async def start_charging(self):
        if not self.token or time.time() > self.expiry:
            await self._get_token()

        wallboxes = self.data.get("wallboxes") or []
        if not wallboxes:
            raise UpdateFailed("Keine Wallbox gefunden")

        serial = wallboxes[0].get("serialNumber")

        url = f"https://{self.host}:8443/v2/wallboxes/{serial}/start-charging"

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
                    f"Start charging fehlgeschlagen: {resp.status} {text}"
                )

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
