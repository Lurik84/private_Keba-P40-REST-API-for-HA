"""Local KEBA REST requests and JWT authentication."""

import asyncio
import base64
import json
import time

from aiohttp import ClientError
from homeassistant.exceptions import ConfigEntryAuthFailed, HomeAssistantError
from homeassistant.helpers.update_coordinator import UpdateFailed
from yarl import URL

from .const import CONF_PORT, DEFAULT_PORT, DEFAULT_REST_TIMEOUT


def _token_lifetime(token, supplied):
    """Use the expiry claim only to schedule renewal, never to authenticate."""
    try:
        if supplied is not None:
            return max(0, int(supplied))
        segment = token.split(".")[1]
        payload = json.loads(base64.urlsafe_b64decode(segment + "=" * (-len(segment) % 4)))
        return max(0, int(payload["exp"] - time.time()))
    except (IndexError, KeyError, TypeError, ValueError, OverflowError):
        return 900


class KebaApi:
    def __init__(self, session, data, timeout=DEFAULT_REST_TIMEOUT):
        self.session = session
        self.base_url = str(URL.build(
            scheme="https", host=data["host"], port=data.get(CONF_PORT, DEFAULT_PORT)
        ))
        self.timeout = timeout
        self._credentials = {"username": data["username"], "password": data["password"]}
        self._lock = asyncio.Lock()
        self._access_token = None
        self._refresh_token = None
        self._renew_at = 0

    def _set_tokens(self, data, *, refresh):
        token = data.get("accessToken") if isinstance(data, dict) else None
        if not isinstance(token, str) or not token:
            raise UpdateFailed("KEBA lieferte kein Zugriffstoken")
        lifetime = _token_lifetime(token, data.get("expiresIn"))
        self._access_token = token
        self._renew_at = time.monotonic() + lifetime - min(60, lifetime * .25)
        self._refresh_token = data.get("refreshToken") or (self._refresh_token if refresh else None)
        return token

    async def _authenticate(self, *, refresh=False):
        path = "/v2/jwt/refresh" if refresh else "/v2/jwt/login"
        request = (
            {"headers": {"Authorization": f"Bearer {self._refresh_token}"}}
            if refresh else {"json": self._credentials}
        )
        try:
            async with asyncio.timeout(self.timeout):
                async with self.session.post(
                    self.base_url + path, ssl=False, allow_redirects=False, **request
                ) as response:
                    if response.status == 401 and not refresh:
                        raise ConfigEntryAuthFailed("KEBA-Zugangsdaten wurden abgelehnt")
                    if response.status not in (200, 201):
                        raise UpdateFailed(f"KEBA {path}: HTTP {response.status}")
                    data = await response.json()
        except (ClientError, TimeoutError, ValueError) as err:
            raise UpdateFailed(f"KEBA {path}: Anmeldung fehlgeschlagen") from err
        return self._set_tokens(data, refresh=refresh)

    async def async_get_token(self, rejected=None):
        async with self._lock:
            if self._access_token and self._access_token != rejected and time.monotonic() < self._renew_at:
                return self._access_token
            # A confirmed 401 uses a fresh password login. Some KEBA endpoints
            # can reject a token obtained through a refresh token.
            if rejected is None and self._refresh_token:
                try:
                    return await self._authenticate(refresh=True)
                except UpdateFailed:
                    self._refresh_token = None
            return await self._authenticate()

    async def async_read_json(self, path, *, params=None):
        """Bound reads and retry only a confirmed authentication rejection."""
        token = await self.async_get_token()
        for retry in (False, True):
            try:
                async with asyncio.timeout(self.timeout):
                    async with self.session.get(
                        self.base_url + path, params=params, ssl=False, allow_redirects=False,
                        headers={"Authorization": f"Bearer {token}"},
                    ) as response:
                        if response.status == 200:
                            data = await response.json()
                            if not isinstance(data, dict):
                                raise UpdateFailed(f"KEBA {path}: Unerwartetes Antwortformat")
                            return data
                        if response.status != 401 or retry:
                            raise UpdateFailed(f"KEBA {path}: HTTP {response.status}")
            except (ClientError, TimeoutError, ValueError) as err:
                raise UpdateFailed(f"KEBA {path}: Abfrage fehlgeschlagen") from err
            token = await self.async_get_token(rejected=token)

    async def async_write(self, method, path, *, payload=None, params=None, request_timeout=None):
        """Send a setting or command once and report a definite rejection."""
        try:
            token = await self.async_get_token()
            request = getattr(self.session, method)
            extra = {}
            if payload is not None:
                extra["json"] = payload
            if params is not None:
                extra["params"] = params
            async with asyncio.timeout(self.timeout if request_timeout is None else request_timeout):
                async with request(
                    self.base_url + path, ssl=False, allow_redirects=False,
                    headers={"Authorization": f"Bearer {token}", "Accept": "application/json"},
                    **extra,
                ) as response:
                    if response.status == 401 and token == self._access_token:
                        # Sign in on the next request, never replay a command.
                        self._access_token = self._refresh_token = None
                    if response.status not in (200, 201, 204):
                        raise HomeAssistantError(f"KEBA {path}: HTTP {response.status}")
                    if response.status != 204:
                        # A missing status is valid. An explicit rejection also
                        # matters for phase-toggle, even with HTTP 200.
                        data = await response.json(content_type=None)
                        status = data.get("acceptStatus") if isinstance(data, dict) else None
                        if status and status != "ACCEPTED":
                            raise HomeAssistantError(f"KEBA {path}: Wallbox lehnte den Befehl ab")
        except (ClientError, TimeoutError, ValueError, UpdateFailed, ConfigEntryAuthFailed):
            raise HomeAssistantError(f"KEBA {path}: Keine verwertbare Antwort für den Befehl") from None
