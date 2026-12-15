"""Config flows for the EnOcean integration.

Modified for HA-VMI_Purevent_EnOcean. See docs/provenance.md.
"""

from typing import Any

import voluptuous as vol

from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlow,
)
from homeassistant.const import CONF_DEVICE
from homeassistant.core import callback
from homeassistant.helpers.selector import (
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
)

from . import dongle
from .const import DOMAIN, ERROR_INVALID_DONGLE_PATH, LOGGER
from .dashboard_panel import PANEL_PATH, async_setup_dashboard_panel
from .purevent import (
    DEFAULT_FILTER_REPLACEMENT_DAYS,
    EXPERIMENTAL_COMMANDS,
    FILTER_REPLACEMENT_DAYS,
)


class EnOceanFlowHandler(ConfigFlow, domain=DOMAIN):
    """Handle the enOcean config flows."""

    VERSION = 1
    MANUAL_PATH_VALUE = "manual"

    def __init__(self) -> None:
        """Initialize the EnOcean config flow."""
        self.dongle_path = None
        self.discovery_info = None

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        return PureventOptionsFlow()

    async def async_step_import(self, import_data: dict[str, Any]) -> ConfigFlowResult:
        """Import a yaml configuration."""

        if not await self.validate_enocean_conf(import_data):
            LOGGER.warning(
                "Cannot import yaml configuration: %s is not a valid dongle path",
                import_data[CONF_DEVICE],
            )
            return self.async_abort(reason="invalid_dongle_path")

        return self.create_enocean_entry(import_data)

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Handle an EnOcean config flow start."""
        return await self.async_step_detect()

    async def async_step_detect(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Propose a list of detected dongles."""
        errors = {}
        if user_input is not None:
            if user_input[CONF_DEVICE] == self.MANUAL_PATH_VALUE:
                return await self.async_step_manual()
            if await self.validate_enocean_conf(user_input):
                return self.create_enocean_entry(user_input)
            errors = {CONF_DEVICE: ERROR_INVALID_DONGLE_PATH}

        devices = await self.hass.async_add_executor_job(dongle.detect)
        if len(devices) == 0:
            return await self.async_step_manual(user_input)
        devices.append(self.MANUAL_PATH_VALUE)

        return self.async_show_form(
            step_id="detect",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_DEVICE): SelectSelector(
                        SelectSelectorConfig(
                            options=devices,
                            translation_key="devices",
                            mode=SelectSelectorMode.LIST,
                        )
                    )
                }
            ),
            errors=errors,
        )

    async def async_step_manual(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Request manual USB dongle path."""
        default_value = None
        errors = {}
        if user_input is not None:
            if await self.validate_enocean_conf(user_input):
                return self.create_enocean_entry(user_input)
            default_value = user_input[CONF_DEVICE]
            errors = {CONF_DEVICE: ERROR_INVALID_DONGLE_PATH}

        return self.async_show_form(
            step_id="manual",
            data_schema=vol.Schema(
                {vol.Required(CONF_DEVICE, default=default_value): str}
            ),
            errors=errors,
        )

    async def validate_enocean_conf(self, user_input) -> bool:
        """Return True if the user_input contains a valid dongle path."""
        dongle_path = user_input[CONF_DEVICE]
        return await self.hass.async_add_executor_job(dongle.validate_path, dongle_path)

    def create_enocean_entry(self, user_input):
        """Create an entry for the provided configuration."""
        return self.async_create_entry(title="EnOcean", data=user_input)

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Reconfigure the USB dongle path without losing paired devices."""
        reconfigure_entry = self._get_reconfigure_entry()
        current_device = reconfigure_entry.data.get(CONF_DEVICE)
        errors: dict[str, str] = {}

        if user_input is not None:
            selected = user_input[CONF_DEVICE]
            if selected == self.MANUAL_PATH_VALUE:
                return await self.async_step_reconfigure_manual()
            if selected == current_device or await self.validate_enocean_conf(user_input):
                return self.async_update_reload_and_abort(
                    reconfigure_entry,
                    data={**reconfigure_entry.data, CONF_DEVICE: selected},
                )
            errors = {CONF_DEVICE: ERROR_INVALID_DONGLE_PATH}

        devices = await self.hass.async_add_executor_job(dongle.detect)
        if current_device and current_device not in devices:
            devices.insert(0, current_device)
        if not devices:
            return await self.async_step_reconfigure_manual()
        devices.append(self.MANUAL_PATH_VALUE)

        return self.async_show_form(
            step_id="reconfigure",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_DEVICE, default=current_device): SelectSelector(
                        SelectSelectorConfig(
                            options=devices,
                            translation_key="devices",
                            mode=SelectSelectorMode.LIST,
                        )
                    )
                }
            ),
            errors=errors,
        )

    async def async_step_reconfigure_manual(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Reconfigure the USB dongle path manually."""
        reconfigure_entry = self._get_reconfigure_entry()
        current_device = reconfigure_entry.data.get(CONF_DEVICE)
        default_value = current_device
        errors: dict[str, str] = {}

        if user_input is not None:
            selected = user_input[CONF_DEVICE]
            if selected == current_device or await self.validate_enocean_conf(user_input):
                return self.async_update_reload_and_abort(
                    reconfigure_entry,
                    data={**reconfigure_entry.data, CONF_DEVICE: selected},
                )
            default_value = selected
            errors = {CONF_DEVICE: ERROR_INVALID_DONGLE_PATH}

        return self.async_show_form(
            step_id="reconfigure_manual",
            data_schema=vol.Schema(
                {vol.Required(CONF_DEVICE, default=default_value): str}
            ),
            errors=errors,
        )


class PureventOptionsFlow(OptionsFlow):
    """Offer the dashboard, filter cycle and experimental radio settings."""

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        return self.async_show_menu(
            step_id="init", menu_options=["dashboard", "filter", "radio"]
        )

    async def async_step_dashboard(self, user_input=None) -> ConfigFlowResult:
        await async_setup_dashboard_panel(self.hass)
        if user_input is not None:
            return self.async_abort(reason="dashboard_link")
        return self.async_show_form(
            step_id="dashboard",
            description_placeholders={"dashboard_url": f"/{PANEL_PATH}"},
            last_step=True,
        )

    async def async_step_filter(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        if user_input is not None:
            return self.async_create_entry(
                title="", data={**self.config_entry.options, **user_input}
            )

        return self.async_show_form(
            step_id="filter",
            data_schema=vol.Schema({
                vol.Required(
                    FILTER_REPLACEMENT_DAYS,
                    default=self.config_entry.options.get(
                        FILTER_REPLACEMENT_DAYS, DEFAULT_FILTER_REPLACEMENT_DAYS
                    ),
                ): vol.All(vol.Coerce(int), vol.Range(min=30, max=1095)),
            }),
        )

    async def async_step_radio(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        if user_input is not None:
            return self.async_create_entry(
                title="", data={**self.config_entry.options, **user_input}
            )

        return self.async_show_form(
            step_id="radio",
            data_schema=vol.Schema({
                vol.Required(
                    EXPERIMENTAL_COMMANDS,
                    default=self.config_entry.options.get(EXPERIMENTAL_COMMANDS, False),
                ): bool,
            }),
        )
