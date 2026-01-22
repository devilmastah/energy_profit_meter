from __future__ import annotations

import voluptuous as vol

from homeassistant import config_entries
from homeassistant.helpers import selector

from .const import (
    DOMAIN,
    CONF_PREFIX,
    CONF_MODE,
    CONF_POWER_SIGNED,
    CONF_POWER_USAGE,
    CONF_POWER_PRODUCTION,
    CONF_PRICE_BUY,
    CONF_PRICE_SELL,
    CONF_DEADBAND_W,
    MODE_SIGNED,
    MODE_SPLIT,
)


class EnergyProfitMeterFlow(config_entries.ConfigFlow, domain=DOMAIN):
    VERSION = 1

    async def async_step_user(self, user_input=None):
        errors = {}

        if user_input is not None:
            prefix = user_input[CONF_PREFIX].strip().lower()
            if not prefix:
                errors["base"] = "invalid_prefix"
            else:
                return self.async_create_entry(title=prefix, data=user_input)

        schema = vol.Schema(
            {
                vol.Required(CONF_PREFIX): str,
                vol.Required(CONF_MODE, default=MODE_SIGNED): vol.In([MODE_SIGNED, MODE_SPLIT]),
                vol.Optional(CONF_POWER_SIGNED): selector.EntitySelector(
                    selector.EntitySelectorConfig(domain="sensor")
                ),
                vol.Optional(CONF_POWER_USAGE): selector.EntitySelector(
                    selector.EntitySelectorConfig(domain="sensor")
                ),
                vol.Optional(CONF_POWER_PRODUCTION): selector.EntitySelector(
                    selector.EntitySelectorConfig(domain="sensor")
                ),
                vol.Required(CONF_PRICE_BUY): selector.EntitySelector(
                    selector.EntitySelectorConfig(domain="sensor")
                ),
                vol.Required(CONF_PRICE_SELL): selector.EntitySelector(
                    selector.EntitySelectorConfig(domain="sensor")
                ),
                vol.Optional(CONF_DEADBAND_W, default=2.0): vol.Coerce(float),
            }
        )

        return self.async_show_form(step_id="user", data_schema=schema, errors=errors)
