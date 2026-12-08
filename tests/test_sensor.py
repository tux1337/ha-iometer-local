"""Tests of polling behaviour: throttling, grace period, delay detection."""

from __future__ import annotations

from datetime import timedelta

from aiohttp import ClientError
from freezegun.api import FrozenDateTimeFactory
from homeassistant.core import HomeAssistant
from pytest_homeassistant.common import MockConfigEntry, async_fire_time_changed

from custom_components.iometer_local.const import DOMAIN

from .conftest import DEVICE_ID, HOST, METER

P = "iometer_1test0000000001"


def _entry(**options) -> MockConfigEntry:
    return MockConfigEntry(
        domain=DOMAIN, title=f"IOmeter {METER}", unique_id=DEVICE_ID, data={"host": HOST}, options=options
    )


async def _setup(hass, entry) -> None:
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()


def _serve(aioclient_mock, json_payload, status_payload, json_exc=None) -> None:
    aioclient_mock.clear_requests()
    if json_exc:
        aioclient_mock.get(f"http://{HOST}/v1/json", exc=json_exc)
    else:
        aioclient_mock.get(f"http://{HOST}/v1/json", json=json_payload)
    aioclient_mock.get(f"http://{HOST}/v1/status", json=status_payload)


async def _tick(hass, freezer: FrozenDateTimeFactory, seconds: float = 1) -> None:
    freezer.tick(timedelta(seconds=seconds))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()


async def test_power_follows_every_poll(
    hass: HomeAssistant, mock_bridge, json_payload, status_payload, freezer
) -> None:
    await _setup(hass, _entry())
    for power in (256, 300, 301):
        json_payload["power"] = power
        _serve(mock_bridge, json_payload, status_payload)
        await _tick(hass, freezer)
        assert hass.states.get(f"sensor.{P}_power").state == str(power)


async def test_power_threshold(hass: HomeAssistant, mock_bridge, json_payload, status_payload, freezer) -> None:
    await _setup(hass, _entry(power_threshold=10))
    json_payload["power"] = 260  # +5 W: below the threshold
    _serve(mock_bridge, json_payload, status_payload)
    await _tick(hass, freezer)
    assert hass.states.get(f"sensor.{P}_power").state == "255"
    json_payload["power"] = 270  # +15 W: written
    _serve(mock_bridge, json_payload, status_payload)
    await _tick(hass, freezer)
    assert hass.states.get(f"sensor.{P}_power").state == "270"
    json_payload["power"] = 271
    _serve(mock_bridge, json_payload, status_payload)
    await _tick(hass, freezer, 31)  # heartbeat
    assert hass.states.get(f"sensor.{P}_power").state == "271"


async def test_energy_interval(hass: HomeAssistant, mock_bridge, json_payload, status_payload, freezer) -> None:
    await _setup(hass, _entry(energy_interval=10))
    json_payload["energyCounterIn"] = 1553223.0
    _serve(mock_bridge, json_payload, status_payload)
    await _tick(hass, freezer)
    assert float(hass.states.get(f"sensor.{P}_total_consumption").state) == 1553.2225
    for _ in range(10):
        await _tick(hass, freezer)
    assert float(hass.states.get(f"sensor.{P}_total_consumption").state) == 1553.223


async def test_grace_period_then_unavailable(
    hass: HomeAssistant, mock_bridge, json_payload, status_payload, freezer
) -> None:
    await _setup(hass, _entry())
    _serve(mock_bridge, json_payload, status_payload, json_exc=ClientError())
    await _tick(hass, freezer, 5)
    assert hass.states.get(f"sensor.{P}_power").state == "255"  # kept within the grace period
    for _ in range(30):
        await _tick(hass, freezer)
    assert hass.states.get(f"sensor.{P}_power").state == "unavailable"
    json_payload["power"] = 280
    _serve(mock_bridge, json_payload, status_payload)
    await _tick(hass, freezer)
    assert hass.states.get(f"sensor.{P}_power").state == "280"


async def test_delayed_readings(hass: HomeAssistant, mock_bridge, json_payload, status_payload, freezer) -> None:
    await _setup(hass, _entry(delay_hold=60, age_baseline=11))
    delayed = f"binary_sensor.{P}_readings_delayed"
    assert hass.states.get(delayed).state == "off"
    for age in range(13000, 18001, 1000):  # the bridge stalls: agePower grows second by second
        json_payload["agePower"] = age
        _serve(mock_bridge, json_payload, status_payload)
        await _tick(hass, freezer)
    for _ in range(61):  # readings come again, 7 s late; flush the 60 s window
        await _tick(hass, freezer)
    assert float(hass.states.get(f"sensor.{P}_reading_delay").state) == 7.0
    assert hass.states.get(delayed).state == "off"  # hold time not over yet
    for _ in range(61):
        await _tick(hass, freezer)
    assert hass.states.get(delayed).state == "on"
    assert hass.states.get(delayed).attributes["baseline"] == 11
    json_payload["agePower"] = 11000
    _serve(mock_bridge, json_payload, status_payload)
    await _tick(hass, freezer)
    assert hass.states.get(delayed).state == "off"


async def test_clock_step_is_not_reported(
    hass: HomeAssistant, mock_bridge, json_payload, status_payload, freezer, hass_storage, caplog
) -> None:
    """agePower jumps by 30 s from one poll to the next while readings keep coming."""
    entry = _entry(delay_hold=0, age_baseline=11)
    await _setup(hass, entry)
    delayed = f"binary_sensor.{P}_readings_delayed"
    json_payload["agePower"] = 42000
    _serve(mock_bridge, json_payload, status_payload)
    for _ in range(61):
        await _tick(hass, freezer)
    assert hass.states.get(delayed).state == "off"
    assert hass.states.get(delayed).attributes["clock_offset"] == 30.0
    delay = hass.states.get(f"sensor.{P}_reading_delay")
    assert float(delay.state) == 1.0
    assert delay.attributes["clock_offset"] == 30.0
    assert delay.attributes["last_clock_step_size"] == 30.0
    assert delay.attributes["last_clock_step"] is not None
    assert "agePower jumped by 30.0 s" in caplog.text
    assert await hass.config_entries.async_unload(entry.entry_id)
    assert hass_storage[f"iometer_local.{entry.entry_id}"]["data"]["clock_offset"] == 30.0
