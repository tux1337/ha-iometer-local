"""Sensors of IOmeter Local."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
import time
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import (
    PERCENTAGE,
    SIGNAL_STRENGTH_DECIBELS_MILLIWATT,
    EntityCategory,
    UnitOfEnergy,
    UnitOfPower,
    UnitOfTime,
)
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.util import dt as dt_util

from . import IOmeterLocalConfigEntry, option
from .const import (
    CONF_ENERGY_INTERVAL,
    CONF_POWER_THRESHOLD,
    DEFAULT_ENERGY_INTERVAL,
    DEFAULT_POWER_THRESHOLD,
    POWER_HEARTBEAT,
)
from .delay import DelayTracker
from .entity import IOmeterLocalEntity, status_value


def _number(data: dict[str, Any], key: str) -> float | None:
    value = data.get(key)
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return value


@dataclass(frozen=True, kw_only=True)
class ReadingSensorDescription(SensorEntityDescription):
    """A sensor fed by /v1/json."""

    value_fn: Callable[[dict[str, Any], DelayTracker], Any]
    json_key: str | None = None  # created only when the bridge sends this key
    throttle: str | None = None  # "power" or "energy"


@dataclass(frozen=True, kw_only=True)
class StatusSensorDescription(SensorEntityDescription):
    """A sensor fed by /v1/status."""

    path: tuple[str, ...]
    optional: bool = False  # created only when the bridge sends this field


def _energy(key: str, translation_key: str, enabled: bool = True) -> ReadingSensorDescription:
    return ReadingSensorDescription(
        key=translation_key,
        translation_key=translation_key,
        json_key=key,
        native_unit_of_measurement=UnitOfEnergy.WATT_HOUR,
        suggested_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        suggested_display_precision=3,
        device_class=SensorDeviceClass.ENERGY,
        state_class=SensorStateClass.TOTAL_INCREASING,
        entity_registry_enabled_default=enabled,
        throttle="energy",
        value_fn=lambda data, _t, k=key: _number(data, k),
    )


def _phase(number: int) -> ReadingSensorDescription:
    key = f"powerPhase{number}"
    return ReadingSensorDescription(
        key=f"power_phase_{number}",
        translation_key="power_phase",
        translation_placeholders={"phase_number": str(number)},
        json_key=key,
        native_unit_of_measurement=UnitOfPower.WATT,
        device_class=SensorDeviceClass.POWER,
        state_class=SensorStateClass.MEASUREMENT,
        throttle="power",
        value_fn=lambda data, _t, k=key: _number(data, k),
    )


READING_SENSORS: tuple[ReadingSensorDescription, ...] = (
    ReadingSensorDescription(
        key="power",
        translation_key="power",
        native_unit_of_measurement=UnitOfPower.WATT,
        device_class=SensorDeviceClass.POWER,
        state_class=SensorStateClass.MEASUREMENT,
        throttle="power",
        value_fn=lambda data, _t: _number(data, "power"),
    ),
    ReadingSensorDescription(
        key="power_avg",
        translation_key="power_avg",
        json_key="powerAvg",
        native_unit_of_measurement=UnitOfPower.WATT,
        device_class=SensorDeviceClass.POWER,
        state_class=SensorStateClass.MEASUREMENT,
        entity_registry_enabled_default=False,
        value_fn=lambda data, _t: _number(data, "powerAvg"),
    ),
    _phase(1),
    _phase(2),
    _phase(3),
    _energy("energyCounterIn", "total_consumption"),
    _energy("energyCounterInT1", "consumption_tariff_t1"),
    _energy("energyCounterInT2", "consumption_tariff_t2"),
    _energy("energyCounterOut", "total_production"),
    ReadingSensorDescription(
        key="age_power",
        translation_key="age_power",
        json_key="agePower",
        native_unit_of_measurement=UnitOfTime.SECONDS,
        device_class=SensorDeviceClass.DURATION,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=0,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda data, _t: v / 1000 if (v := _number(data, "agePower")) is not None else None,
    ),
    ReadingSensorDescription(
        key="reading_delay",
        translation_key="reading_delay",
        json_key="agePower",
        native_unit_of_measurement=UnitOfTime.SECONDS,
        device_class=SensorDeviceClass.DURATION,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=0,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda _data, tracker: tracker.delay,
    ),
)

STATUS_SENSORS: tuple[StatusSensorDescription, ...] = (
    StatusSensorDescription(
        key="meter_number",
        translation_key="meter_number",
        entity_category=EntityCategory.DIAGNOSTIC,
        path=("meter", "number"),
    ),
    StatusSensorDescription(
        key="wifi_rssi",
        translation_key="wifi_rssi",
        native_unit_of_measurement=SIGNAL_STRENGTH_DECIBELS_MILLIWATT,
        device_class=SensorDeviceClass.SIGNAL_STRENGTH,
        state_class=SensorStateClass.MEASUREMENT,
        entity_category=EntityCategory.DIAGNOSTIC,
        path=("device", "bridge", "rssi"),
    ),
    StatusSensorDescription(
        key="core_bridge_rssi",
        translation_key="core_bridge_rssi",
        native_unit_of_measurement=SIGNAL_STRENGTH_DECIBELS_MILLIWATT,
        device_class=SensorDeviceClass.SIGNAL_STRENGTH,
        state_class=SensorStateClass.MEASUREMENT,
        entity_category=EntityCategory.DIAGNOSTIC,
        path=("device", "core", "rssi"),
    ),
    StatusSensorDescription(
        key="power_status",
        translation_key="power_status",
        device_class=SensorDeviceClass.ENUM,
        options=["battery", "wired"],
        entity_category=EntityCategory.DIAGNOSTIC,
        path=("device", "core", "powerStatus"),
    ),
    StatusSensorDescription(
        key="battery_level",
        translation_key="battery_level",
        native_unit_of_measurement=PERCENTAGE,
        device_class=SensorDeviceClass.BATTERY,
        state_class=SensorStateClass.MEASUREMENT,
        entity_category=EntityCategory.DIAGNOSTIC,
        path=("device", "core", "batteryLevel"),
        optional=True,
    ),
    StatusSensorDescription(
        key="pin_status",
        translation_key="pin_status",
        device_class=SensorDeviceClass.ENUM,
        options=["entered", "pending", "missing"],
        entity_category=EntityCategory.DIAGNOSTIC,
        path=("device", "core", "pinStatus"),
    ),
    StatusSensorDescription(
        key="bridge_version",
        translation_key="bridge_version",
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False,
        path=("device", "bridge", "version"),
    ),
    StatusSensorDescription(
        key="core_version",
        translation_key="core_version",
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False,
        path=("device", "core", "version"),
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: IOmeterLocalConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up the sensors."""
    data = entry.runtime_data
    status = data.status.data
    reading = data.reading.data
    entities: list[SensorEntity] = [
        IOmeterReadingSensor(data.reading, status, description, data.tracker)
        for description in READING_SENSORS
        if description.json_key is None or description.json_key in reading
    ]
    entities.extend(
        IOmeterStatusSensor(data.status, status, description)
        for description in STATUS_SENSORS
        if not description.optional or status_value(status, *description.path) is not None
    )
    async_add_entities(entities)


class IOmeterReadingSensor(IOmeterLocalEntity, SensorEntity):
    """A sensor fed by /v1/json, with optional write throttling."""

    entity_description: ReadingSensorDescription

    def __init__(self, coordinator, status, description, tracker: DelayTracker) -> None:
        """Initialize the sensor."""
        super().__init__(coordinator, status, description.key)
        self.entity_description = description
        self._tracker = tracker
        entry = coordinator.config_entry
        self._threshold = float(option(entry, CONF_POWER_THRESHOLD, DEFAULT_POWER_THRESHOLD))
        self._energy_interval = float(option(entry, CONF_ENERGY_INTERVAL, DEFAULT_ENERGY_INTERVAL))
        self._last_written: float | None = None
        self._written_available: bool | None = None
        self._attr_native_value = description.value_fn(coordinator.data, tracker)

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        """Baseline, age at publication and clock offset for the delay sensor."""
        if self.entity_description.key != "reading_delay":
            return None
        tracker = self._tracker
        step = tracker.last_clock_step
        return {
            "baseline": tracker.baseline,
            "age_at_publication": tracker.window_min,
            "learned_baseline": tracker.learned_baseline,
            "clock_offset": round(tracker.clock_offset, 1),
            "last_clock_step": dt_util.utc_from_timestamp(step[0]).isoformat() if step else None,
            "last_clock_step_size": round(step[1], 1) if step else None,
        }

    async def async_added_to_hass(self) -> None:
        """The initial value is written when the entity is added."""
        await super().async_added_to_hass()
        self._last_written = time.monotonic()
        self._written_available = self.available

    def _should_write(self, value: Any, now: float) -> bool:
        if self._last_written is None or value is None or self._attr_native_value is None:
            return True
        throttle = self.entity_description.throttle
        if throttle == "power" and self._threshold > 0:
            return (
                abs(value - self._attr_native_value) >= self._threshold or now - self._last_written >= POWER_HEARTBEAT
            )
        if throttle == "energy" and self._energy_interval > 0:
            return now - self._last_written >= self._energy_interval or value < self._attr_native_value
        return True

    @callback
    def _handle_coordinator_update(self) -> None:
        """Write the new value unless throttled."""
        value = self.entity_description.value_fn(self.coordinator.data, self._tracker)
        now = time.monotonic()
        available = self.available
        if available == self._written_available and not self._should_write(value, now):
            return
        self._attr_native_value = value
        self._last_written = now
        self._written_available = available
        self.async_write_ha_state()


class IOmeterStatusSensor(IOmeterLocalEntity, SensorEntity):
    """A sensor fed by /v1/status."""

    entity_description: StatusSensorDescription

    def __init__(self, coordinator, status, description: StatusSensorDescription) -> None:
        """Initialize the sensor."""
        super().__init__(coordinator, status, description.key)
        self.entity_description = description

    @property
    def native_value(self) -> Any:
        """Return the value from /v1/status."""
        value = status_value(self.coordinator.data, *self.entity_description.path)
        if self.entity_description.options is not None and value not in self.entity_description.options:
            return None
        return value
