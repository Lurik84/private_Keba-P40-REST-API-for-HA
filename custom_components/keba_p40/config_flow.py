import voluptuous as vol
import aiohttp

from homeassistant import config_entries
from homeassistant.core import callback
from homeassistant.exceptions import HomeAssistantError

from .const import CONF_ENABLE_20_A_SINGLE_PHASE, CONF_ENABLE_22_KW, DOMAIN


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
                    return resp.status == 200

        except Exception:
            return False


class KebaPowerOptionsFlow(config_entries.OptionsFlow):
    async def async_step_init(self, user_input=None):
        errors = {}
        values = self.config_entry.options if user_input is None else user_input
        if user_input is not None:
            coordinator = self.hass.data.get(DOMAIN, {}).get(self.config_entry.entry_id)
            if coordinator is None:
                errors["base"] = "integration_not_loaded"
            else:
                try:
                    await coordinator.set_power_limits(
                        user_input[CONF_ENABLE_22_KW], user_input[CONF_ENABLE_20_A_SINGLE_PHASE]
                    )
                except (HomeAssistantError, aiohttp.ClientError, TimeoutError):
                    errors["base"] = "limit_update_failed"
                else:
                    return self.async_create_entry(
                        title="", data={**self.config_entry.options, **user_input}
                    )

        return self.async_show_form(
            step_id="init",
            data_schema=vol.Schema({
                vol.Required(CONF_ENABLE_22_KW, default=values.get(CONF_ENABLE_22_KW, False)): bool,
                vol.Required(
                    CONF_ENABLE_20_A_SINGLE_PHASE,
                    default=values.get(CONF_ENABLE_20_A_SINGLE_PHASE, False),
                ): bool,
            }),
            errors=errors,
        )
