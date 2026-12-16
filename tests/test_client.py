"""Requests of one key: spacing and refusals."""

from __future__ import annotations

from datetime import timedelta
from unittest.mock import patch

from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession
import pytest
from pytest_homeassistant_custom_component.test_util.aiohttp import AiohttpClientMocker

from custom_components.gtfs_commute.client import (
    FeedAuthError,
    FeedClient,
    FeedHttpError,
    Pacer,
)
from custom_components.gtfs_commute.providers import MAV


async def test_requests_are_spaced(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    aioclient_mock.get(MAV.trip_updates_url, content=b"x")
    client = FeedClient(async_get_clientsession(hass), MAV, "k", Pacer())
    with patch("custom_components.gtfs_commute.client.asyncio.sleep") as sleep:
        await client.fetch(MAV.trip_updates_url)
        sleep.assert_not_called()
        await client.fetch(MAV.trip_updates_url)
        waited = sleep.call_args[0][0]
    assert 10 < waited <= MAV.min_request_interval.total_seconds()
    assert aioclient_mock.mock_calls[0][3] == {"X-API-Key": "k"}


async def test_pacer_shared_between_clients(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    aioclient_mock.get(MAV.trip_updates_url, content=b"x")
    pacer = Pacer()
    session = async_get_clientsession(hass)
    with patch("custom_components.gtfs_commute.client.asyncio.sleep") as sleep:
        await FeedClient(session, MAV, "k", pacer).fetch(MAV.trip_updates_url)
        await FeedClient(session, MAV, "k", pacer).fetch(MAV.trip_updates_url)
    sleep.assert_called_once()


@pytest.mark.parametrize(
    ("kwargs", "error"),
    [
        ({"status": 403}, FeedAuthError),
        ({"text": "<html>Access was denied</html>"}, FeedAuthError),
        ({"status": 500}, FeedHttpError),
        ({"exc": TimeoutError()}, FeedHttpError),
    ],
)
async def test_errors(
    hass: HomeAssistant,
    aioclient_mock: AiohttpClientMocker,
    kwargs: dict[str, object],
    error: type[Exception],
) -> None:
    aioclient_mock.get(MAV.trip_updates_url, **kwargs)
    client = FeedClient(async_get_clientsession(hass), MAV, "k", Pacer())
    with pytest.raises(error):
        await client.fetch(MAV.trip_updates_url)


def test_interval_margin() -> None:
    assert timedelta(seconds=10) < MAV.min_request_interval
