"""Shared fixtures for GTFS Commute tests."""

from __future__ import annotations

from collections.abc import Generator
import dataclasses
from datetime import timedelta
from pathlib import Path
from unittest.mock import patch

from homeassistant.config_entries import ConfigSubentryData
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry
from pytest_homeassistant_custom_component.test_util.aiohttp import AiohttpClientMocker

from custom_components.gtfs_commute.const import (
    CONF_API_KEY,
    CONF_DESTINATION,
    CONF_ORIGIN,
    CONF_PROVIDER,
    DOMAIN,
    SUBENTRY_ROUTE,
)
from custom_components.gtfs_commute.providers import MAV, PROVIDERS

FIXTURES = Path(__file__).parent / "fixtures"
STATIC_ZIP = (FIXTURES / "mav_static.zip").read_bytes()
TRIP_UPDATES = (FIXTURES / "mav_trip_updates.pb").read_bytes()
LAST_MODIFIED = "Wed, 16 Dec 2026 04:55:56 GMT"
# Time of the realtime fixture: 2026-12-16 12:18:56 in Budapest.
FEED_TIME = "2026-12-16T11:18:56+00:00"
API_KEY = "key_test"

ROUTES = [
    ("Biatorbágy", "Budapest-Kelenföld"),
    ("Budapest-Déli", "Biatorbágy"),
    ("Budapest-Kelenföld", "Biatorbágy"),
]


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(
    enable_custom_integrations: None,
) -> None:
    """Let Home Assistant load the integration from custom_components."""


@pytest.fixture(autouse=True)
def no_request_spacing() -> Generator[None]:
    """Do not wait 11 seconds between requests in tests."""
    fast = dataclasses.replace(MAV, min_request_interval=timedelta(0))
    with patch.dict(PROVIDERS, {MAV.key: fast}):
        yield


@pytest.fixture
def feed_mock(aioclient_mock: AiohttpClientMocker) -> AiohttpClientMocker:
    """Answer the MÁV addresses with the fixtures."""
    aioclient_mock.get(MAV.last_modified_url, text=LAST_MODIFIED)
    aioclient_mock.get(
        MAV.static_url, content=STATIC_ZIP, headers={"Content-Type": "application/zip"}
    )
    aioclient_mock.get(
        MAV.trip_updates_url,
        content=TRIP_UPDATES,
        headers={"Content-Type": "application/octet-stream"},
    )
    return aioclient_mock


@pytest.fixture
def config_entry() -> MockConfigEntry:
    """Return a MÁV entry with the three routes (not added yet)."""
    return MockConfigEntry(
        domain=DOMAIN,
        title="MÁV",
        unique_id="mav",
        data={CONF_PROVIDER: "mav", CONF_API_KEY: API_KEY},
        subentries_data=[
            ConfigSubentryData(
                subentry_type=SUBENTRY_ROUTE,
                title=f"{origin} → {destination}",
                data={CONF_ORIGIN: origin, CONF_DESTINATION: destination},
                unique_id=None,
            )
            for origin, destination in ROUTES
        ],
    )
