"""Fast refresh switch, its timer, and the actions."""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from freezegun.api import FrozenDateTimeFactory
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import entity_registry as er
import pytest
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_fire_time_changed,
)
from pytest_homeassistant_custom_component.test_util.aiohttp import AiohttpClientMocker

from custom_components.gtfs_commute.providers import MAV

from .conftest import FEED_TIME


def _rt_calls(mock: AiohttpClientMocker) -> int:
    return sum(1 for call in mock.mock_calls if str(call[1]) == MAV.trip_updates_url)


def _entity(hass: HomeAssistant, entry: MockConfigEntry, suffix: str) -> str:
    return next(
        e.entity_id
        for e in er.async_entries_for_config_entry(er.async_get(hass), entry.entry_id)
        if e.unique_id.endswith(suffix)
    )


@pytest.fixture(autouse=True)
def _frozen(freezer: FrozenDateTimeFactory) -> None:
    freezer.move_to(FEED_TIME)


async def _setup(hass: HomeAssistant, entry: MockConfigEntry) -> str:
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    return _entity(hass, entry, "_fast_refresh")


async def _tick(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, delta: timedelta
) -> None:
    freezer.tick(delta)
    async_fire_time_changed(hass)
    await hass.async_block_till_done()


async def test_switch_refreshes_often_then_turns_off(
    hass: HomeAssistant,
    feed_mock: AiohttpClientMocker,
    config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    switch = await _setup(hass, config_entry)
    assert hass.states.get(switch).state == "off"  # type: ignore[union-attr]
    before = _rt_calls(feed_mock)

    await hass.services.async_call(
        "switch", "turn_on", {"entity_id": switch}, blocking=True
    )
    state = hass.states.get(switch)
    assert state is not None
    assert state.state == "on"
    assert state.attributes["until"] == "2026-12-16T12:18:56+00:00"
    assert state.attributes["fast_interval"] == 15
    # Turning on downloads at once.
    assert _rt_calls(feed_mock) == before + 1

    await _tick(hass, freezer, timedelta(seconds=16))
    assert _rt_calls(feed_mock) == before + 2

    await _tick(hass, freezer, timedelta(minutes=61))
    assert hass.states.get(switch).state == "off"  # type: ignore[union-attr]
    count = _rt_calls(feed_mock)
    await _tick(hass, freezer, timedelta(seconds=30))
    assert _rt_calls(feed_mock) == count


async def test_turn_on_again_restarts_the_time(
    hass: HomeAssistant,
    feed_mock: AiohttpClientMocker,
    config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    switch = await _setup(hass, config_entry)
    await hass.services.async_call(
        "switch", "turn_on", {"entity_id": switch}, blocking=True
    )
    await _tick(hass, freezer, timedelta(minutes=40))
    await hass.services.async_call(
        "switch", "turn_on", {"entity_id": switch}, blocking=True
    )
    await _tick(hass, freezer, timedelta(minutes=40))
    state = hass.states.get(switch)
    assert state is not None
    assert state.state == "on"
    await _tick(hass, freezer, timedelta(minutes=21))
    assert hass.states.get(switch).state == "off"  # type: ignore[union-attr]


async def test_fast_mode_survives_reload(
    hass: HomeAssistant,
    feed_mock: AiohttpClientMocker,
    config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    switch = await _setup(hass, config_entry)
    await hass.services.async_call(
        "switch", "turn_on", {"entity_id": switch}, blocking=True
    )
    await hass.async_block_till_done()
    assert await hass.config_entries.async_reload(config_entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    state = hass.states.get(switch)
    assert state is not None
    assert state.state == "on"
    assert state.attributes["until"] == "2026-12-16T12:18:56+00:00"

    await hass.services.async_call(
        "switch", "turn_off", {"entity_id": switch}, blocking=True
    )
    assert hass.states.get(switch).state == "off"  # type: ignore[union-attr]


async def test_fast_refresh_action_with_duration(
    hass: HomeAssistant,
    feed_mock: AiohttpClientMocker,
    config_entry: MockConfigEntry,
) -> None:
    switch = await _setup(hass, config_entry)
    await hass.services.async_call(
        "gtfs_commute", "fast_refresh", {"duration": 10}, blocking=True
    )
    state = hass.states.get(switch)
    assert state is not None
    assert state.attributes["until"] == "2026-12-16T11:28:56+00:00"
    with pytest.raises(ServiceValidationError):
        await hass.services.async_call(
            "gtfs_commute", "fast_refresh", {"config_entry_id": "nope"}, blocking=True
        )


async def test_options_set_intervals(
    hass: HomeAssistant,
    feed_mock: AiohttpClientMocker,
    config_entry: MockConfigEntry,
) -> None:
    config_entry.add_to_hass(hass)
    hass.config_entries.async_update_entry(
        config_entry,
        options={"normal_interval": 10, "fast_interval": 30, "fast_duration": 20},
    )
    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    switch = _entity(hass, config_entry, "_fast_refresh")
    coordinator = config_entry.runtime_data
    assert coordinator.update_interval == timedelta(minutes=10)
    await hass.services.async_call(
        "switch", "turn_on", {"entity_id": switch}, blocking=True
    )
    assert coordinator.update_interval == timedelta(seconds=30)
    state = hass.states.get(switch)
    assert state is not None
    assert state.attributes["until"] == "2026-12-16T11:38:56+00:00"


async def test_get_departures_window(
    hass: HomeAssistant,
    feed_mock: AiohttpClientMocker,
    config_entry: MockConfigEntry,
) -> None:
    await _setup(hass, config_entry)
    sensor = next(
        e.entity_id
        for e in er.async_entries_for_config_entry(
            er.async_get(hass), config_entry.entry_id
        )
        if e.unique_id.endswith("_next_departure")
        and "biatorbagy_budapest_kelenfold" in e.entity_id
    )
    response = await hass.services.async_call(
        "gtfs_commute",
        "get_departures",
        {"entity_id": sensor, "before": 60, "after": 1440},
        blocking=True,
        return_response=True,
    )
    assert response is not None
    departures: list[dict[str, Any]] = response["departures"]  # type: ignore[assignment]
    # Half-hourly trains: about two in the past hour and many in a day.
    assert len(departures) > 20
    times = [d["expected_departure"] for d in departures]
    assert times == sorted(times)
    assert times[0] < "2026-12-16T12:18:56+01:00"
    late = next(d for d in departures if d["train"] == "4425 személyvonat")
    assert late["delay"] == 2

    with pytest.raises(ServiceValidationError):
        await hass.services.async_call(
            "gtfs_commute",
            "get_departures",
            {"entity_id": "sensor.something_else"},
            blocking=True,
            return_response=True,
        )
