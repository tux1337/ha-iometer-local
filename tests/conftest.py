"""Fixtures for IOmeter Local tests."""

from __future__ import annotations

import asyncio
import copy
from typing import Any
from unittest.mock import patch

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.iometer_local.const import DOMAIN

pytest_plugins = "pytest_homeassistant_custom_component"

HOST = "192.0.2.10"
DEVICE_ID = "f0f2d298-aa67-4b22-9d3d-f099eca3066f"
METER = "1TEST0000000001"

# Shapes taken from a real bridge (app:build-110.5), identifiers replaced.
JSON_PAYLOAD: dict[str, Any] = {
    "power": 255,
    "powerAvg": 300,
    "agePower": 12000,
    "energyCounterIn": 1553222.5,
    "energyCounterOut": 101986,
}
STATUS_PAYLOAD: dict[str, Any] = {
    "__typename": "iometer.status.v1",
    "installationId": "00000000-0000-4000-8000-000000000001",
    "meter": {"number": METER},
    "device": {
        "bridge": {"rssi": -65, "version": "app:build-110.5, idf:v5.5.4"},
        "id": DEVICE_ID,
        "core": {
            "connectionStatus": "connected",
            "rssi": -69,
            "version": "build-82.8",
            "powerStatus": "wired",
            "attachmentStatus": "attached",
            "pinStatus": "entered",
        },
    },
}


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations):
    """Enable custom integrations in all tests."""
    return


@pytest.fixture(autouse=True)
def mock_create_session(aioclient_mock):
    """Route the integration's own force_close session through the HTTP mock."""
    with patch(
        "custom_components.iometer_local.api.create_session",
        side_effect=lambda: aioclient_mock.create_session(asyncio.get_running_loop()),
    ):
        yield


@pytest.fixture
def json_payload() -> dict[str, Any]:
    return copy.deepcopy(JSON_PAYLOAD)


@pytest.fixture
def status_payload() -> dict[str, Any]:
    return copy.deepcopy(STATUS_PAYLOAD)


@pytest.fixture
def mock_bridge(aioclient_mock, json_payload, status_payload):
    """Register the two endpoints of a healthy bridge."""
    aioclient_mock.get(f"http://{HOST}/v1/json", json=json_payload)
    aioclient_mock.get(f"http://{HOST}/v1/status", json=status_payload)
    return aioclient_mock


@pytest.fixture
def config_entry() -> MockConfigEntry:
    return MockConfigEntry(
        domain=DOMAIN,
        title=f"IOmeter {METER}",
        unique_id=DEVICE_ID,
        data={"host": HOST},
        options={"delay_hold": 0},
    )
