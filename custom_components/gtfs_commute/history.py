"""Realtime history, platform statistics and a route's average delay.

Pure Python without Home Assistant imports.

- The history keeps the last realtime state of each route departure for
  24 hours, so a departed train keeps its delay, platform and cancellation
  after the feed dropped it, and after a restart.
- The platform statistics count, per station and train, the platform it
  left from on each day of the last 30 days; a platform used on at least
  90% of them is the train's usual platform.
- The average delay of a route is the weighted median delay of its trains
  that left in the last hour or leave in the next half hour with realtime
  data; a train that left counts half as much every 15 minutes, so the
  latest trains decide.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable
from dataclasses import replace
from datetime import date, datetime, timedelta
from typing import Any

from .departures import Departure
from .static import normalize_name

HISTORY_KEEP = timedelta(hours=24)
STATS_DAYS = 30
USUAL_SHARE = 0.9
USUAL_MIN_DAYS = 3
AVERAGE_BEFORE = timedelta(minutes=60)
AVERAGE_AFTER = timedelta(minutes=30)
AVERAGE_MIN_TRAINS = 2
AVERAGE_HALF_LIFE = timedelta(minutes=15)

type History = dict[str, dict[str, Any]]
type PlatformStats = dict[str, dict[str, str]]


def history_key(departure: Departure, station: str) -> str:
    """Return the key of a departure at a station."""
    return f"{departure.trip_id}|{departure.service_date}|{normalize_name(station)}"


def record(history: History, departures: Iterable[Departure], station: str) -> bool:
    """Keep the realtime state of the departures; return whether it changed."""
    changed = False
    for departure in departures:
        if not departure.realtime:
            continue
        entry = {
            "scheduled": departure.scheduled_departure.isoformat(),
            "delay": departure.delay,
            "arrival_delay": departure.arrival_delay,
            "platform": departure.platform,
            "platform_stop_id": departure.platform_stop_id,
            "cancelled": departure.cancelled,
        }
        key = history_key(departure, station)
        old = history.get(key)
        if old is not None and entry["platform"] is None:
            # A platform once given stays known.
            entry["platform"] = old.get("platform")
            entry["platform_stop_id"] = old.get("platform_stop_id")
        if old != entry:
            history[key] = entry
            changed = True
    return changed


def prune(history: History, now: datetime) -> bool:
    """Forget departures older than a day; return whether any was removed."""
    limit = now - HISTORY_KEEP
    old = [
        key
        for key, entry in history.items()
        if datetime.fromisoformat(entry["scheduled"]) < limit
    ]
    for key in old:
        del history[key]
    return bool(old)


def overlay(
    history: History, departures: list[Departure], station: str, now: datetime
) -> list[Departure]:
    """Give departed trains without realtime data their last known state."""
    result = []
    for departure in departures:
        entry = (
            None if departure.realtime else history.get(history_key(departure, station))
        )
        if entry is None:
            result.append(departure)
            continue
        delay = entry.get("delay")
        arrival_delay = entry.get("arrival_delay")
        expected = departure.scheduled_departure + timedelta(seconds=delay or 0)
        if expected > now and not entry.get("cancelled"):
            # Still to leave: its last state may be out of date.
            result.append(departure)
            continue
        result.append(
            replace(
                departure,
                expected_departure=expected,
                expected_arrival=departure.scheduled_arrival
                + timedelta(seconds=(arrival_delay or delay or 0)),
                delay=delay,
                arrival_delay=arrival_delay,
                platform=entry.get("platform"),
                platform_stop_id=entry.get("platform_stop_id"),
                cancelled=bool(entry.get("cancelled")),
                realtime=True,
            )
        )
    return result


def train_id(departure: Departure, tz: Any) -> str:
    """Return what makes a train the same on every day: its number."""
    if departure.train:
        return departure.train
    local = departure.scheduled_departure.astimezone(tz)
    return f"{departure.line} {local:%H:%M}"


def stats_key(station: str, train: str) -> str:
    """Return the key of a train at a station in the platform statistics."""
    return f"{normalize_name(station)}|{train}"


def record_platforms(
    stats: PlatformStats, departures: Iterable[Departure], station: str, tz: Any
) -> bool:
    """Note the platform of each departure; return whether anything changed."""
    changed = False
    for departure in departures:
        if not departure.platform or departure.cancelled:
            continue
        days = stats.setdefault(stats_key(station, train_id(departure, tz)), {})
        if days.get(departure.service_date) != departure.platform:
            days[departure.service_date] = departure.platform
            changed = True
    return changed


def prune_platforms(stats: PlatformStats, today: date) -> bool:
    """Forget days older than the statistics window."""
    first = (today - timedelta(days=STATS_DAYS)).strftime("%Y%m%d")
    changed = False
    for key in list(stats):
        days = stats[key]
        for day in [d for d in days if d < first]:
            del days[day]
            changed = True
        if not days:
            del stats[key]
    return changed


def usual_platform(
    stats: PlatformStats, departure: Departure, station: str, tz: Any
) -> str | None:
    """Return the platform the train leaves from on at least 90% of days."""
    days = stats.get(stats_key(station, train_id(departure, tz)))
    if not days or len(days) < USUAL_MIN_DAYS:
        return None
    platform, count = Counter(days.values()).most_common(1)[0]
    return platform if count / len(days) >= USUAL_SHARE else None


def average_delay(
    departures: Iterable[Departure], now: datetime
) -> tuple[int, int] | None:
    """Return the weighted median delay (minutes) and the trains counted."""
    weighted: list[tuple[int, float]] = []
    for departure in departures:
        if (
            not departure.realtime
            or departure.delay is None
            or departure.cancelled
            or not now - AVERAGE_BEFORE
            <= departure.expected_departure
            <= now + AVERAGE_AFTER
        ):
            continue
        age = max(timedelta(0), now - departure.expected_departure)
        weighted.append((departure.delay, 0.5 ** (age / AVERAGE_HALF_LIFE)))
    if len(weighted) < AVERAGE_MIN_TRAINS:
        return None
    weighted.sort()
    half = sum(weight for _delay, weight in weighted) / 2
    total = 0.0
    for delay, weight in weighted:
        total += weight
        if total >= half:
            return max(0, round(delay / 60)), len(weighted)
    raise AssertionError  # pragma: no cover
