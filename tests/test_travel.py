"""Travel state of a person, and the travel sensor."""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime, timedelta

from freezegun.api import FrozenDateTimeFactory
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry
from pytest_homeassistant_custom_component.test_util.aiohttp import AiohttpClientMocker

from custom_components.gtfs_commute.travel import (
    APPROACHING,
    AT_STATION,
    IDLE,
    ON_TRAIN,
    Position,
    Train,
    TravelState,
    Zone,
    along,
    distance,
    expire,
    nearest_route,
    step,
)

from .conftest import FEED_TIME

BIA = (47.480278, 18.834444)
KEL = (47.464444, 19.02)
T0 = datetime(2026, 12, 16, 7, 0, tzinfo=UTC)
ZONE = Zone("bia_kel", BIA, KEL, 500, 3000)
TRAIN = Train(
    "t1|20261216", "bia_kel", T0 + timedelta(minutes=10), T0 + timedelta(minutes=30)
)


def _at(fraction: float, minutes: float, west: float = 0.0) -> Position:
    """Return a point on the line Biatorbágy (0) - Kelenföld (1), or west of it."""
    lat = BIA[0] + (KEL[0] - BIA[0]) * fraction
    lon = BIA[1] + (KEL[1] - BIA[1]) * fraction - west
    return Position(lat, lon, 20, T0 + timedelta(minutes=minutes))


def _run(*positions: Position, trains: list[Train] | None = None) -> TravelState:
    state = TravelState()
    for position in positions:
        state = step(state, position, [ZONE], lambda _route: trains or [TRAIN])
    return state


def test_distance() -> None:
    assert 14_000 < distance(BIA, KEL) < 14_300


def test_nearest_route() -> None:
    kel_bia = Zone("kel_bia", KEL, BIA, 500, 3000)
    zones = [ZONE, kel_bia]
    assert nearest_route(zones, _at(0.3, 0)) == "bia_kel"
    assert nearest_route(zones, _at(0.7, 0)) == "kel_bia"
    far = Position(KEL[0], KEL[1], 5000, T0)
    assert nearest_route(zones, far) is None


def test_nearest_route_skipped() -> None:
    kel_bia = Zone("kel_bia", KEL, BIA, 500, 3000, frozenset({"person.kristof"}))
    zones = [ZONE, kel_bia]
    # Kristóf skips kel_bia: the next nearest route is picked for him only.
    assert nearest_route(zones, _at(0.9, 0), "person.kristof") == "bia_kel"
    assert nearest_route(zones, _at(0.9, 0), "person.anna") == "kel_bia"
    assert nearest_route([kel_bia], _at(0.9, 0), "person.kristof") is None
    # At its station the skipped route is still the travel state's route.
    state = step(TravelState(), _at(1, 0), zones, lambda _r: [])
    assert (state.state, state.route) == (AT_STATION, "kel_bia")


def test_idle_far_away() -> None:
    assert _run(_at(0.5, 0)).state == IDLE


def test_approach_station_and_train() -> None:
    # 2.3 km west of the station, then 1.2 km: heading there.
    state = _run(_at(0, 0, west=0.03), _at(0, 3, west=0.015))
    assert state.state == APPROACHING
    assert state.route == "bia_kel"
    since = state.since
    # Still approaching a little later.
    state = step(state, _at(0, 5, west=0.01), [ZONE], lambda _r: [TRAIN])
    assert state.state == APPROACHING
    assert state.since == since
    # At the station.
    state = step(state, _at(0, 8), [ZONE], lambda _r: [TRAIN])
    assert state.state == AT_STATION
    assert state.distance is not None
    assert state.distance < 1
    # Leaves towards Kelenföld when the train leaves: on that train.
    state = step(state, _at(0.15, 12), [ZONE], lambda _r: [TRAIN])
    # One matching position is not enough yet (a car may pass by).
    assert state.state == AT_STATION
    assert state.pending == TRAIN.key
    state = step(state, _at(0.2, 13), [ZONE], lambda _r: [TRAIN])
    assert state.state == ON_TRAIN
    assert state.train == TRAIN
    # Stays on it while travelling.
    state = step(state, _at(0.6, 20), [ZONE], lambda _r: [TRAIN])
    assert state.state == ON_TRAIN
    # Arrives.
    state = step(state, _at(1, 31), [ZONE], lambda _r: [TRAIN])
    assert state.state == IDLE


def test_on_train_ends_after_arrival_time() -> None:
    state = _run(_at(0, 8), _at(0.15, 12), _at(0.2, 13))
    assert state.state == ON_TRAIN
    assert expire(state, T0 + timedelta(minutes=44)).state == ON_TRAIN
    assert expire(state, T0 + timedelta(minutes=46)).state == IDLE


def test_leaving_the_other_way_is_not_a_train() -> None:
    # Looked for 5 minutes after leaving (still at the station), then idle.
    state = _run(_at(0, 8), _at(0, 12, west=0.02))
    assert state.state == AT_STATION
    assert state.left_at == T0 + timedelta(minutes=12)
    state = step(state, _at(0, 18, west=0.025), [ZONE], lambda _r: [TRAIN])
    assert state.state == IDLE


def test_train_found_after_a_bad_position() -> None:
    # The first position after leaving is off; the next one is on the track.
    state = _run(_at(0, 8), _at(0, 11, west=0.008), _at(0.15, 12), _at(0.2, 13))
    assert state.state == ON_TRAIN


def test_far_jump_after_leaving_is_not_held() -> None:
    far = Position(47.6, 18.5, 20, T0 + timedelta(minutes=12))
    assert _run(_at(0, 8), far).state == IDLE


def test_leaving_without_a_train() -> None:
    late = Train(
        "t2|20261216", "bia_kel", T0 + timedelta(hours=1), T0 + timedelta(hours=2)
    )
    state = _run(_at(0, 8), _at(0.15, 12), _at(0.2, 13), _at(0.3, 18), trains=[late])
    assert state.state == IDLE


def test_cancelled_train_is_not_taken() -> None:
    cancelled = Train(
        "t1|20261216", "bia_kel", TRAIN.departure, TRAIN.arrival, cancelled=True
    )
    state = _run(
        _at(0, 8), _at(0.15, 12), _at(0.2, 13), _at(0.3, 18), trains=[cancelled]
    )
    assert state.state == IDLE


def test_approaching_times_out() -> None:
    state = _run(_at(0, 0, west=0.03), _at(0, 3, west=0.015))
    assert state.state == APPROACHING
    assert expire(state, T0 + timedelta(minutes=22)).state == APPROACHING
    assert expire(state, T0 + timedelta(minutes=24)).state == IDLE


def test_moving_away_ends_approaching() -> None:
    state = _run(_at(0, 0, west=0.03), _at(0, 3, west=0.015), _at(0, 6, west=0.025))
    assert state.state == IDLE


def test_inaccurate_position_is_ignored() -> None:
    state = _run(_at(0, 8))
    rough = Position(KEL[0], KEL[1], 5000, T0 + timedelta(minutes=9))
    assert step(state, rough, [ZONE], lambda _r: []) is state


@pytest.fixture(autouse=True)
def _frozen(freezer: FrozenDateTimeFactory) -> None:
    freezer.move_to(FEED_TIME)


async def test_travel_sensor_and_fast_refresh(
    hass: HomeAssistant,
    feed_mock: AiohttpClientMocker,
    config_entry: MockConfigEntry,
) -> None:
    hass.states.async_set(
        "person.kristof",
        "not_home",
        {
            "latitude": 47.6,
            "longitude": 18.5,
            "gps_accuracy": 10,
            "friendly_name": "Kristóf",
        },
    )
    config_entry.add_to_hass(hass)
    hass.config_entries.async_update_entry(
        config_entry, options={"persons": ["person.kristof"]}
    )
    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)

    registry = er.async_get(hass)
    sensor = next(
        e.entity_id
        for e in er.async_entries_for_config_entry(registry, config_entry.entry_id)
        if e.unique_id.endswith("_travel_person.kristof")
    )
    switch = next(
        e.entity_id
        for e in er.async_entries_for_config_entry(registry, config_entry.entry_id)
        if e.unique_id.endswith("_fast_refresh")
    )
    assert sensor == "sensor.mav_travel_kristof"
    assert hass.states.get(sensor).state == IDLE  # type: ignore[union-attr]
    assert hass.states.get(switch).state == "off"  # type: ignore[union-attr]
    # Far from every station: the nearest origin still picks a route.
    assert hass.states.get(sensor).attributes["nearest"] == {  # type: ignore[union-attr]
        "origin": "Biatorbágy",
        "destination": "Budapest-Kelenföld",
    }

    # At Biatorbágy station.
    hass.states.async_set(
        "person.kristof",
        "not_home",
        {"latitude": BIA[0], "longitude": BIA[1], "gps_accuracy": 10},
    )
    await hass.async_block_till_done(wait_background_tasks=True)
    state = hass.states.get(sensor)
    assert state is not None
    assert state.state == AT_STATION
    assert state.attributes["origin"] == "Biatorbágy"
    assert state.attributes["destination"] == "Budapest-Kelenföld"
    assert state.attributes["distance"] == 0
    # Travelling keeps fast refresh on.
    assert hass.states.get(switch).state == "on"  # type: ignore[union-attr]


# The track through a point between Biatorbágy and Kelenföld (a bit north).
MID = (47.475, 18.93)
ON_TRACK = Train(
    "t1|20261216",
    "bia_kel",
    TRAIN.departure,
    TRAIN.arrival,
    path=(BIA, MID, KEL),
)


def test_boarding_needs_300_m_along_the_track() -> None:
    # 2 km along: on the train.
    state = _run(_at(0, 8), _at(0.15, 12), _at(0.2, 13), trains=[ON_TRACK])
    assert state.state == ON_TRAIN
    assert state.train == ON_TRACK
    # Off the track the other way: not the train even if closer to Kelenföld.
    away = Position(BIA[0] - 0.03, BIA[1] + 0.02, 20, T0 + timedelta(minutes=12))
    assert _run(_at(0, 8), away, trains=[ON_TRACK]).state != ON_TRAIN


def test_boarding_without_track_needs_300_m_closer() -> None:
    # 100 m closer to Kelenföld than the station is: not a train.
    assert _run(_at(0, 8), _at(0.007, 12)).state != ON_TRAIN
    assert _run(_at(0, 8), _at(0.05, 12), _at(0.08, 13)).state == ON_TRAIN


def test_leaving_the_track_ends_the_train() -> None:
    state = _run(_at(0, 8), _at(0.15, 12), _at(0.2, 13), trains=[ON_TRACK])
    assert state.state == ON_TRAIN
    # Beside the track, 300 m off it: still on the train.
    near = Position(MID[0] + 0.0027, MID[1], 20, T0 + timedelta(minutes=18))
    state = step(state, near, [ZONE], lambda _r: [ON_TRACK])
    assert state.state == ON_TRAIN
    # 3 km off the track: not on it.
    off = Position(MID[0] + 0.03, MID[1], 20, T0 + timedelta(minutes=19))
    state = step(state, off, [ZONE], lambda _r: [ON_TRACK])
    assert state.state == IDLE
    assert state.arrived is None


def test_arrival_not_before_the_arrival_time() -> None:
    state = _run(_at(0, 8), _at(0.15, 12), _at(0.2, 13))
    # In the destination's zone before the train's arrival: still on board.
    state = step(state, _at(0.98, 28), [ZONE], lambda _r: [TRAIN])
    assert state.state == ON_TRAIN
    # The arrival time passes with no new position: got off there.
    kel_bia = Zone("kel_bia", KEL, BIA, 500, 3000)
    zones = [ZONE, kel_bia]
    assert expire(state, T0 + timedelta(minutes=29), zones).state == ON_TRAIN
    state = expire(state, T0 + timedelta(minutes=30), zones)
    assert (state.state, state.route) == (AT_STATION, "kel_bia")
    assert state.arrived == ("bia_kel", T0 + timedelta(minutes=30))
    # Kept while staying there.
    state = step(state, _at(1, 32), zones, lambda _r: [])
    assert state.arrived == ("bia_kel", T0 + timedelta(minutes=30))


def test_arrival_by_position() -> None:
    state = _run(_at(0, 8), _at(0.15, 12), _at(0.2, 13), _at(1, 31))
    assert state.state == IDLE
    assert state.arrived == ("bia_kel", T0 + timedelta(minutes=31))


def test_train_leaving_later_than_expected() -> None:
    # Expected at 7:10 (no realtime about the delay), left at 7:17.
    state = _run(_at(0, 8), _at(0, 16), _at(0.15, 19), _at(0.2, 20))
    assert state.state == ON_TRAIN
    assert state.train == TRAIN


def test_next_train_when_the_first_was_missed() -> None:
    later = Train(
        "t3|20261216",
        "bia_kel",
        T0 + timedelta(minutes=20),
        T0 + timedelta(minutes=40),
    )
    # At the station since 7:08, the 7:10 missed, took the 7:20.
    state = _run(
        _at(0, 8), _at(0, 19), _at(0.15, 22), _at(0.2, 23), trains=[TRAIN, later]
    )
    assert state.train == later


DELI = (47.500, 19.024)


def test_boarding_on_another_route_from_the_station() -> None:
    kel_bia = Zone("kel_bia", KEL, BIA, 500, 3000)
    kel_deli = Zone("kel_deli", KEL, DELI, 500, 3000)
    zones = [kel_bia, kel_deli]
    to_deli = Train(
        "t9|20261216",
        "kel_deli",
        T0 + timedelta(minutes=10),
        T0 + timedelta(minutes=18),
        path=(KEL, DELI),
    )
    to_bia = Train(
        "t8|20261216",
        "kel_bia",
        T0 + timedelta(minutes=10),
        T0 + timedelta(minutes=30),
        path=(KEL, MID, BIA),
    )

    def trains(route: str) -> list[Train]:
        return [to_deli] if route == "kel_deli" else [to_bia]

    def at(lat: float, lon: float, minutes: float) -> Position:
        return Position(lat, lon, 20, T0 + timedelta(minutes=minutes))

    state = step(TravelState(), at(*KEL, 8), zones, trains)
    assert (state.state, state.route) == (AT_STATION, "kel_bia")
    # 1.5 km towards Déli on its track: the Déli route's train.
    state = step(state, at(KEL[0] + 0.0135, KEL[1] + 0.0016, 12), zones, trains)
    state = step(state, at(KEL[0] + 0.018, KEL[1] + 0.002, 13), zones, trains)
    assert (state.state, state.route) == (ON_TRAIN, "kel_deli")
    assert state.train == to_deli


def test_staying_on_the_train_after_the_destination() -> None:
    """Biatorbágy -> Kelenföld, then on with the same train to Déli."""
    kel_deli = Zone("kel_deli", KEL, DELI, 500, 3000)
    zones = [ZONE, kel_deli]
    on = Train(
        "t1|20261216",
        "kel_deli",
        T0 + timedelta(minutes=31),
        T0 + timedelta(minutes=39),
        path=(KEL, DELI),
    )

    def trains(route: str) -> list[Train]:
        return [on] if route == "kel_deli" else [TRAIN]

    state = TravelState()
    for position in (_at(0, 8), _at(0.15, 12), _at(0.2, 13), _at(1, 30)):
        state = step(state, position, zones, trains)
    # Arrived at Kelenföld (at the station of the Déli route) ...
    assert (state.state, state.route) == (AT_STATION, "kel_deli")
    # ... and on towards Déli with the same train: its ride.
    north = Position(KEL[0] + 0.0135, KEL[1] + 0.0016, 20, T0 + timedelta(minutes=33))
    state = step(state, north, zones, trains)
    north = Position(KEL[0] + 0.018, KEL[1] + 0.002, 20, T0 + timedelta(minutes=34))
    state = step(state, north, zones, trains)
    assert (state.state, state.route) == (ON_TRAIN, "kel_deli")


def test_leaving_ends_without_a_new_position() -> None:
    # Left the station on foot; home, the phone sends no more positions.
    state = _run(_at(0, 8), _at(0, 12, west=0.02))
    assert state.state == AT_STATION
    assert expire(state, T0 + timedelta(minutes=17)).state == AT_STATION
    assert expire(state, T0 + timedelta(minutes=18)).state == IDLE
    # Still at the station (not left): nothing ends.
    waiting = _run(_at(0, 8))
    assert expire(waiting, T0 + timedelta(hours=2)).state == AT_STATION


def _timed(live: bool) -> Train:
    """ON_TRACK with times: leaves at 7:10, at Kelenföld at 7:30."""
    length = along(KEL, ON_TRACK.path)
    return replace(
        ON_TRACK,
        timing=((0.0, TRAIN.departure), (length, TRAIN.arrival)),
        live=live,
    )


def test_car_ahead_of_the_train_is_not_on_it() -> None:
    train = _timed(live=True)
    # 7:12 and 7:13 the train is ~1.5-2 km along; a car on the motorway is
    # already 5-6 km along.
    state = _run(_at(0, 8), _at(0.4, 12), _at(0.45, 13), trains=[train])
    assert state.state != ON_TRAIN
    # Where the train is: on it.
    state = _run(_at(0, 8), _at(0.1, 12), _at(0.15, 13), trains=[train])
    assert state.state == ON_TRAIN


def test_ride_ends_away_from_the_train() -> None:
    train = _timed(live=True)
    state = _run(_at(0, 8), _at(0.1, 12), _at(0.15, 13), trains=[train])
    assert state.state == ON_TRAIN
    # Stopped near the track (a car at a red light) while the train goes on:
    # one position is not enough, two are.
    state = step(state, _at(0.15, 18), [ZONE], lambda _r: [train])
    assert state.state == ON_TRAIN
    assert state.misses == 1
    state = step(state, _at(0.16, 20), [ZONE], lambda _r: [train])
    assert state.state != ON_TRAIN


def test_late_train_without_live_data_may_be_behind() -> None:
    train = _timed(live=False)
    state = _run(_at(0, 8), _at(0.1, 12), _at(0.15, 13), trains=[train])
    assert state.state == ON_TRAIN
    # 10 minutes late (behind where it should be), no live data: still on it.
    state = step(state, _at(0.3, 24), [ZONE], lambda _r: [train])
    state = step(state, _at(0.35, 25), [ZONE], lambda _r: [train])
    assert state.state == ON_TRAIN
    # Far ahead of it (faster than the train): not on it.
    state = _run(_at(0, 8), _at(0.1, 12), _at(0.15, 13), trains=[train])
    state = step(state, _at(0.6, 15), [ZONE], lambda _r: [train])
    state = step(state, _at(0.65, 16), [ZONE], lambda _r: [train])
    assert state.state != ON_TRAIN
