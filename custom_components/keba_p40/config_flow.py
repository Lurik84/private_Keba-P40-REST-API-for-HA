import voluptuous as vol
import aiohttp

from homeassistant import config_entries
from homeassistant.core import callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.selector import TextSelector, TextSelectorConfig

from .const import CONF_ENABLE_20_A_SINGLE_PHASE, CONF_ENABLE_22_KW, CONF_RFID_ALIASES, DOMAIN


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
        errors = {}

        if user_input is not None:
            if await self._test(user_input):
                return self.async_create_entry(
                    title=user_input["host"],
                    data=user_input,
                )
            else:
                errors["base"] = "cannot_connect"

        return self.async_show_form(
            step_id="user",
            data_schema=vol.Schema({
                vol.Required("host"): str,
                vol.Required("username"): str,
                vol.Required("password"): str,
            }),
            errors=errors,
        )

    async def _test(self, data):
        try:
            timeout = aiohttp.ClientTimeout(total=10)

            async with aiohttp.ClientSession(timeout=timeout) as session:
                async with session.post(
                    f"https://{data['host']}:8443/v2/jwt/login",
                    json={
                        "username": data["username"],
                        "password": data["password"],
                    },
                    ssl=False,
                ) as resp:
                    return resp.status in (200, 201)

        except Exception:
            return False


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
                        coordinator.history.set_card_aliases(aliases)
                        return self.async_create_entry(
                            title="", data={**options, **limits, CONF_RFID_ALIASES: aliases}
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
            }),
            errors=errors,
        )
