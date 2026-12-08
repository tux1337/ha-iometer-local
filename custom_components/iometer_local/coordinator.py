"""Data update coordinators for IOmeter Local."""

from __future__ import annotations

from collections.abc import Callable
from datetime import timedelta
import logging
import time
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .api import IOmeterError, IOmeterLocalClient
from .const import DOMAIN, GRACE_PERIOD, JSON_TIMEOUT, STATUS_TIMEOUT
from .delay import DelayTracker

_LOGGER = logging.getLogger(__name__)


class _GraceCoordinator(DataUpdateCoordinator[dict[str, Any]]):
    """Keeps the last data for a short while when a poll fails.

    At one poll per second a single lost request would otherwise flip every entity to
    unavailable and back.
    """

    def __init__(
        self,
        hass: HomeAssistant,
        entry: ConfigEntry,
        client: IOmeterLocalClient,
        name: str,
        interval: float,
        grace: float,
    ) -> None:
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=f"{DOMAIN} {name} {client.host}",
            update_interval=timedelta(seconds=interval),
            always_update=True,
        )
        self.client = client
        self._grace = grace
        self._last_success: float | None = None

    async def _fetch(self) -> dict[str, Any]:
        raise NotImplementedError

    async def _async_update_data(self) -> dict[str, Any]:
        try:
            data = await self._fetch()
        except IOmeterError as err:
            if (
                self.data is not None
                and self._last_success is not None
                and time.monotonic() - self._last_success < self._grace
            ):
                _LOGGER.debug("%s, keeping the last data: %s", self.name, err)
                return self.data
            raise UpdateFailed(str(err)) from err
        self._last_success = time.monotonic()
        return data


class IOmeterReadingCoordinator(_GraceCoordinator):
    """Polls /v1/json: power, energy counters and agePower."""

    def __init__(
        self,
        hass: HomeAssistant,
        entry: ConfigEntry,
        client: IOmeterLocalClient,
        interval: float,
        tracker: DelayTracker,
        on_history: Callable[[], None] | None = None,
    ) -> None:
        super().__init__(hass, entry, client, "reading", interval, max(GRACE_PERIOD, 3 * interval))
        self.tracker = tracker
        self._on_history = on_history

    async def _fetch(self) -> dict[str, Any]:
        sent = time.monotonic()
        data = await self.client.get_json(JSON_TIMEOUT)
        received = time.monotonic()
        tracker = self.tracker
        changed = tracker.add((sent + received) / 2, time.time(), data.get("agePower"), received - sent)
        if tracker.new_clock_step is not None:
            _LOGGER.warning(
                "%s: agePower jumped by %.1f s while readings kept coming. That is a step of the "
                "clock that time-stamps the readings, not a delay; offset now %.1f s",
                self.client.host,
                tracker.new_clock_step,
                tracker.clock_offset,
            )
        if changed and self._on_history:
            self._on_history()
        return data


class IOmeterStatusCoordinator(_GraceCoordinator):
    """Polls /v1/status: bridge and core state."""

    def __init__(
        self,
        hass: HomeAssistant,
        entry: ConfigEntry,
        client: IOmeterLocalClient,
        interval: float,
    ) -> None:
        super().__init__(hass, entry, client, "status", interval, 3 * interval)

    async def _fetch(self) -> dict[str, Any]:
        return await self.client.get_status(STATUS_TIMEOUT)
