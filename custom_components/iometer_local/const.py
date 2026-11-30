"""Constants for the IOmeter Local integration."""

from __future__ import annotations

from typing import Final

DOMAIN: Final = "iometer_local"

CONF_SCAN_INTERVAL: Final = "scan_interval"
CONF_STATUS_INTERVAL: Final = "status_interval"
CONF_POWER_THRESHOLD: Final = "power_threshold"
CONF_ENERGY_INTERVAL: Final = "energy_interval"
CONF_DELAY_MARGIN: Final = "delay_margin"
CONF_DELAY_HOLD: Final = "delay_hold"
CONF_AGE_BASELINE: Final = "age_baseline"

DEFAULT_SCAN_INTERVAL: Final = 1  # s, matches the bridge's real-time setting
DEFAULT_STATUS_INTERVAL: Final = 30  # s
DEFAULT_POWER_THRESHOLD: Final = 0  # W, 0 writes every change
DEFAULT_ENERGY_INTERVAL: Final = 10  # s between writes of the energy counters, 0 writes every change
DEFAULT_DELAY_MARGIN: Final = 4.0  # s above the learned baseline that counts as delayed
DEFAULT_DELAY_HOLD: Final = 120  # s the margin must be exceeded before the problem sensor turns on
DEFAULT_AGE_BASELINE: Final = 0.0  # s, 0 learns the baseline automatically

POWER_HEARTBEAT: Final = 30.0  # s, the power sensor is written at least this often
GRACE_PERIOD: Final = 30.0  # s, failed polls within this time keep the last data instead of going unavailable
JSON_TIMEOUT: Final = 3.0  # s
STATUS_TIMEOUT: Final = 10.0  # s

STORAGE_VERSION: Final = 1
STORAGE_SAVE_DELAY: Final = 600  # s
