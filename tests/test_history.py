"""Realtime history, platform statistics and average delay (pure)."""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

from custom_components.gtfs_commute.departures import Departure
from custom_components.gtfs_commute.history import (
    History,
    PlatformStats,
    average_delay,
    overlay,
    prune,
    prune_platforms,
    record,
    record_platforms,
    usual_platform,
)

TZ = ZoneInfo("Europe/Budapest")
NOW = datetime(2026, 12, 16, 13, 0, tzinfo=UTC)
STATION = "Biatorbágy"


def _dep(
    minutes: int,
    delay: int | None = None,
    platform: str | None = None,
    trip: str = "t1",
    day: str = "20261216",
    train: str = "4425 személyvonat",
    realtime: bool = True,
    cancelled: bool = False,
) -> Departure:
    scheduled = NOW + timedelta(minutes=minutes)
    return Departure(
        trip_id=trip,
        service_date=day,
        train=train,
        line="S12",
        color=None,
        text_color=None,
        headsign="Budapest-Déli",
        origin_sequence=5,
        destination_sequence=9,
        scheduled_departure=scheduled,
        expected_departure=scheduled + timedelta(seconds=delay or 0),
        scheduled_arrival=scheduled + timedelta(minutes=20),
        expected_arrival=scheduled + timedelta(minutes=20, seconds=delay or 0),
        delay=delay,
        arrival_delay=delay,
        platform=platform,
        platform_stop_id=f"x_{platform}" if platform else None,
        cancelled=cancelled,
        realtime=realtime,
    )


def test_departed_train_keeps_last_state() -> None:
    history: History = {}
    assert record(history, [_dep(-5, delay=180, platform="3")], STATION)
    # Recording the same again changes nothing.
    assert not record(history, [_dep(-5, delay=180, platform="3")], STATION)
    # The feed dropped it: the history gives its delay and platform back.
    (departed,) = overlay(history, [_dep(-5, realtime=False)], STATION, NOW)
    assert departed.realtime
    assert departed.delay == 180
    assert departed.expected_departure == NOW - timedelta(minutes=2)
    assert departed.platform == "3"


def test_platform_once_given_stays() -> None:
    history: History = {}
    record(history, [_dep(-5, delay=0, platform="3")], STATION)
    record(history, [_dep(-5, delay=60)], STATION)
    (departed,) = overlay(history, [_dep(-5, realtime=False)], STATION, NOW)
    assert departed.platform == "3"
    assert departed.delay == 60


def test_future_train_not_overlaid() -> None:
    history: History = {}
    record(history, [_dep(10, delay=60)], STATION)
    (train,) = overlay(history, [_dep(10, realtime=False)], STATION, NOW)
    assert not train.realtime


def test_prune_after_a_day() -> None:
    history: History = {}
    record(history, [_dep(-25 * 60, delay=0), _dep(-60, delay=0, trip="t2")], STATION)
    assert prune(history, NOW)
    assert len(history) == 1


def test_usual_platform_needs_90_percent() -> None:
    stats: PlatformStats = {}
    days = [f"202612{d:02d}" for d in range(1, 11)]
    for day in days[:9]:
        record_platforms(stats, [_dep(0, platform="3", day=day)], STATION, TZ)
    record_platforms(stats, [_dep(0, platform="5", day=days[9])], STATION, TZ)
    other_trip = _dep(0, trip="other", day="20261217")
    # Same train number on another day and trip id: 9 of 10 days = 90%.
    assert usual_platform(stats, other_trip, STATION, TZ) == "3"
    record_platforms(stats, [_dep(0, platform="5", day="20261211")], STATION, TZ)
    assert usual_platform(stats, other_trip, STATION, TZ) is None
    # Another train has no statistics.
    assert usual_platform(stats, _dep(0, train="4427"), STATION, TZ) is None


def test_usual_platform_needs_some_days() -> None:
    stats: PlatformStats = {}
    for day in ("20261214", "20261215"):
        record_platforms(stats, [_dep(0, platform="3", day=day)], STATION, TZ)
    assert usual_platform(stats, _dep(0), STATION, TZ) is None


def test_prune_platforms_after_30_days() -> None:
    stats: PlatformStats = {}
    record_platforms(stats, [_dep(0, platform="3", day="20261101")], STATION, TZ)
    record_platforms(stats, [_dep(0, platform="3", day="20261215")], STATION, TZ)
    assert prune_platforms(stats, date(2026, 12, 16))
    (days,) = stats.values()
    assert list(days) == ["20261215"]


def test_average_delay_is_median() -> None:
    departures = [
        _dep(-50, delay=120),
        _dep(-30, delay=240, trip="b"),
        _dep(-10, delay=2400, trip="c"),  # one very late train
        _dep(20, delay=300, trip="d"),
        _dep(25, realtime=False, trip="e"),  # no data: not counted
        _dep(-90, delay=600, trip="f"),  # too long ago
        replace(_dep(5, delay=900, trip="g"), cancelled=True),
    ]
    assert average_delay(departures, NOW) == (5, 4)
    assert average_delay(departures[:1], NOW) is None


def test_average_delay_follows_the_latest_trains() -> None:
    # Two trains an hour: a very late one 50 minutes ago, then on time.
    departures = [
        _dep(-58, delay=19 * 60),
        _dep(-5, delay=120, trip="b"),
        _dep(25, delay=60, trip="c"),
    ]
    assert average_delay(departures, NOW) == (2, 3)
