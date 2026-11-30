"""Tests of the client."""

from __future__ import annotations

from custom_components.iometer_local import api

# Taken at import time, before the autouse fixture replaces it with the HTTP mock.
REAL_CREATE_SESSION = api.create_session


async def test_session_closes_every_connection() -> None:
    """The integration must not leave idle keep-alive connections to the bridge."""
    session = REAL_CREATE_SESSION()
    try:
        assert session.connector is not None
        assert session.connector.force_close
    finally:
        await session.close()
