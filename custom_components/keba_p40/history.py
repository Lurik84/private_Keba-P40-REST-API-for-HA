"""Read-only session history and RFID names for the dashboard."""

import asyncio
import logging
import time
from datetime import UTC, datetime, timedelta
from math import isfinite

from aiohttp import ClientError
from homeassistant.core import callback
from homeassistant.helpers.event import async_call_later
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

_LOGGER = logging.getLogger(__name__)
HISTORY_LIMIT = 10
RFID_REFRESH_SECONDS = 600
SESSION_END_DELAY_SECONDS = 20


def _number(value):
    """Return a finite API measurement, including numeric strings."""
    if isinstance(value, bool):
        return None
    try:
        value = float(value)
        return value if isfinite(value) else None
    except (TypeError, ValueError, OverflowError):
        return None


def _date(value):
    milliseconds = _number(value)
    if milliseconds is None or milliseconds <= 0:
        return None
    try:
        return datetime.fromtimestamp(milliseconds / 1_000, UTC).isoformat()
    except (ValueError, OverflowError, OSError):
        return None


def _session_row(session, card_names):
    start = _number(session.get("startDate"))
    end = _number(session.get("endDate"))
    duration = _number(session.get("duration"))
    if (duration is None or duration <= 0) and start is not None and end is not None and end > start:
        duration = end - start

    energy = _number(session.get("energyConsumedInKwh"))
    if energy is None:
        consumed = _number(session.get("energyConsumed"))
        if consumed is None:
            first = _number(session.get("startingMeterValue"))
            last = _number(session.get("endingMeterValue"))
            if first is not None and last is not None:
                consumed = last - first
        if consumed is not None:
            energy = consumed / 1_000_000
    if energy is not None and energy < 0:
        energy = None

    token = str(session.get("tokenId") or "").strip()
    card = card_names.get(token)
    if token and not card:
        card = f"Karte …{token[-4:]}" if len(token) > 4 else "Karte (ID verborgen)"

    return {
        "id": session.get("id"),
        "start": _date(start),
        "end": _date(end),
        "duration_min": round(duration / 60_000, 1) if duration is not None and duration >= 0 else None,
        "energy_kwh": round(energy, 3) if energy is not None else None,
        "average_kw": (
            round(energy * 3_600_000 / duration, 2)
            if energy is not None and duration is not None and duration > 0 else None
        ),
        "card": card,
        "status": session.get("status"),
        "termination_reason": session.get("terminationReason"),
    }


class KebaHistoryCoordinator(DataUpdateCoordinator):
    """Poll independently so unavailable history cannot delay charging commands."""

    def __init__(self, hass, wallbox_coordinator):
        super().__init__(
            hass, _LOGGER, name="keba_p40_ladehistorie",
            update_interval=timedelta(hours=6),
        )
        self.wallbox_coordinator = wallbox_coordinator
        self._registered_cards = {}
        self._session_tokens = set()
        self.selected_card = None
        self._next_rfid_poll = 0
        self._session_active = None
        self._cancel_refresh = None

    @callback
    def async_start_monitoring(self, entry):
        """Use normal status updates to detect sessions without extra REST calls."""
        self._observe_session(entry, schedule=False)
        entry.async_on_unload(
            self.wallbox_coordinator.async_add_listener(
                lambda: self._observe_session(entry)
            )
        )
        entry.async_on_unload(self._cancel_pending_refresh)
        entry.async_create_background_task(
            self.hass, self.async_refresh(), "keba_p40_history_initial"
        )

    @callback
    def _cancel_pending_refresh(self):
        if self._cancel_refresh is not None:
            self._cancel_refresh()
            self._cancel_refresh = None

    @callback
    def _observe_session(self, entry, *, schedule=True):
        if not self.wallbox_coordinator.last_update_success:
            return

        active = self.wallbox_coordinator.wallbox.get("sessionActive")
        if not isinstance(active, bool):
            return

        previous = self._session_active
        self._session_active = active
        if not schedule or previous is active:
            return

        # Give the wallbox time to finalize its meter values on session end.
        self._cancel_pending_refresh()
        if active:
            entry.async_create_background_task(
                self.hass, self.async_request_refresh(), "keba_p40_history_start"
            )
        else:
            @callback
            def refresh_history(_now):
                self._cancel_refresh = None
                entry.async_create_background_task(
                    self.hass, self.async_request_refresh(), "keba_p40_history_end"
                )

            self._cancel_refresh = async_call_later(
                self.hass, SESSION_END_DELAY_SECONDS, refresh_history
            )

    async def _read_list(self, path, key, *, params=None):
        coordinator = self.wallbox_coordinator
        try:
            async with asyncio.timeout(5):
                async with coordinator.session.get(
                    f"https://{coordinator.host}:8443{path}",
                    headers={"Authorization": f"Bearer {coordinator.token}"},
                    params=params,
                    ssl=False,
                ) as response:
                    if response.status != 200:
                        raise UpdateFailed(f"KEBA {path}: HTTP {response.status}")
                    body = await response.json()
        except (ClientError, TimeoutError, ValueError) as err:
            raise UpdateFailed(f"KEBA {path}: Abfrage fehlgeschlagen") from err

        items = body.get(key) if isinstance(body, dict) else None
        if not isinstance(items, list):
            raise UpdateFailed(f"KEBA {path}: Unerwartetes Antwortformat")
        return [item for item in items if isinstance(item, dict)]

    @property
    def cards(self):
        return {
            **{token: {"source": "session"} for token in self._session_tokens},
            **self._registered_cards,
        }

    @property
    def card_options(self):
        options = {}
        for token, card in sorted(self.cards.items()):
            masked = f"…{token[-4:]}" if len(token) > 4 else "ID verborgen"
            label = f"{card['name']} ({masked})" if card.get("name") else f"Karte {masked}"
            option = label
            index = 2
            while option in options:
                option = f"{label} [{index}]"
                index += 1
            options[option] = token
        return options

    async def async_refresh_cards(self):
        self._next_rfid_poll = time.monotonic() + RFID_REFRESH_SECONDS
        cards = await self._read_list("/v2/rfids", "tokens")
        registered = {}
        for card in cards:
            token = str(card.get("id") or "").strip()
            if token:
                name = str(card.get("name") or "").strip()
                registered[token] = {
                    "source": "wallbox",
                    "name": name if name and name != token else None,
                    "status": card.get("status"),
                }
        self._registered_cards = registered
        self.async_update_listeners()

    async def _async_update_data(self):
        coordinator = self.wallbox_coordinator
        wallbox = coordinator.wallbox
        serial = wallbox.get("serialNumber")
        if not coordinator.last_update_success or not serial or not coordinator.token:
            raise UpdateFailed("KEBA-Wallbox für Ladehistorie nicht verfügbar")

        if time.monotonic() >= self._next_rfid_poll:
            try:
                await self.async_refresh_cards()
            except UpdateFailed:
                # Historische RFID-IDs können auch ohne Kartenliste vorliegen.
                _LOGGER.debug("KEBA-RFID-Namen konnten nicht aktualisiert werden")

        sessions = await self._read_list(
            "/v2/sessions", "sessions",
            params={
                "offset": 0, "limit": 2 * HISTORY_LIMIT,
                "orderField": "SESSION_START_DATE", "orderDir": "DESC",
                "filters": f"SOCKET_SERIAL_NUMBER={serial}",
            },
        )
        sessions = [
            session for session in sessions
            if str(session.get("wallboxSerialNumber")) == str(serial)
            or (
                not session.get("wallboxSerialNumber") and wallbox.get("number") is not None
                and session.get("wallboxNumber") == wallbox["number"]
            )
        ]
        sessions.sort(key=lambda session: _number(session.get("startDate")) or 0, reverse=True)

        self._session_tokens = {
            str(token).strip() for session in sessions
            if (token := session.get("tokenId")) and str(token).strip()
        }
        card_names = {token: card["name"] for token, card in self._registered_cards.items()}

        completed = []
        active = None
        for session in sessions:
            if session.get("status") == "CLOSED" or _date(session.get("endDate")):
                if len(completed) < HISTORY_LIMIT:
                    completed.append(_session_row(session, card_names))
            elif active is None and wallbox.get("sessionActive") is not False:
                active = _session_row(session, card_names)
        return {"sessions": completed, "active_session": active}
