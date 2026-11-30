"""Base entity for IOmeter Local."""

from __future__ import annotations

from typing import Any

from homeassistant.const import CONF_HOST
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity, DataUpdateCoordinator

from .const import DOMAIN


def status_value(status: dict[str, Any] | None, *path: str) -> Any:
    """Return a nested value of /v1/status, None if any part is missing."""
    value: Any = status
    for key in path:
        if not isinstance(value, dict):
            return None
        value = value.get(key)
    return value


class IOmeterLocalEntity(CoordinatorEntity[DataUpdateCoordinator[dict[str, Any]]]):
    """An entity of the IOmeter device."""

    _attr_has_entity_name = True

    def __init__(
        self,
        coordinator: DataUpdateCoordinator[dict[str, Any]],
        status: dict[str, Any],
        key: str,
    ) -> None:
        """Initialize the entity."""
        super().__init__(coordinator)
        entry = coordinator.config_entry
        assert entry is not None
        device_id = status_value(status, "device", "id") or entry.unique_id or entry.entry_id
        self._attr_unique_id = f"{device_id}_{key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, device_id)},
            name=entry.title,
            manufacturer="IOmeter GmbH",
            model="IOmeter Bridge + Core",
            serial_number=status_value(status, "meter", "number"),
            sw_version=status_value(status, "device", "bridge", "version"),
            configuration_url=f"http://{entry.data[CONF_HOST]}/",
        )
