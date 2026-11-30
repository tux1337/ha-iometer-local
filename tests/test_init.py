"""Tests of setup, entities and unload."""

from __future__ import annotations

from aiohttp import ClientError
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er

from .conftest import HOST

P = "iometer_1test0000000001"


async def test_setup_creates_entities(hass: HomeAssistant, mock_bridge, config_entry) -> None:
    config_entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()
    assert config_entry.state is ConfigEntryState.LOADED

    assert hass.states.get(f"sensor.{P}_power").state == "255"
    consumption = hass.states.get(f"sensor.{P}_total_consumption")
    assert consumption.attributes["unit_of_measurement"] == "kWh"
    assert float(consumption.state) == 1553.2225
    assert float(hass.states.get(f"sensor.{P}_total_production").state) == 101.986
    assert hass.states.get(f"sensor.{P}_reading_age_agepower").state == "12.0"
    assert hass.states.get(f"sensor.{P}_wi_fi_signal_strength").state == "-65"
    assert hass.states.get(f"sensor.{P}_core_power_supply").state == "wired"
    assert hass.states.get(f"sensor.{P}_pin_status").state == "entered"
    assert hass.states.get(f"binary_sensor.{P}_core_connection").state == "on"
    assert hass.states.get(f"binary_sensor.{P}_core_attached").state == "on"
    # Not sent by this bridge: no phase, tariff or battery entities
    registry = er.async_get(hass)
    entities = er.async_entries_for_config_entry(registry, config_entry.entry_id)
    keys = {e.unique_id.rsplit("_", 1)[-1] for e in entities}
    assert not any(e.unique_id.endswith(("power_phase_1", "consumption_tariff_t1", "battery_level")) for e in entities)
    assert "delayed" in keys


async def test_setup_retries_when_unreachable(hass: HomeAssistant, aioclient_mock, config_entry) -> None:
    aioclient_mock.get(f"http://{HOST}/v1/status", exc=ClientError())
    config_entry.add_to_hass(hass)
    await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()
    assert config_entry.state is ConfigEntryState.SETUP_RETRY


async def test_unload_saves_history(hass: HomeAssistant, mock_bridge, config_entry, hass_storage) -> None:
    config_entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()
    assert await hass.config_entries.async_unload(config_entry.entry_id)
    await hass.async_block_till_done()
    assert config_entry.state is ConfigEntryState.NOT_LOADED
    stored = hass_storage[f"iometer_local.{config_entry.entry_id}"]["data"]["hourly_minima"]
    assert stored and stored[0][1] == 12.0


async def test_requests_close_the_connection(hass: HomeAssistant, mock_bridge, config_entry) -> None:
    """No idle keep-alive connections to the bridge."""
    config_entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()
    assert mock_bridge.mock_calls
    for _method, _url, _data, headers in mock_bridge.mock_calls:
        assert headers["Connection"] == "close"


async def test_all_binary_sensors_are_diagnostic(hass: HomeAssistant, mock_bridge, config_entry) -> None:
    """Bridges such as HomeKit skip diagnostic entities instead of showing occupancy sensors."""
    config_entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()
    registry = er.async_get(hass)
    binaries = [
        e for e in er.async_entries_for_config_entry(registry, config_entry.entry_id) if e.domain == "binary_sensor"
    ]
    assert binaries
    assert all(e.entity_category is er.EntityCategory.DIAGNOSTIC for e in binaries)
