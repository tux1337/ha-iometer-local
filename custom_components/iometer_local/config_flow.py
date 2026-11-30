"""Config flow for IOmeter Local."""

from __future__ import annotations

from typing import Any

from homeassistant.config_entries import ConfigEntry, ConfigFlow, ConfigFlowResult, OptionsFlow
from homeassistant.const import CONF_HOST
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import selector
from homeassistant.helpers.aiohttp_client import async_get_clientsession
import voluptuous as vol

try:
    from homeassistant.helpers.service_info.zeroconf import ZeroconfServiceInfo
except ImportError:  # Home Assistant before 2025.1
    from homeassistant.components.zeroconf import ZeroconfServiceInfo  # type: ignore[no-redef]

from .api import IOmeterConnectionError, IOmeterInvalidResponse, IOmeterLocalClient
from .const import (
    CONF_AGE_BASELINE,
    CONF_DELAY_HOLD,
    CONF_DELAY_MARGIN,
    CONF_ENERGY_INTERVAL,
    CONF_POWER_THRESHOLD,
    CONF_SCAN_INTERVAL,
    CONF_STATUS_INTERVAL,
    DEFAULT_AGE_BASELINE,
    DEFAULT_DELAY_HOLD,
    DEFAULT_DELAY_MARGIN,
    DEFAULT_ENERGY_INTERVAL,
    DEFAULT_POWER_THRESHOLD,
    DEFAULT_SCAN_INTERVAL,
    DEFAULT_STATUS_INTERVAL,
    DOMAIN,
    JSON_TIMEOUT,
    STATUS_TIMEOUT,
)


async def _probe(hass: HomeAssistant, host: str) -> tuple[str, str]:
    """Check that the host is an IOmeter Bridge. Returns (device id, meter number)."""
    client = IOmeterLocalClient(async_get_clientsession(hass), host)
    status = await client.get_status(STATUS_TIMEOUT)
    await client.get_json(JSON_TIMEOUT)
    device_id = status.get("device", {}).get("id")
    meter_number = (status.get("meter") or {}).get("number") or ""
    if not device_id:
        raise IOmeterInvalidResponse("/v1/status contains no device id")
    return str(device_id), str(meter_number)


class IOmeterLocalConfigFlow(ConfigFlow, domain=DOMAIN):
    """Config flow for an IOmeter Bridge."""

    VERSION = 1

    def __init__(self) -> None:
        """Initialize the flow."""
        self._host = ""
        self._meter_number = ""

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Set up by IP address or host name."""
        errors: dict[str, str] = {}
        if user_input is not None:
            host = user_input[CONF_HOST].strip()
            try:
                device_id, meter_number = await _probe(self.hass, host)
            except IOmeterConnectionError:
                errors["base"] = "cannot_connect"
            except IOmeterInvalidResponse:
                errors["base"] = "invalid_response"
            else:
                await self.async_set_unique_id(device_id)
                self._abort_if_unique_id_configured(updates={CONF_HOST: host})
                return self.async_create_entry(title=_title(meter_number), data={CONF_HOST: host})
        return self.async_show_form(
            step_id="user",
            data_schema=vol.Schema({vol.Required(CONF_HOST): str}),
            errors=errors,
        )

    async def async_step_zeroconf(self, discovery_info: ZeroconfServiceInfo) -> ConfigFlowResult:
        """Set up a bridge found by mDNS."""
        host = discovery_info.host
        try:
            device_id, meter_number = await _probe(self.hass, host)
        except (IOmeterConnectionError, IOmeterInvalidResponse):
            return self.async_abort(reason="cannot_connect")
        await self.async_set_unique_id(device_id)
        self._abort_if_unique_id_configured(updates={CONF_HOST: host})
        self._host, self._meter_number = host, meter_number
        self.context["title_placeholders"] = {"name": _title(meter_number)}
        return await self.async_step_zeroconf_confirm()

    async def async_step_zeroconf_confirm(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Confirm a discovered bridge."""
        if user_input is not None:
            return self.async_create_entry(title=_title(self._meter_number), data={CONF_HOST: self._host})
        return self.async_show_form(
            step_id="zeroconf_confirm",
            description_placeholders={"meter_number": self._meter_number, "host": self._host},
        )

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        """Return the options flow."""
        return IOmeterLocalOptionsFlow()


def _title(meter_number: str) -> str:
    return f"IOmeter {meter_number}".strip()


def _seconds(minimum: float, maximum: float, step: float = 1) -> selector.NumberSelector:
    return selector.NumberSelector(
        selector.NumberSelectorConfig(
            min=minimum,
            max=maximum,
            step=step,
            unit_of_measurement="s",
            mode=selector.NumberSelectorMode.BOX,
        )
    )


class IOmeterLocalOptionsFlow(OptionsFlow):
    """Polling intervals, write throttling and delay detection."""

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Show the options."""
        if user_input is not None:
            return self.async_create_entry(data=user_input)
        current = self.config_entry.options
        schema = vol.Schema(
            {
                vol.Required(
                    CONF_SCAN_INTERVAL, default=current.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL)
                ): _seconds(1, 60),
                vol.Required(
                    CONF_STATUS_INTERVAL, default=current.get(CONF_STATUS_INTERVAL, DEFAULT_STATUS_INTERVAL)
                ): _seconds(10, 3600),
                vol.Required(
                    CONF_POWER_THRESHOLD, default=current.get(CONF_POWER_THRESHOLD, DEFAULT_POWER_THRESHOLD)
                ): selector.NumberSelector(
                    selector.NumberSelectorConfig(
                        min=0, max=1000, step=1, unit_of_measurement="W", mode=selector.NumberSelectorMode.BOX
                    )
                ),
                vol.Required(
                    CONF_ENERGY_INTERVAL, default=current.get(CONF_ENERGY_INTERVAL, DEFAULT_ENERGY_INTERVAL)
                ): _seconds(0, 3600),
                vol.Required(CONF_DELAY_MARGIN, default=current.get(CONF_DELAY_MARGIN, DEFAULT_DELAY_MARGIN)): _seconds(
                    1, 600, 0.5
                ),
                vol.Required(CONF_DELAY_HOLD, default=current.get(CONF_DELAY_HOLD, DEFAULT_DELAY_HOLD)): _seconds(
                    0, 3600
                ),
                vol.Required(CONF_AGE_BASELINE, default=current.get(CONF_AGE_BASELINE, DEFAULT_AGE_BASELINE)): _seconds(
                    0, 600, 0.5
                ),
            }
        )
        return self.async_show_form(step_id="init", data_schema=schema)
