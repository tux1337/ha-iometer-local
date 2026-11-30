"""Diagnostics for IOmeter Local."""

from __future__ import annotations

from typing import Any

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.core import HomeAssistant

from . import IOmeterLocalConfigEntry

TO_REDACT = {"installationId", "number", "id", "serial"}


async def async_get_config_entry_diagnostics(hass: HomeAssistant, entry: IOmeterLocalConfigEntry) -> dict[str, Any]:
    """Return diagnostics for a config entry."""
    data = entry.runtime_data
    return {
        "options": dict(entry.options),
        "reading": data.reading.data,
        "status": async_redact_data(data.status.data, TO_REDACT),
        "delay": data.tracker.as_dict(),
        "reading_last_update_success": data.reading.last_update_success,
        "status_last_update_success": data.status.last_update_success,
    }
