"""Binary sensors of IOmeter Local."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
    BinarySensorEntityDescription,
)
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import IOmeterLocalConfigEntry
from .entity import IOmeterLocalEntity, status_value


@dataclass(frozen=True, kw_only=True)
class StatusBinaryDescription(BinarySensorEntityDescription):
    """A binary sensor fed by /v1/status."""

    path: tuple[str, ...]
    on_value: str


STATUS_BINARY_SENSORS: tuple[StatusBinaryDescription, ...] = (
    StatusBinaryDescription(
        key="core_connection",
        translation_key="core_connection",
        device_class=BinarySensorDeviceClass.CONNECTIVITY,
        entity_category=EntityCategory.DIAGNOSTIC,
        path=("device", "core", "connectionStatus"),
        on_value="connected",
    ),
    StatusBinaryDescription(
        key="core_attachment",
        translation_key="core_attachment",
        entity_category=EntityCategory.DIAGNOSTIC,
        path=("device", "core", "attachmentStatus"),
        on_value="attached",
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: IOmeterLocalConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up the binary sensors."""
    data = entry.runtime_data
    status = data.status.data
    entities: list[BinarySensorEntity] = [
        IOmeterStatusBinarySensor(data.status, status, description) for description in STATUS_BINARY_SENSORS
    ]
    if "agePower" in data.reading.data:
        entities.append(IOmeterDelayedSensor(data.reading, status, data.tracker))
    async_add_entities(entities)


class IOmeterStatusBinarySensor(IOmeterLocalEntity, BinarySensorEntity):
    """A binary sensor fed by /v1/status."""

    entity_description: StatusBinaryDescription

    def __init__(self, coordinator, status, description: StatusBinaryDescription) -> None:
        """Initialize the binary sensor."""
        super().__init__(coordinator, status, description.key)
        self.entity_description = description

    @property
    def is_on(self) -> bool | None:
        """Return the state from /v1/status."""
        value = status_value(self.coordinator.data, *self.entity_description.path)
        return None if value is None else value == self.entity_description.on_value


class IOmeterDelayedSensor(IOmeterLocalEntity, BinarySensorEntity):
    """On while the bridge delivers its readings late.

    Fix on the device: switch the update interval in the IOmeter app to energy saving and
    back to real time.
    """

    _attr_device_class = BinarySensorDeviceClass.PROBLEM
    # Diagnostic: bridges to other ecosystems (HomeKit) skip it instead of showing it as an
    # occupancy sensor, and it stays off the default dashboard.
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_translation_key = "readings_delayed"

    def __init__(self, coordinator, status, tracker) -> None:
        """Initialize the binary sensor."""
        super().__init__(coordinator, status, "readings_delayed")
        self._tracker = tracker

    @property
    def is_on(self) -> bool | None:
        """Return True while the readings are delayed."""
        return self._tracker.delayed

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Delay estimate and baseline."""
        return {
            "delay": self._tracker.delay,
            "baseline": self._tracker.baseline,
            "margin": self._tracker.margin,
            "clock_offset": round(self._tracker.clock_offset, 1),
        }
