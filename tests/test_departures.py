"""Next departures: timetable and realtime matched per trip."""

from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timedelta

from custom_components.gtfs_commute.departures import TimetableIndex, merge_coupled
from custom_components.gtfs_commute.realtime import (
    RealtimeFeed,
    StopUpdate,
    TripRealtime,
    parse_trip_updates,
)
from custom_components.gtfs_commute.static import extract_timetable, route_key

from .conftest import FEED_TIME, ROUTES, STATIC_ZIP, TRIP_UPDATES

NOW = datetime.fromisoformat(FEED_TIME)
DAY = timedelta(hours=24)


def _index() -> TimetableIndex:
    return TimetableIndex(extract_timetable(STATIC_ZIP, ROUTES))


def _local(value: datetime) -> str:
    return value.astimezone(_index().tz).strftime("%H:%M")


def test_biatorbagy_to_kelenfold() -> None:
    feed = parse_trip_updates(TRIP_UPDATES)
    departures = _index().departures(route_key(*ROUTES[0]), NOW, feed, 5, DAY)
    first = departures[0]
    # The train seen in gtfs2 at the same moment: 12:38, 2 minutes late.
    assert _local(first.scheduled_departure) == "12:38"
    assert _local(first.expected_departure) == "12:40"
    assert first.delay == 120
    assert first.as_attribute()["delay"] == 2
    assert first.train == "4425 személyvonat"
    assert first.line == "S12"
    assert first.headsign == "Budapest-Déli"
    assert first.realtime
    assert len(departures) == 5
    assert not departures[-1].realtime


def test_platform_from_realtime_stop() -> None:
    feed = parse_trip_updates(TRIP_UPDATES)
    departures = _index().departures(route_key(*ROUTES[1]), NOW, feed, 5, DAY)
    first = departures[0]
    assert _local(first.scheduled_departure) == "12:25"
    # Déli: the realtime call names platform 11; the timetable only "_0".
    assert first.platform == "11"
    assert first.platform_stop_id is not None


def test_without_realtime() -> None:
    departures = _index().departures(route_key(*ROUTES[0]), NOW, None, 3, DAY)
    assert [d.delay for d in departures] == [None, None, None]
    assert not any(d.realtime for d in departures)
    assert _local(departures[0].expected_departure) == "12:38"


def test_delayed_train_stays_until_it_leaves() -> None:
    index = _index()
    key = route_key(*ROUTES[0])
    first = index.departures(key, NOW, None, 1, DAY)[0]
    feed = RealtimeFeed(
        timestamp=None,
        trips={
            (first.trip_id, first.service_date): TripRealtime(
                first.trip_id,
                first.service_date,
                updates=[StopUpdate(first.origin_sequence, "x_0", departure_delay=600)],
            )
        },
    )
    later = first.scheduled_departure + timedelta(minutes=5)
    assert index.departures(key, later, feed, 1, DAY)[0].trip_id == first.trip_id
    assert index.departures(key, later, None, 1, DAY)[0].trip_id != first.trip_id


def test_cancelled_train() -> None:
    index = _index()
    key = route_key(*ROUTES[0])
    first = index.departures(key, NOW, None, 1, DAY)[0]
    feed = RealtimeFeed(
        timestamp=None,
        trips={
            (first.trip_id, first.service_date): TripRealtime(
                first.trip_id, first.service_date, cancelled=True
            )
        },
    )
    departure = index.departures(key, NOW, feed, 1, DAY)[0]
    assert departure.cancelled
    assert departure.as_attribute()["cancelled"] is True


def test_after_midnight_and_next_day() -> None:
    late = datetime.fromisoformat("2026-12-16T22:30:00+00:00")  # 23:30 local
    departures = _index().departures(route_key(*ROUTES[0]), late, None, 5, DAY)
    assert departures
    assert all(d.expected_departure >= late for d in departures)
    assert departures == sorted(departures, key=lambda d: d.expected_departure)


def test_unknown_route() -> None:
    assert _index().departures("nowhere|else", NOW, None, 5, DAY) == []


def test_coupled_trips_are_one_train() -> None:
    departures = _index().departures(route_key(*ROUTES[0]), NOW, None, 2, DAY)
    s12, other = departures
    coupled = replace(s12, trip_id="x", line="Sz", train="4829 személyvonat")
    # The part with a line name wins, whatever the order.
    assert merge_coupled([coupled, s12, other]) == [s12, other]
    # The part with realtime data wins over a line name.
    live = replace(coupled, realtime=True)
    assert merge_coupled([s12, live]) == [live]


def test_platform_of_another_station_is_ignored() -> None:
    index = _index()
    feed = parse_trip_updates(TRIP_UPDATES)
    key = route_key(*ROUTES[1])
    first = index.departures(key, NOW, feed, 5, DAY)[0]
    assert first.platform == "11"
    # The same call, but the timetable says it is another station.
    trip_id, origin_index, _ = next(
        t for t in index.timetable["routes"][key]["trips"] if t[0] == first.trip_id
    )
    index.timetable["trips"][trip_id]["stops"][origin_index][4] = "005501057"
    again = index.departures(key, NOW, feed, 5, DAY)[0]
    assert again.trip_id == first.trip_id
    assert again.platform is None
