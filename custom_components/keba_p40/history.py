"""Read-only session history and RFID names for the dashboard."""

import asyncio
import logging
import time
from datetime import UTC, datetime, timedelta
from math import isfinite

from aiohttp import ClientError
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

_LOGGER = logging.getLogger(__name__)
HISTORY_LIMIT = 10
RFID_REFRESH_SECONDS = 600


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
            update_interval=timedelta(seconds=60),
        )
        self.wallbox_coordinator = wallbox_coordinator
        self._card_names = {}
        self._next_rfid_poll = 0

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

    async def _async_update_data(self):
        coordinator = self.wallbox_coordinator
        wallbox = coordinator.wallbox
        serial = wallbox.get("serialNumber")
        if not coordinator.last_update_success or not serial or not coordinator.token:
            raise UpdateFailed("KEBA-Wallbox für Ladehistorie nicht verfügbar")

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

        if any(session.get("tokenId") for session in sessions) and time.monotonic() >= self._next_rfid_poll:
            self._next_rfid_poll = time.monotonic() + RFID_REFRESH_SECONDS
            try:
                cards = await self._read_list("/v2/rfids", "tokens")
            except UpdateFailed:
                # Die Sitzungen bleiben auch ohne Leserechte für die Kartenliste nutzbar.
                _LOGGER.debug("KEBA-RFID-Namen konnten nicht aktualisiert werden")
            else:
                self._card_names = {
                    str(card["id"]): card["name"].strip()
                    for card in cards
                    if card.get("id") and isinstance(card.get("name"), str)
                    and card["name"].strip() and card["name"].strip() != str(card["id"])
                }

        completed = []
        active = None
        for session in sessions:
            if session.get("status") == "CLOSED" or _date(session.get("endDate")):
                if len(completed) < HISTORY_LIMIT:
                    completed.append(_session_row(session, self._card_names))
            elif active is None and wallbox.get("sessionActive") is not False:
                active = _session_row(session, self._card_names)
        return {"sessions": completed, "active_session": active}
