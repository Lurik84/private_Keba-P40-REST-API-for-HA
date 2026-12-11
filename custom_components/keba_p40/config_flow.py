import voluptuous as vol
import aiohttp

from homeassistant import config_entries
from homeassistant.core import callback
from homeassistant.exceptions import ConfigEntryAuthFailed, HomeAssistantError
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.selector import TextSelector, TextSelectorConfig, TextSelectorType
from homeassistant.helpers.update_coordinator import UpdateFailed

from .api import KebaApi
from .const import (
    CONF_DEFAULT_RFID, CONF_ENABLE_20_A_SINGLE_PHASE, CONF_ENABLE_22_KW, CONF_PORT, CONF_RFID_ALIASES,
    DEFAULT_PORT, DOMAIN, NETWORK_OPTIONS,
)


_PORT_SCHEMA = vol.All(vol.Coerce(int), vol.Range(min=1, max=65535))
_PASSWORD = TextSelector(TextSelectorConfig(type=TextSelectorType.PASSWORD))


def _parse_card_aliases(text):
    aliases = {}
    for line in text.splitlines():
        if not line.strip():
            continue
        code, separator, name = (part.strip() for part in line.partition("="))
        if not separator or not code or not name or code in aliases:
            raise ValueError("Invalid RFID alias")
        # A local name appears in the dashboard and must not reveal the code.
        if code.casefold() == name.casefold() or (len(code) > 4 and code.casefold() in name.casefold()):
            raise ValueError("RFID code in alias")
        aliases[code] = name
    return aliases


class Flow(config_entries.ConfigFlow, domain=DOMAIN):
    @staticmethod
    @callback
    def async_get_options_flow(config_entry):
        return KebaPowerOptionsFlow()

    async def async_step_user(self, user_input=None):
        return await self._connection_step("user", user_input)

    async def _test(self, data):
        api = KebaApi(async_get_clientsession(self.hass), data)
        await api.async_get_token()
        return True

    async def async_step_reauth(self, _entry_data):
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(self, user_input=None):
        return await self._connection_step("reauth_confirm", user_input, self._get_reauth_entry())

    async def async_step_reconfigure(self, user_input=None):
        return await self._connection_step("reconfigure", user_input, self._get_reconfigure_entry())

    async def _connection_step(self, step_id, user_input, entry=None):
        defaults = entry.data if entry else {}
        errors = {}
        if user_input is not None:
            data = {**defaults, **user_input}
            data["host"] = data["host"].strip()
            error = await self._validate_connection(data)
            if error is None:
                if entry:
                    return self.async_update_reload_and_abort(entry, data_updates=data)
                return self.async_create_entry(title=data["host"], data=data)
            errors["base"] = error

        schema = {
            vol.Required("username", default=defaults.get("username", "")): str,
            vol.Required("password"): _PASSWORD,
        }
        if step_id != "reauth_confirm":
            schema = {
                vol.Required("host", default=defaults.get("host", "")): str,
                vol.Optional(CONF_PORT, default=defaults.get(CONF_PORT, DEFAULT_PORT)): _PORT_SCHEMA,
                **schema,
            }
        return self.async_show_form(step_id=step_id, data_schema=vol.Schema(schema), errors=errors)

    async def _validate_connection(self, data):
        try:
            return None if await self._test(data) else "cannot_connect"
        except ConfigEntryAuthFailed:
            return "invalid_auth"
        except (ValueError, UpdateFailed):
            return "cannot_connect"


class KebaPowerOptionsFlow(config_entries.OptionsFlow):
    async def async_step_init(self, user_input=None):
        errors = {}
        options = self.config_entry.options
        values = options if user_input is None else user_input
        aliases_text = "\n".join(f"{code} = {name}" for code, name in options.get(CONF_RFID_ALIASES, {}).items())
        if user_input is not None:
            aliases_text = user_input.get(CONF_RFID_ALIASES, "")
            coordinator = self.hass.data.get(DOMAIN, {}).get(self.config_entry.entry_id)
            try:
                aliases = _parse_card_aliases(aliases_text)
            except ValueError:
                errors[CONF_RFID_ALIASES] = "invalid_rfid_aliases"
            else:
                if coordinator is None:
                    errors["base"] = "integration_not_loaded"
                else:
                    limits = {
                        key: user_input[key]
                        for key in (CONF_ENABLE_22_KW, CONF_ENABLE_20_A_SINGLE_PHASE)
                    }
                    try:
                        if any(value != options.get(key, False) for key, value in limits.items()):
                            await coordinator.set_power_limits(
                                limits[CONF_ENABLE_22_KW], limits[CONF_ENABLE_20_A_SINGLE_PHASE]
                            )
                    except (HomeAssistantError, aiohttp.ClientError, TimeoutError):
                        errors["base"] = "limit_update_failed"
                    else:
                        poll_settings = {
                            key: user_input.get(key, options.get(key, default))
                            for key, (default, _, _) in NETWORK_OPTIONS.items()
                        }
                        await coordinator.set_poll_settings(poll_settings)
                        coordinator.default_rfid = user_input.get(CONF_DEFAULT_RFID, "").strip()
                        coordinator.history.set_card_aliases(aliases)
                        return self.async_create_entry(
                            title="", data={
                                **options, **limits, **poll_settings,
                                CONF_RFID_ALIASES: aliases,
                                CONF_DEFAULT_RFID: coordinator.default_rfid,
                            }
                        )

        return self.async_show_form(
            step_id="init",
            data_schema=vol.Schema({
                vol.Required(CONF_ENABLE_22_KW, default=values.get(CONF_ENABLE_22_KW, False)): bool,
                vol.Required(
                    CONF_ENABLE_20_A_SINGLE_PHASE,
                    default=values.get(CONF_ENABLE_20_A_SINGLE_PHASE, False),
                ): bool,
                vol.Optional(CONF_RFID_ALIASES, default=aliases_text): TextSelector(
                    TextSelectorConfig(multiline=True)
                ),
                vol.Optional(CONF_DEFAULT_RFID, default=values.get(CONF_DEFAULT_RFID, "")): _PASSWORD,
                **{
                    vol.Required(key, default=values.get(key, default)): vol.All(
                        vol.Coerce(int), vol.Range(min=minimum, max=maximum)
                    )
                    for key, (default, minimum, maximum) in NETWORK_OPTIONS.items()
                },
            }),
            errors=errors,
        )
