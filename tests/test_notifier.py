"""Live notifications sent to a Companion app."""

from __future__ import annotations

from dataclasses import replace
from datetime import timedelta
from types import MappingProxyType
from typing import Any

from freezegun.api import FrozenDateTimeFactory
from homeassistant.config_entries import ConfigSubentry
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util
import pytest
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_mock_service,
)
from pytest_homeassistant_custom_component.test_util.aiohttp import AiohttpClientMocker

from custom_components.gtfs_commute.diagnostics import (
    async_get_config_entry_diagnostics,
)
from custom_components.gtfs_commute.travel import (
    AT_STATION,
    ON_TRAIN,
    Position,
    Train,
    TravelState,
    along,
    distance,
    step,
)

from .conftest import FEED_TIME

BIA = (47.480278, 18.834444)
ROUTE_SENSOR = "sensor.biatorbagy_budapest_kelenfold_next_departure"


@pytest.fixture(autouse=True)
def _frozen(freezer: FrozenDateTimeFactory) -> None:
    freezer.move_to(FEED_TIME)


def _phone(hass: HomeAssistant, os_name: str) -> list[ServiceCall]:
    """Register a Companion app of person.kristof; return its notify calls."""
    app = MockConfigEntry(
        domain="mobile_app",
        data={"device_name": "Kristóf phone", "os_name": os_name},
    )
    app.add_to_hass(hass)
    er.async_get(hass).async_get_or_create(
        "device_tracker",
        "mobile_app",
        "phone",
        config_entry=app,
        suggested_object_id="kristof_phone",
    )
    calls: list[ServiceCall] = async_mock_service(
        hass, "notify", "mobile_app_kristof_phone"
    )
    return calls


def _person(hass: HomeAssistant, latitude: float, longitude: float) -> None:
    hass.states.async_set(
        "person.kristof",
        "not_home",
        {
            "latitude": latitude,
            "longitude": longitude,
            "gps_accuracy": 10,
            "device_trackers": ["device_tracker.kristof_phone"],
            "user_id": "user1",
        },
    )


async def _setup(
    hass: HomeAssistant, entry: MockConfigEntry, options: dict[str, object]
) -> None:
    entry.add_to_hass(hass)
    hass.config_entries.async_update_entry(entry, options=options)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)


async def test_at_station_sends_live_activity(
    hass: HomeAssistant,
    feed_mock: AiohttpClientMocker,
    config_entry: MockConfigEntry,
) -> None:
    calls = _phone(hass, "iOS")
    _person(hass, 47.6, 18.5)
    await _setup(
        hass,
        config_entry,
        {"persons": ["person.kristof"], "notify_path": "/lovelace/trains"},
    )
    assert calls == []

    _person(hass, *BIA)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert len(calls) == 1
    data = calls[0].data
    assert data["title"] == "S12 to Budapest-Déli"
    assert data["data"]["live_update"] is True
    assert data["data"]["tag"].startswith("gtfs_commute_kristof_")
    assert data["data"]["url"] == "/lovelace/trains"
    assert data["data"]["notification_icon"] == "mdi:train"
    assert "Next" in data["message"]

    diagnostics = await async_get_config_entry_diagnostics(hass, config_entry)
    live = diagnostics["live_notifications"]
    assert live["phones"] == {"person.kristof": ["ios"]}
    assert live["items"]["person.kristof"]["phase"] == "station"

    # Going home clears it.
    _person(hass, 47.6, 18.5)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert calls[-1].data == {
        "message": "clear_notification",
        "data": {"tag": data["data"]["tag"]},
    }


async def test_automatic_follow_shown_and_turned_off(
    hass: HomeAssistant,
    feed_mock: AiohttpClientMocker,
    config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    calls = _phone(hass, "Android")
    _person(hass, 47.6, 18.5)
    await _setup(hass, config_entry, {"persons": ["person.kristof"]})
    _person(hass, *BIA)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert len(calls) == 1
    # Waiting at the station counts as following its route.
    travel = hass.states.get("sensor.mav_travel_kristof")
    assert travel is not None
    assert travel.attributes["following_route"] == {
        "origin": "Biatorbágy",
        "destination": "Budapest-Kelenföld",
    }

    # Turned off by hand: cleared, and not followed any more ...
    await hass.services.async_call(
        "gtfs_commute",
        "follow_route",
        {"entity_id": ROUTE_SENSOR, "person": "person.kristof", "duration": 0},
        blocking=True,
    )
    await hass.async_block_till_done(wait_background_tasks=True)
    assert calls[-1].data["message"] == "clear_notification"
    sent = len(calls)
    travel = hass.states.get("sensor.mav_travel_kristof")
    assert travel is not None
    assert travel.attributes["following_route"] is None
    coordinator = config_entry.runtime_data
    assert coordinator.notifier is not None
    coordinator.notifier.async_update()
    await hass.async_block_till_done(wait_background_tasks=True)
    assert len(calls) == sent

    # ... also away and back soon (home, or a GPS jump) ...
    _person(hass, 47.6, 18.5)
    await hass.async_block_till_done(wait_background_tasks=True)
    _person(hass, *BIA)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert len(calls) == sent
    # ... until away from the route for 30 minutes.
    _person(hass, 47.6, 18.5)
    await hass.async_block_till_done(wait_background_tasks=True)
    freezer.move_to(dt_util.utcnow() + timedelta(minutes=31))
    coordinator.health.rt_last_success = dt_util.utcnow()
    coordinator.notifier.async_update()
    _person(hass, *BIA)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert len(calls) == sent + 1
    assert calls[-1].data["message"] != "clear_notification"


async def test_not_listed_person_gets_nothing(
    hass: HomeAssistant,
    feed_mock: AiohttpClientMocker,
    config_entry: MockConfigEntry,
) -> None:
    calls = _phone(hass, "Android")
    _person(hass, *BIA)
    await _setup(
        hass, config_entry, {"persons": ["person.kristof"], "notify_persons": []}
    )
    assert calls == []


async def test_follow_route_action(
    hass: HomeAssistant,
    feed_mock: AiohttpClientMocker,
    config_entry: MockConfigEntry,
) -> None:
    calls = _phone(hass, "Android")
    _person(hass, 47.6, 18.5)
    await _setup(hass, config_entry, {"persons": ["person.kristof"]})

    await hass.services.async_call(
        "gtfs_commute",
        "follow_route",
        {"entity_id": ROUTE_SENSOR, "person": "person.kristof", "duration": 30},
        blocking=True,
    )
    await hass.async_block_till_done(wait_background_tasks=True)
    assert len(calls) == 1
    data = calls[0].data
    assert data["title"] == "S12 to Budapest-Déli"
    assert data["data"]["channel"] == "Train updates"
    assert "color" in data["data"]
    travel = hass.states.get("sensor.mav_travel_kristof")
    assert travel is not None
    assert travel.attributes["following_route"] == {
        "origin": "Biatorbágy",
        "destination": "Budapest-Kelenföld",
    }

    await hass.services.async_call(
        "gtfs_commute",
        "follow_route",
        {"entity_id": ROUTE_SENSOR, "person": "person.kristof", "duration": 0},
        blocking=True,
    )
    await hass.async_block_till_done(wait_background_tasks=True)
    assert calls[-1].data["message"] == "clear_notification"


async def test_on_train(
    hass: HomeAssistant,
    feed_mock: AiohttpClientMocker,
    config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    calls = _phone(hass, "Android")
    _person(hass, 47.6, 18.5)
    await _setup(hass, config_entry, {"persons": ["person.kristof"]})
    coordinator = config_entry.runtime_data
    route = next(r for r in coordinator.routes if r.origin == "Biatorbágy")
    departure = coordinator.departures[route.subentry_id][0]
    assert coordinator.index is not None
    stops = coordinator.index.calls(departure, coordinator.data)
    assert stops[-1][0] == "Budapest-Kelenföld"
    assert stops[-1][1] == departure.expected_arrival

    freezer.move_to(departure.expected_departure + timedelta(minutes=2))
    coordinator.health.rt_last_success = dt_util.utcnow()
    assert coordinator.tracker is not None
    coordinator.tracker.states["person.kristof"] = TravelState(
        state=ON_TRAIN,
        route=route.subentry_id,
        train=Train(
            key=f"{departure.trip_id}|{departure.service_date}",
            route=route.subentry_id,
            departure=departure.expected_departure,
            arrival=departure.expected_arrival,
        ),
    )
    assert coordinator.notifier is not None
    coordinator.notifier.async_update()
    await hass.async_block_till_done(wait_background_tasks=True)
    data = calls[-1].data
    assert data["title"] == "S12 to Budapest-Kelenföld"
    assert data["data"]["notification_icon"] == "mdi:seat-passenger"
    assert data["data"]["critical_text"] == dt_util.as_local(
        departure.expected_arrival
    ).strftime("%H:%M")
    assert data["data"]["progress"] == 2
    assert "Next stop" in data["message"]
    assert "Next stop: Budapest-Kelenföld" not in data["message"]
    # On board counts as following the train; turned off, it stays off.
    key = f"{departure.trip_id}|{departure.service_date}"
    notifier = coordinator.notifier
    assert notifier.following("person.kristof") == (route.subentry_id, key)
    notifier.async_follow("person.kristof", route.subentry_id, None)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert calls[-1].data["message"] == "clear_notification"
    assert notifier.following("person.kristof") is None
    sent = len(calls)
    notifier.async_update()
    await hass.async_block_till_done(wait_background_tasks=True)
    assert len(calls) == sent

    # Two minutes after the expected arrival the ride's notification ends ...
    freezer.move_to(departure.expected_arrival + timedelta(minutes=3))
    coordinator.health.rt_last_success = dt_util.utcnow()
    coordinator.notifier.async_update()
    await hass.async_block_till_done(wait_background_tasks=True)
    assert calls[-1].data["message"] == "clear_notification"
    sent = len(calls)
    # ... and at the station got off at, the way back does not start.
    back = next(r for r in coordinator.routes if r.origin == "Budapest-Kelenföld")
    coordinator.tracker.states["person.kristof"] = TravelState(
        state=AT_STATION, route=back.subentry_id
    )
    coordinator.notifier.async_update()
    await hass.async_block_till_done(wait_background_tasks=True)
    assert len(calls) == sent


async def test_get_train_and_follow_it(
    hass: HomeAssistant,
    feed_mock: AiohttpClientMocker,
    config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    calls = _phone(hass, "iOS")
    _person(hass, 47.6, 18.5)
    await _setup(hass, config_entry, {"persons": ["person.kristof"]})
    coordinator = config_entry.runtime_data
    route = next(r for r in coordinator.routes if r.origin == "Biatorbágy")
    second = coordinator.departures[route.subentry_id][1]
    train = {"trip_id": second.trip_id, "service_date": second.service_date}

    result = await hass.services.async_call(
        "gtfs_commute",
        "get_train",
        {"entity_id": ROUTE_SENSOR, **train, "person": "person.kristof"},
        blocking=True,
        return_response=True,
    )
    assert result is not None
    stops: Any = result["stops"]
    assert stops[result["board"]]["name"] == "Biatorbágy"
    assert stops[result["alight"]]["name"] == "Budapest-Kelenföld"
    assert result["following"] is None

    # Follow the second train, not the next one: shown as if on board.
    await hass.services.async_call(
        "gtfs_commute",
        "follow_route",
        {"entity_id": ROUTE_SENSOR, **train, "person": "person.kristof"},
        blocking=True,
    )
    await hass.async_block_till_done(wait_background_tasks=True)
    # Before it leaves: waited for, even far from the station.
    expected = dt_util.as_local(second.expected_departure).strftime("%H:%M")
    assert calls[-1].data["data"]["critical_text"] == expected
    assert "Next stop" not in calls[-1].data["message"]
    result = await hass.services.async_call(
        "gtfs_commute",
        "get_train",
        {"entity_id": ROUTE_SENSOR, **train, "person": "person.kristof"},
        blocking=True,
        return_response=True,
    )
    assert result is not None
    assert result["following"] == "train"
    travel = hass.states.get("sensor.mav_travel_kristof")
    assert travel is not None
    assert travel.attributes["following"] == {
        **train,
        "origin": "Biatorbágy",
        "destination": "Budapest-Kelenföld",
    }
    assert travel.attributes["following_route"] is None

    # Once it left: shown as if on board, wherever the person is.
    freezer.move_to(second.expected_departure + timedelta(minutes=2))
    coordinator.health.rt_last_success = dt_util.utcnow()
    assert coordinator.notifier is not None
    coordinator.notifier.async_update()
    await hass.async_block_till_done(wait_background_tasks=True)
    expected = dt_util.as_local(second.expected_arrival).strftime("%H:%M")
    assert calls[-1].data["data"]["critical_text"] == expected
    assert calls[-1].data["title"].endswith("to Budapest-Kelenföld")
    assert "Next stop" in calls[-1].data["message"]


async def _follow_train(hass: HomeAssistant, departure: Any) -> None:
    await hass.services.async_call(
        "gtfs_commute",
        "follow_route",
        {
            "entity_id": ROUTE_SENSOR,
            "trip_id": departure.trip_id,
            "service_date": departure.service_date,
            "person": "person.kristof",
        },
        blocking=True,
    )
    await hass.async_block_till_done(wait_background_tasks=True)


async def test_follow_a_train_hours_ahead(
    hass: HomeAssistant,
    feed_mock: AiohttpClientMocker,
    config_entry: MockConfigEntry,
) -> None:
    calls = _phone(hass, "iOS")
    _person(hass, 47.6, 18.5)
    await _setup(hass, config_entry, {"persons": ["person.kristof"]})
    coordinator = config_entry.runtime_data
    route = next(r for r in coordinator.routes if r.origin == "Biatorbágy")
    now = dt_util.utcnow()
    later = next(
        d
        for d in coordinator.departures_window(
            route.subentry_id, timedelta(0), timedelta(hours=12)
        )
        if d.scheduled_departure > now + timedelta(hours=3)
    )
    await _follow_train(hass, later)
    assert coordinator.notifier is not None
    assert coordinator.notifier.following("person.kristof") == (
        route.subentry_id,
        later.key,
    )
    expected = dt_util.as_local(later.scheduled_departure).strftime("%H:%M")
    assert calls[-1].data["data"]["critical_text"] == expected
    # No fast refresh for hours before the train leaves.
    assert coordinator.fast_until is None


async def test_followed_train_cancelled_is_not_a_ride(
    hass: HomeAssistant,
    feed_mock: AiohttpClientMocker,
    config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    calls = _phone(hass, "iOS")
    _person(hass, 47.6, 18.5)
    await _setup(hass, config_entry, {"persons": ["person.kristof"]})
    coordinator = config_entry.runtime_data
    route = next(r for r in coordinator.routes if r.origin == "Biatorbágy")
    second = coordinator.departures[route.subentry_id][1]
    await _follow_train(hass, second)

    window = coordinator.departures_window

    def cancelled(subentry: str, before: timedelta, after: timedelta) -> list[Any]:
        return [
            replace(d, cancelled=True, realtime=True) if d.key == second.key else d
            for d in window(subentry, before, after)
        ]

    coordinator.departures_window = cancelled
    assert coordinator.notifier is not None
    # Just after it would have left: still shown as cancelled, not as a ride.
    freezer.move_to(second.scheduled_departure + timedelta(minutes=1))
    coordinator.health.rt_last_success = dt_util.utcnow()
    coordinator.notifier.async_update()
    await hass.async_block_till_done(wait_background_tasks=True)
    assert calls[-1].data["data"]["critical_text"] == "Cancelled"
    assert "progress" not in calls[-1].data["data"]
    # After the missed-train buffer: following ends.
    freezer.move_to(second.scheduled_departure + timedelta(minutes=5))
    coordinator.health.rt_last_success = dt_util.utcnow()
    coordinator.notifier.async_update()
    await hass.async_block_till_done(wait_background_tasks=True)
    assert calls[-1].data["message"] == "clear_notification"
    assert coordinator.notifier.following("person.kristof") is None


async def test_follow_by_hand_beats_another_train(
    hass: HomeAssistant,
    feed_mock: AiohttpClientMocker,
    config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    calls = _phone(hass, "iOS")
    _person(hass, 47.6, 18.5)
    await _setup(hass, config_entry, {"persons": ["person.kristof"]})
    coordinator = config_entry.runtime_data
    route = next(r for r in coordinator.routes if r.origin == "Biatorbágy")
    first, second = coordinator.departures[route.subentry_id][:2]
    await _follow_train(hass, second)
    # On board another train: the followed one stays.
    freezer.move_to(first.expected_departure + timedelta(minutes=1))
    coordinator.health.rt_last_success = dt_util.utcnow()
    assert coordinator.tracker is not None
    coordinator.tracker.states["person.kristof"] = TravelState(
        state=ON_TRAIN,
        route=route.subentry_id,
        train=Train(
            key=first.key,
            route=route.subentry_id,
            departure=first.expected_departure,
            arrival=first.expected_arrival,
        ),
    )
    assert coordinator.notifier is not None
    coordinator.notifier.async_update()
    await hass.async_block_till_done(wait_background_tasks=True)
    assert coordinator.notifier.following("person.kristof") == (
        route.subentry_id,
        second.key,
    )
    assert "person.kristof" in coordinator.notifier.follows
    expected = dt_util.as_local(second.expected_departure).strftime("%H:%M")
    assert calls[-1].data["data"]["critical_text"] == expected


async def test_ride_follows_a_growing_delay(
    hass: HomeAssistant,
    feed_mock: AiohttpClientMocker,
    config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    _person(hass, 47.6, 18.5)
    await _setup(hass, config_entry, {"persons": ["person.kristof"]})
    coordinator = config_entry.runtime_data
    route = next(r for r in coordinator.routes if r.origin == "Biatorbágy")
    first = coordinator.departures[route.subentry_id][0]
    assert coordinator.tracker is not None
    tracker = coordinator.tracker
    # Noted on boarding 20 minutes earlier than the train now arrives.
    tracker.states["person.kristof"] = TravelState(
        state=ON_TRAIN,
        route=route.subentry_id,
        train=Train(
            key=first.key,
            route=route.subentry_id,
            departure=first.expected_departure,
            arrival=first.expected_arrival - timedelta(minutes=20),
        ),
    )
    freezer.move_to(first.expected_arrival - timedelta(minutes=5))
    tracker.async_tick()
    state = tracker.states["person.kristof"]
    assert state.state == ON_TRAIN
    assert state.train is not None
    assert state.train.arrival == first.expected_arrival


async def test_no_way_back_right_after_getting_off(
    hass: HomeAssistant,
    feed_mock: AiohttpClientMocker,
    config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    calls = _phone(hass, "Android")
    _person(hass, 47.6, 18.5)
    await _setup(hass, config_entry, {"persons": ["person.kristof"]})
    coordinator = config_entry.runtime_data
    there = next(r for r in coordinator.routes if r.origin == "Biatorbágy")
    back = next(r for r in coordinator.routes if r.origin == "Budapest-Kelenföld")
    assert coordinator.tracker is not None
    assert coordinator.notifier is not None
    # Got off at Kelenföld (by location): the way back waits 15 minutes.
    now = dt_util.utcnow()
    coordinator.tracker.states["person.kristof"] = TravelState(
        state=AT_STATION, route=back.subentry_id, arrived=(there.subentry_id, now)
    )
    coordinator.notifier.async_update()
    await hass.async_block_till_done(wait_background_tasks=True)
    assert calls == []
    freezer.move_to(now + timedelta(minutes=16))
    coordinator.health.rt_last_success = dt_util.utcnow()
    coordinator.notifier.async_update()
    await hass.async_block_till_done(wait_background_tasks=True)
    assert calls[-1].data["data"]["live_update"] is True


async def test_shown_before_restart_is_cleared(
    hass: HomeAssistant,
    feed_mock: AiohttpClientMocker,
    config_entry: MockConfigEntry,
) -> None:
    calls = _phone(hass, "Android")
    _person(hass, 47.6, 18.5)
    await _setup(hass, config_entry, {"persons": ["person.kristof"]})
    _person(hass, *BIA)
    await hass.async_block_till_done(wait_background_tasks=True)
    coordinator = config_entry.runtime_data
    notifier = coordinator.notifier
    assert notifier is not None
    tag = calls[-1].data["data"]["tag"]
    assert coordinator.state.live_tags == {"person.kristof": tag}
    # After a restart: an old ride is cleared, the current one kept.
    coordinator.state.live_tags = {"person.kristof": "gtfs_commute_old"}
    notifier.memory.clear()
    stop = notifier.async_start()
    await hass.async_block_till_done(wait_background_tasks=True)
    stop()
    assert calls[-1].data == {
        "message": "clear_notification",
        "data": {"tag": "gtfs_commute_old"},
    }
    assert calls[-2].data["data"]["tag"] == tag
    assert coordinator.state.live_tags == {"person.kristof": tag}


async def test_trains_know_their_track(
    hass: HomeAssistant,
    feed_mock: AiohttpClientMocker,
    config_entry: MockConfigEntry,
) -> None:
    _person(hass, 47.6, 18.5)
    await _setup(hass, config_entry, {"persons": ["person.kristof"]})
    coordinator = config_entry.runtime_data
    route = next(r for r in coordinator.routes if r.origin == "Biatorbágy")
    assert coordinator.tracker is not None
    train = coordinator.tracker.trains(route.subentry_id)[0]
    locations = coordinator.state.timetable["locations"]
    # The shape's part between the two stations.
    assert len(train.path) > 20
    start, end = locations["Biatorbágy"], locations["Budapest-Kelenföld"]
    assert distance(train.path[0], (start[0], start[1])) < 300
    assert distance(train.path[-1], (end[0], end[1])) < 300


async def test_towards_deli_is_not_the_train_to_biatorbagy(
    hass: HomeAssistant,
    feed_mock: AiohttpClientMocker,
    config_entry: MockConfigEntry,
) -> None:
    """The field test: leaving Kelenföld for Déli as a Biatorbágy train left."""
    _person(hass, 47.6, 18.5)
    await _setup(hass, config_entry, {"persons": ["person.kristof"]})
    coordinator = config_entry.runtime_data
    tracker = coordinator.tracker
    assert tracker is not None
    back = next(r for r in coordinator.routes if r.origin == "Budapest-Kelenföld")
    train = tracker.trains(back.subentry_id)[0]
    zones = tracker.zones()
    kel = coordinator.state.timetable["locations"]["Budapest-Kelenföld"]

    def at(lat: float, lon: float, minutes: float) -> Position:
        when = train.departure + timedelta(minutes=minutes)
        return Position(lat, lon, 20, when)

    def trains(_route: str) -> list[Train]:
        return [train]

    start = step(TravelState(), at(kel[0], kel[1], -3), zones, trains)
    assert start.state == AT_STATION
    # 1 km towards Déli (north-east): not on the Biatorbágy train.
    state = step(start, at(kel[0] + 0.007, kel[1] + 0.008, 1), zones, trains)
    assert state.state == AT_STATION  # still looked for a while
    state = step(state, at(kel[0] + 0.02, kel[1] + 0.015, 4), zones, trains)
    assert state.state != ON_TRAIN
    # On its track where the train should be (by its times): on the train.
    (first, first_at), (second, second_at) = train.timing[:2]
    per_metre = (second_at - first_at).total_seconds() / 60 / (second - first)
    state = start
    for metres in (1300, 3300):
        point = next(p for p in train.path if along(p, train.path) > metres)
        minutes = along(point, train.path) * per_metre
        state = step(state, at(point[0], point[1], minutes), zones, trains)
    assert state.state == ON_TRAIN


async def test_station_and_ride_notification_per_person(
    hass: HomeAssistant,
    feed_mock: AiohttpClientMocker,
    config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    calls = _phone(hass, "Android")
    _person(hass, 47.6, 18.5)
    await _setup(hass, config_entry, {"persons": ["person.kristof"]})
    coordinator = config_entry.runtime_data
    notifier = coordinator.notifier
    tracker = coordinator.tracker
    assert notifier is not None
    assert tracker is not None
    index = next(
        i for i, r in enumerate(coordinator.routes) if r.origin == "Biatorbágy"
    )
    route = coordinator.routes[index]
    departure = coordinator.departures[route.subentry_id][0]
    # No station notification on this route: nothing at the station.
    coordinator.routes[index] = replace(route, skip_station=("person.kristof",))
    tracker.states["person.kristof"] = TravelState(
        state=AT_STATION, route=route.subentry_id
    )
    notifier.async_update()
    await hass.async_block_till_done(wait_background_tasks=True)
    assert calls == []
    # ... but its ride.
    freezer.move_to(departure.expected_departure + timedelta(minutes=2))
    coordinator.health.rt_last_success = dt_util.utcnow()
    tracker.states["person.kristof"] = TravelState(
        state=ON_TRAIN,
        route=route.subentry_id,
        train=Train(
            key=departure.key,
            route=route.subentry_id,
            departure=departure.expected_departure,
            arrival=departure.expected_arrival,
        ),
    )
    notifier.async_update()
    await hass.async_block_till_done(wait_background_tasks=True)
    assert calls[-1].data["data"]["notification_icon"] == "mdi:seat-passenger"
    # No ride notification: cleared.
    coordinator.routes[index] = replace(route, skip_ride=("person.kristof",))
    notifier.async_update()
    await hass.async_block_till_done(wait_background_tasks=True)
    assert calls[-1].data["message"] == "clear_notification"


async def test_stop_button(
    hass: HomeAssistant,
    feed_mock: AiohttpClientMocker,
    config_entry: MockConfigEntry,
) -> None:
    calls = _phone(hass, "Android")
    _person(hass, 47.6, 18.5)
    await _setup(hass, config_entry, {"persons": ["person.kristof"]})
    _person(hass, *BIA)
    await hass.async_block_till_done(wait_background_tasks=True)
    tag = calls[-1].data["data"]["tag"]
    action = calls[-1].data["data"]["actions"][0]["action"]
    # Another app's button: nothing.
    hass.bus.async_fire("mobile_app_notification_action", {"action": "OTHER"})
    await hass.async_block_till_done(wait_background_tasks=True)
    assert calls[-1].data["data"]["tag"] == tag
    assert calls[-1].data["message"] != "clear_notification"
    # Its own: the follow is turned off, as on the card.
    hass.bus.async_fire("mobile_app_notification_action", {"action": action})
    await hass.async_block_till_done(wait_background_tasks=True)
    assert calls[-1].data == {"message": "clear_notification", "data": {"tag": tag}}
    coordinator = config_entry.runtime_data
    assert coordinator.notifier is not None
    assert coordinator.notifier.following("person.kristof") is None


async def test_pause_by_sensor_and_zone(
    hass: HomeAssistant,
    feed_mock: AiohttpClientMocker,
    config_entry: MockConfigEntry,
) -> None:
    calls = _phone(hass, "Android")
    _person(hass, 47.6, 18.5)
    hass.states.async_set("binary_sensor.kristof_car", "on")
    hass.states.async_set("zone.home", "0", {"persons": []})
    settings = {
        "pause_entities": ["binary_sensor.kristof_car"],
        "pause_zones": ["zone.home"],
    }
    await _setup(
        hass,
        config_entry,
        {
            "persons": ["person.kristof"],
            "person_settings": {"person.kristof": settings},
        },
    )
    coordinator = config_entry.runtime_data
    tracker = coordinator.tracker
    assert tracker is not None
    # In the car: at the station nothing is recognised.
    _person(hass, *BIA)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert tracker.states["person.kristof"].state == "idle"
    assert calls == []
    # Out of the car: recognised (no new position needed).
    hass.states.async_set("binary_sensor.kristof_car", "off")
    await hass.async_block_till_done(wait_background_tasks=True)
    _person(hass, BIA[0] + 0.0001, BIA[1])
    await hass.async_block_till_done(wait_background_tasks=True)
    assert tracker.states["person.kristof"].state == AT_STATION


async def test_move_person_settings(
    hass: HomeAssistant,
    feed_mock: AiohttpClientMocker,
    config_entry: MockConfigEntry,
) -> None:
    """The settings of 0.8.18 (person subentry, route lists) move to options."""
    calls = _phone(hass, "Android")
    _person(hass, 47.6, 18.5)
    hass.states.async_set("binary_sensor.kristof_car", "on")
    hass.states.async_set("zone.home", "0", {"persons": []})
    first = next(iter(config_entry.subentries.values()))
    old_route = ConfigSubentry(
        data=MappingProxyType({**first.data, "skip_ride": ["person.kristof"]}),
        subentry_id=first.subentry_id,
        subentry_type=first.subentry_type,
        title=first.title,
        unique_id=first.unique_id,
    )
    config_entry.subentries = {
        **config_entry.subentries,
        first.subentry_id: old_route,
        "person1": ConfigSubentry(
            data=MappingProxyType(
                {
                    "person": "person.kristof",
                    "pause_entities": ["binary_sensor.kristof_car"],
                    "pause_zones": ["zone.home"],
                }
            ),
            subentry_id="person1",
            subentry_type="person",
            title="Kristóf",
            unique_id=None,
        ),
    }
    await _setup(hass, config_entry, {"persons": ["person.kristof"]})
    assert config_entry.options["person_settings"] == {
        "person.kristof": {
            "pause_entities": ["binary_sensor.kristof_car"],
            "pause_zones": ["zone.home"],
            "skip_ride": [first.subentry_id],
        }
    }
    assert "person1" not in config_entry.subentries
    assert "skip_ride" not in config_entry.subentries[first.subentry_id].data
    coordinator = config_entry.runtime_data
    route = next(r for r in coordinator.routes if r.subentry_id == first.subentry_id)
    assert route.skip_ride == ("person.kristof",)
    tracker = coordinator.tracker
    assert tracker is not None
    # In the car: at the station nothing is recognised.
    _person(hass, *BIA)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert tracker.states["person.kristof"].state == "idle"
    assert calls == []
    # Out of the car: recognised (no new position needed).
    hass.states.async_set("binary_sensor.kristof_car", "off")
    await hass.async_block_till_done(wait_background_tasks=True)
    _person(hass, BIA[0] + 0.0001, BIA[1])
    await hass.async_block_till_done(wait_background_tasks=True)
    assert tracker.states["person.kristof"].state == AT_STATION
    assert len(calls) == 1
    # In a pause zone: idle at once, the notification cleared.
    hass.states.async_set("zone.home", "1", {"persons": ["person.kristof"]})
    await hass.async_block_till_done(wait_background_tasks=True)
    assert tracker.states["person.kristof"].state == "idle"
    assert calls[-1].data["message"] == "clear_notification"
