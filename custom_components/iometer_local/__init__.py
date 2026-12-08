"""IOmeter Local: polls the IOmeter Bridge's local API."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import aiohttp
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_HOST, Platform
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.storage import Store

from . import api
from .api import IOmeterLocalClient
from .const import (
    CONF_AGE_BASELINE,
    CONF_DELAY_HOLD,
    CONF_DELAY_MARGIN,
    CONF_SCAN_INTERVAL,
    CONF_STATUS_INTERVAL,
    DEFAULT_AGE_BASELINE,
    DEFAULT_DELAY_HOLD,
    DEFAULT_DELAY_MARGIN,
    DEFAULT_SCAN_INTERVAL,
    DEFAULT_STATUS_INTERVAL,
    DOMAIN,
    STORAGE_VERSION,
)
from .coordinator import IOmeterReadingCoordinator, IOmeterStatusCoordinator
from .delay import MAX_GAP, WINDOW, DelayTracker

PLATFORMS: list[Platform] = [Platform.SENSOR, Platform.BINARY_SENSOR]


@dataclass
class IOmeterLocalData:
    """Runtime data of a config entry."""

    client: IOmeterLocalClient
    session: aiohttp.ClientSession
    reading: IOmeterReadingCoordinator
    status: IOmeterStatusCoordinator
    tracker: DelayTracker
    store: Store[dict[str, Any]]


type IOmeterLocalConfigEntry = ConfigEntry[IOmeterLocalData]


def option(entry: ConfigEntry, key: str, default: Any) -> Any:
    """Return an option, falling back to the default."""
    return entry.options.get(key, default)


async def async_setup_entry(hass: HomeAssistant, entry: IOmeterLocalConfigEntry) -> bool:
    """Set up IOmeter Local from a config entry."""
    session = api.create_session()
    try:
        return await _async_setup(hass, entry, session)
    except BaseException:
        await session.close()
        raise


async def _async_setup(hass: HomeAssistant, entry: IOmeterLocalConfigEntry, session: aiohttp.ClientSession) -> bool:
    client = IOmeterLocalClient(session, entry.data[CONF_HOST])

    store: Store[dict[str, Any]] = Store(hass, STORAGE_VERSION, f"{DOMAIN}.{entry.entry_id}")
    stored = await store.async_load() or {}
    scan_interval = float(option(entry, CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL))
    tracker = DelayTracker(
        margin=float(option(entry, CONF_DELAY_MARGIN, DEFAULT_DELAY_MARGIN)),
        hold=float(option(entry, CONF_DELAY_HOLD, DEFAULT_DELAY_HOLD)),
        fixed_baseline=float(option(entry, CONF_AGE_BASELINE, DEFAULT_AGE_BASELINE)) or None,
        history=stored.get("hourly_minima"),
        window=max(WINDOW, 3 * scan_interval),
        clock_offset=stored.get("clock_offset", 0.0),
        max_gap=max(MAX_GAP, 2.5 * scan_interval),
    )

    @callback
    def _save_history() -> None:
        store.async_delay_save(lambda: _stored(tracker), 10)

    reading = IOmeterReadingCoordinator(hass, entry, client, scan_interval, tracker, _save_history)
    status = IOmeterStatusCoordinator(
        hass, entry, client, float(option(entry, CONF_STATUS_INTERVAL, DEFAULT_STATUS_INTERVAL))
    )
    await status.async_config_entry_first_refresh()
    await reading.async_config_entry_first_refresh()

    entry.runtime_data = IOmeterLocalData(client, session, reading, status, tracker, store)
    entry.async_on_unload(entry.add_update_listener(_async_update_listener))
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


def _stored(tracker: DelayTracker) -> dict[str, Any]:
    """What survives a restart: the hourly minima and the clock offset."""
    return {"hourly_minima": tracker.export(), "clock_offset": round(tracker.clock_offset, 3)}


async def async_unload_entry(hass: HomeAssistant, entry: IOmeterLocalConfigEntry) -> bool:
    """Unload a config entry."""
    data = entry.runtime_data
    await data.store.async_save(_stored(data.tracker))
    unloaded = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unloaded:
        await data.session.close()
    return unloaded


async def _async_update_listener(hass: HomeAssistant, entry: IOmeterLocalConfigEntry) -> None:
    """Reload when the options change."""
    await hass.config_entries.async_reload(entry.entry_id)
