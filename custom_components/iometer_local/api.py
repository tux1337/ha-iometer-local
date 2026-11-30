"""Minimal polling client for the IOmeter Bridge local API.

Only short GET requests are used. The bridge also offers Server-Sent Events, but an SSE
connection that dies silently (Wi-Fi drop, firewall state loss, client gone) stalls the
bridge's publishing path, and afterwards every reading is delivered late until the
update interval is toggled in the IOmeter app. Plain polling does not trigger this.
See https://github.com/energy-smart-control/iometer.py/issues/4
"""

from __future__ import annotations

import asyncio
from typing import Any

import aiohttp

# Every request runs on a fresh connection that is closed after the reply. An idle keep-alive
# connection would hold one of the bridge's few HTTP workers, and only requests on fresh
# connections were shown not to stall the bridge when the network path breaks. aiohttp keeps
# connections alive even with "Connection: close" in the request, so the session itself must
# close them (see create_session).
_HEADERS = {"Accept": "application/json", "Connection": "close"}


def create_session() -> aiohttp.ClientSession:
    """Return a session that closes every connection after the reply.

    The caller owns the session and has to close it.
    """
    return aiohttp.ClientSession(connector=aiohttp.TCPConnector(force_close=True))


class IOmeterError(Exception):
    """Base error of the client."""


class IOmeterConnectionError(IOmeterError):
    """The bridge could not be reached or answered with an error."""


class IOmeterInvalidResponse(IOmeterError):
    """The bridge answered with something that is not the expected JSON."""


class IOmeterLocalClient:
    """Talks to one IOmeter Bridge.

    The bridge serves HTTP with a small shared pool of workers, so requests to the same
    bridge are serialized with a lock.
    """

    def __init__(self, session: aiohttp.ClientSession, host: str) -> None:
        """Initialize the client."""
        self._session = session
        self.host = host
        self._lock = asyncio.Lock()

    async def _get(self, path: str, timeout: float) -> dict[str, Any]:
        url = f"http://{self.host}{path}"
        async with self._lock:
            try:
                async with asyncio.timeout(timeout):
                    async with self._session.get(url, headers=_HEADERS) as response:
                        if response.status != 200:
                            raise IOmeterConnectionError(f"{url} answered HTTP {response.status}")
                        data = await response.json(content_type=None)
            except TimeoutError as err:
                raise IOmeterConnectionError(f"Timeout while requesting {url}") from err
            except aiohttp.ClientError as err:
                raise IOmeterConnectionError(f"Error while requesting {url}: {err}") from err
            except ValueError as err:
                raise IOmeterInvalidResponse(f"{url} did not return JSON") from err
        if not isinstance(data, dict):
            raise IOmeterInvalidResponse(f"{url} did not return a JSON object")
        return data

    async def get_json(self, timeout: float) -> dict[str, Any]:
        """Return the flat reading of /v1/json (power, counters, agePower)."""
        data = await self._get("/v1/json", timeout)
        if not any(isinstance(data.get(key), (int, float)) for key in ("power", "energyCounterIn")):
            raise IOmeterInvalidResponse("/v1/json contains neither power nor energyCounterIn")
        return data

    async def get_status(self, timeout: float) -> dict[str, Any]:
        """Return /v1/status (bridge and core state)."""
        data = await self._get("/v1/status", timeout)
        if not isinstance(data.get("device"), dict):
            raise IOmeterInvalidResponse("/v1/status contains no device")
        return data
