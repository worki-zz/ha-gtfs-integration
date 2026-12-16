"""Setting up a feed: timetable download, realtime, sensors."""

from __future__ import annotations

from datetime import timedelta
from pathlib import Path

from freezegun.api import FrozenDateTimeFactory
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
import pytest
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_fire_time_changed,
)
from pytest_homeassistant_custom_component.test_util.aiohttp import AiohttpClientMocker

from custom_components.gtfs_commute.diagnostics import (
    async_get_config_entry_diagnostics,
)
from custom_components.gtfs_commute.history import stats_key, train_id
from custom_components.gtfs_commute.providers import MAV

from .conftest import FEED_TIME, LAST_MODIFIED, STATIC_ZIP, TRIP_UPDATES


def _calls(mock: AiohttpClientMocker, url: str) -> int:
    return sum(1 for call in mock.mock_calls if str(call[1]) == url)


async def _setup(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)


def _sensor(hass: HomeAssistant, entry: MockConfigEntry, suffix: str) -> str:
    registry = er.async_get(hass)
    return next(
        e.entity_id
        for e in er.async_entries_for_config_entry(registry, entry.entry_id)
        if e.unique_id.endswith(suffix)
    )


def _route_sensors(hass: HomeAssistant, entry: MockConfigEntry) -> list[str]:
    registry = er.async_get(hass)
    return [
        e.entity_id
        for e in er.async_entries_for_config_entry(registry, entry.entry_id)
        if e.unique_id.endswith("_next_departure")
    ]


@pytest.fixture(autouse=True)
def _frozen(freezer: FrozenDateTimeFactory) -> None:
    freezer.move_to(FEED_TIME)


async def test_setup_downloads_once_and_shows_departures(
    hass: HomeAssistant, feed_mock: AiohttpClientMocker, config_entry: MockConfigEntry
) -> None:
    await _setup(hass, config_entry)
    assert config_entry.state is ConfigEntryState.LOADED
    assert _calls(feed_mock, MAV.static_url) == 1
    assert Path(
        hass.config.path("gtfs_commute", f"{config_entry.entry_id}.zip")
    ).exists()

    sensors = _route_sensors(hass, config_entry)
    assert len(sensors) == 3
    state = hass.states.get(
        next(s for s in sensors if "biatorbagy_budapest_kelenfold" in s)
    )
    assert state is not None
    assert state.state == "2026-12-16T11:40:00+00:00"
    first = state.attributes["departures"][0]
    assert first["delay"] == 2
    assert first["train"] == "4425 személyvonat"
    assert first["line"] == "S12"
    assert state.attributes["origin"] == "Biatorbágy"
    assert "problem" not in state.attributes

    status = hass.states.get(_sensor(hass, config_entry, "_realtime_status"))
    assert status is not None
    assert status.state == "ok"
    timetable = hass.states.get(_sensor(hass, config_entry, "_timetable"))
    assert timetable is not None
    assert timetable.state == "2026-12-16T04:55:56+00:00"


async def test_reload_reuses_local_zip(
    hass: HomeAssistant, feed_mock: AiohttpClientMocker, config_entry: MockConfigEntry
) -> None:
    await _setup(hass, config_entry)
    assert await hass.config_entries.async_reload(config_entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert _calls(feed_mock, MAV.static_url) == 1


async def test_nightly_check_downloads_only_when_changed(
    hass: HomeAssistant,
    feed_mock: AiohttpClientMocker,
    config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    await _setup(hass, config_entry)
    coordinator = config_entry.runtime_data

    await coordinator.async_check_static()
    assert _calls(feed_mock, MAV.static_url) == 1

    feed_mock.clear_requests()
    feed_mock.get(MAV.last_modified_url, text="Thu, 17 Dec 2026 04:50:00 GMT")
    feed_mock.get(MAV.static_url, content=STATIC_ZIP)
    feed_mock.get(MAV.trip_updates_url, content=TRIP_UPDATES)
    freezer.tick(timedelta(hours=2))
    await coordinator.async_check_static()
    assert _calls(feed_mock, MAV.static_url) == 1
    assert coordinator.state.last_modified == "Thu, 17 Dec 2026 04:50:00 GMT"


async def test_zip_download_limit(
    hass: HomeAssistant, feed_mock: AiohttpClientMocker, config_entry: MockConfigEntry
) -> None:
    await _setup(hass, config_entry)
    coordinator = config_entry.runtime_data
    for _ in range(5):
        await coordinator.async_check_static(force=True)
    # One at setup plus two more: three in an hour at most.
    assert _calls(feed_mock, MAV.static_url) == 3
    assert "hourly limit" in (coordinator.health.static_last_error or "")


async def test_bad_zip_keeps_old_timetable(
    hass: HomeAssistant, feed_mock: AiohttpClientMocker, config_entry: MockConfigEntry
) -> None:
    await _setup(hass, config_entry)
    coordinator = config_entry.runtime_data
    feed_mock.clear_requests()
    feed_mock.get(MAV.last_modified_url, text="Thu, 17 Dec 2026 04:50:00 GMT")
    feed_mock.get(MAV.static_url, text="<html>Access denied</html>")
    await coordinator.async_check_static()
    assert coordinator.state.last_modified == LAST_MODIFIED
    assert coordinator.index is not None
    assert coordinator.health.static_last_error


async def test_realtime_error_keeps_last_feed(
    hass: HomeAssistant,
    feed_mock: AiohttpClientMocker,
    config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    await _setup(hass, config_entry)
    feed_mock.clear_requests()
    feed_mock.get(MAV.trip_updates_url, text="<html>Access denied</html>")
    freezer.tick(timedelta(minutes=5, seconds=1))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()

    status = hass.states.get(_sensor(hass, config_entry, "_realtime_status"))
    assert status is not None
    assert status.state == "error"
    assert status.attributes["failures_in_a_row"] == 1
    sensor = next(
        s for s in _route_sensors(hass, config_entry) if "biatorbagy_budapest" in s
    )
    state = hass.states.get(sensor)
    assert state is not None
    assert state.attributes["departures"][0]["delay"] == 2


async def test_unknown_station_reported(
    hass: HomeAssistant, feed_mock: AiohttpClientMocker
) -> None:
    from homeassistant.config_entries import ConfigSubentryData  # noqa: PLC0415

    entry = MockConfigEntry(
        domain="gtfs_commute",
        title="MÁV",
        unique_id="mav",
        data={"provider": "mav", "api_key": "k"},
        subentries_data=[
            ConfigSubentryData(
                subentry_type="route",
                title="Kelenföld → Biatorbágy",
                data={"origin": "Kelenföld", "destination": "Biatorbágy"},
                unique_id=None,
            )
        ],
    )
    await _setup(hass, entry)
    state = hass.states.get(_route_sensors(hass, entry)[0])
    assert state is not None
    assert state.state == "unknown"
    assert state.attributes["problem"] == "origin_not_found"


async def test_diagnostics_and_platform_log(
    hass: HomeAssistant, feed_mock: AiohttpClientMocker, config_entry: MockConfigEntry
) -> None:
    await _setup(hass, config_entry)
    diagnostics = await async_get_config_entry_diagnostics(hass, config_entry)
    assert diagnostics["entry"]["api_key"] == "**REDACTED**"
    assert diagnostics["realtime_status"] == "ok"
    log = diagnostics["platform_log"]
    assert any(item["platform"] == "11" for item in log)
    assert all("station" in item for item in log)


async def test_remove_entry_deletes_files(
    hass: HomeAssistant, feed_mock: AiohttpClientMocker, config_entry: MockConfigEntry
) -> None:
    await _setup(hass, config_entry)
    zip_path = Path(hass.config.path("gtfs_commute", f"{config_entry.entry_id}.zip"))
    assert zip_path.exists()
    await hass.config_entries.async_remove(config_entry.entry_id)
    await hass.async_block_till_done()
    assert not zip_path.exists()


async def test_history_and_average_delay(
    hass: HomeAssistant, feed_mock: AiohttpClientMocker, config_entry: MockConfigEntry
) -> None:
    await _setup(hass, config_entry)
    coordinator = config_entry.runtime_data
    assert coordinator.history
    state = hass.states.get(
        next(
            s
            for s in _route_sensors(hass, config_entry)
            if "biatorbagy_budapest_kelenfold" in s
        )
    )
    assert state is not None
    assert "usual_platform" in state.attributes["departures"][0]
    assert "average_delay" in state.attributes
    route = next(r for r in coordinator.routes if r.origin == "Biatorbágy")
    average = coordinator.averages[route.subentry_id]
    assert average is not None
    assert average[1] >= 2
    assert state.attributes["average_delay"] == average[0]


async def test_platform_other_than_usual_is_changed(
    hass: HomeAssistant, feed_mock: AiohttpClientMocker, config_entry: MockConfigEntry
) -> None:
    await _setup(hass, config_entry)
    coordinator = config_entry.runtime_data
    route, departure = next(
        (route, departure)
        for route in coordinator.routes
        for departure in coordinator.departures[route.subentry_id]
        if departure.platform
    )
    assert not departure.platform_changed
    other = "99"
    coordinator.platform_stats[
        stats_key(route.origin, train_id(departure, coordinator.index.tz))
    ] = {f"202612{day:02d}": other for day in range(1, 11)}
    coordinator.async_refresh_departures()
    departure = next(
        d
        for d in coordinator.departures[route.subentry_id]
        if d.trip_id == departure.trip_id
    )
    assert departure.usual_platform == other
    assert departure.platform_changed
