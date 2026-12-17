"""Parsing trip updates and estimating a call."""

from __future__ import annotations

import pytest

from custom_components.gtfs_commute.realtime import (
    RealtimeFeedError,
    StopUpdate,
    TripRealtime,
    estimate_call,
    parse_trip_updates,
)

from .conftest import TRIP_UPDATES


def test_parse_fixture() -> None:
    feed = parse_trip_updates(TRIP_UPDATES)
    assert feed.timestamp == 1797419936
    assert len(feed.trips) == 118


@pytest.mark.parametrize(
    "body",
    [b"", b"<html><body>Access denied</body></html>", b"\x00\x01garbage\xff"],
)
def test_not_a_feed(body: bytes) -> None:
    with pytest.raises(RealtimeFeedError):
        parse_trip_updates(body)


def _trip() -> TripRealtime:
    return TripRealtime(
        trip_id="t",
        start_date="20261216",
        updates=[
            StopUpdate(1, "a_0", departure_delay=0),
            StopUpdate(5, "c_3", arrival_delay=120, departure_delay=180),
            StopUpdate(9, "e_0", arrival_time=1_000_300),
        ],
    )


def test_exact_update() -> None:
    estimate = estimate_call(_trip(), 5, None, None)
    assert estimate.exact
    assert estimate.departure_delay == 180
    assert estimate.arrival_delay == 120
    assert estimate.stop_id == "c_3"


def test_propagated_from_earlier_update() -> None:
    estimate = estimate_call(_trip(), 7, None, None)
    assert not estimate.exact
    assert estimate.departure_delay == 180
    assert estimate.stop_id is None


def test_delay_from_time() -> None:
    estimate = estimate_call(_trip(), 9, 1_000_000, None)
    assert estimate.arrival_delay == 300


def test_before_first_update() -> None:
    trip = TripRealtime("t", None, updates=[StopUpdate(4, "x", departure_delay=60)])
    estimate = estimate_call(trip, 2, None, None)
    assert estimate.departure_delay is None


def test_not_started_without_delay_is_not_live() -> None:
    feed = parse_trip_updates(TRIP_UPDATES)
    assert feed.timestamp is not None
    later = feed.trips[("36802685", "20261216")]
    assert (later.updates[0].departure_time or 0) > feed.timestamp
    assert not later.live
    live = [trip for trip in feed.trips.values() if trip.live]
    assert 0 < len(live) < len(feed.trips)
    assert all(
        (trip.updates[0].departure_time or trip.updates[0].arrival_time or 0)
        <= feed.timestamp
        or any(s.departure_delay or s.arrival_delay for s in trip.updates)
        for trip in live
    )
