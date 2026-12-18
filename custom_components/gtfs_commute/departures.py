"""Next departures of a route: timetable plus realtime, matched per trip.

Pure Python without Home Assistant imports.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
import re
from typing import Any
from zoneinfo import ZoneInfo

from .realtime import CallEstimate, RealtimeFeed, estimate_call
from .static import Timetable

# Departures whose scheduled time passed longer ago than this are not
# considered even when delayed.
MAX_DELAY = timedelta(hours=4)


@dataclass(slots=True)
class Departure:
    """One departure of a route, with what the realtime feed says about it."""

    trip_id: str
    service_date: str
    train: str
    line: str
    color: str | None
    text_color: str | None
    headsign: str
    origin_sequence: int
    destination_sequence: int
    scheduled_departure: datetime
    expected_departure: datetime
    scheduled_arrival: datetime
    expected_arrival: datetime
    delay: int | None
    arrival_delay: int | None
    platform: str | None
    platform_stop_id: str | None
    cancelled: bool
    realtime: bool
    platform_changed: bool = False
    # The platform it leaves from on (almost) every day, if known.
    usual_platform: str | None = None

    @property
    def key(self) -> str:
        """Return what names the train on its service day: trip_id|date."""
        return f"{self.trip_id}|{self.service_date}"

    def leaves(self, live: bool) -> datetime:
        """Return when it leaves: expected with live data, else as scheduled.

        A cancelled train keeps its scheduled time.
        """
        if live and not self.cancelled:
            return self.expected_departure
        return self.scheduled_departure

    def as_attribute(self) -> dict[str, Any]:
        """Return the departure as a state attribute entry."""
        return {
            "scheduled_departure": self.scheduled_departure.isoformat(),
            "expected_departure": self.expected_departure.isoformat(),
            "scheduled_arrival": self.scheduled_arrival.isoformat(),
            "expected_arrival": self.expected_arrival.isoformat(),
            "delay": _minutes(self.delay),
            "arrival_delay": _minutes(self.arrival_delay),
            "train": self.train,
            "line": self.line,
            "color": self.color,
            "text_color": self.text_color,
            "headsign": self.headsign,
            "platform": self.platform,
            "platform_changed": self.platform_changed,
            "usual_platform": self.usual_platform,
            "cancelled": self.cancelled,
            "realtime": self.realtime,
            "trip_id": self.trip_id,
            "service_date": self.service_date,
        }


def _minutes(seconds: int | None) -> int | None:
    return None if seconds is None else round(seconds / 60)


@dataclass(slots=True)
class TrainCall:
    """One stop of a train, with what the realtime feed says about it."""

    name: str
    sequence: int
    scheduled_arrival: datetime | None
    scheduled_departure: datetime | None
    expected_arrival: datetime | None
    expected_departure: datetime | None
    delay: int | None  # seconds, departure (arrival at the last stop)
    platform: str | None
    skipped: bool

    def as_attribute(self) -> dict[str, Any]:
        """Return the call for an action response."""
        return {
            "name": self.name,
            "scheduled_arrival": _iso(self.scheduled_arrival),
            "scheduled_departure": _iso(self.scheduled_departure),
            "expected_arrival": _iso(self.expected_arrival),
            "expected_departure": _iso(self.expected_departure),
            "delay": _minutes(self.delay),
            "platform": self.platform,
            "skipped": self.skipped,
        }


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value else None


_PLATFORM_SUFFIX = re.compile(r"_([0-9A-Za-z]+)$")


def merge_coupled(departures: list[Departure]) -> list[Departure]:
    """Keep one of the trips that run coupled as one train.

    Some timetables list the parts of one train as separate trips (MÁV: an
    ``S12`` and an ``Sz`` with its own number, leaving and arriving at the
    same minutes). The one with realtime data wins, then the one with a line
    name (one that has a digit).
    """
    best: dict[tuple[Any, ...], Departure] = {}
    for departure in departures:
        key = (
            departure.service_date,
            departure.scheduled_departure,
            departure.scheduled_arrival,
            departure.headsign,
        )
        kept = best.get(key)
        if kept is None or _rank(departure) > _rank(kept):
            best[key] = departure
    return list(best.values())


def _rank(departure: Departure) -> tuple[bool, bool]:
    return (departure.realtime, any(c.isdigit() for c in departure.line))


class TimetableIndex:
    """A timetable with its service days as sets, for repeated lookups."""

    def __init__(self, timetable: Timetable) -> None:
        """Index the timetable."""
        self.timetable = timetable
        self.tz = ZoneInfo(timetable["timezone"])
        self.service_days = {
            service_id: set(days) for service_id, days in timetable["services"].items()
        }

    def service_base(self, day: date) -> datetime:
        """Return noon minus 12 hours of a service day (GTFS time zero)."""
        return datetime.combine(day, time(12), self.tz) - timedelta(hours=12)

    def departures(
        self,
        key: str,
        now: datetime,
        feed: RealtimeFeed | None,
        count: int | None,
        lookahead: timedelta,
        lookback: timedelta = timedelta(0),
    ) -> list[Departure]:
        """Return the departures of route ``key`` around ``now``.

        Trains still to leave (by their expected time) up to ``lookahead``,
        and those that left within ``lookback``; at most ``count`` of them.
        """
        route = self.timetable["routes"].get(key)
        if route is None:
            return []
        local_now = now.astimezone(self.tz)
        shown_from = now - lookback
        earliest = shown_from - MAX_DELAY
        latest = now + lookahead
        # Trips after midnight belong to the previous service day.
        first_day = local_now.date() - timedelta(days=2)
        days = [
            first_day + timedelta(days=offset)
            for offset in range(
                (latest.astimezone(self.tz).date() - first_day).days + 1
            )
        ]
        results: list[Departure] = []
        for trip_id, origin_index, destination_index in route["trips"]:
            trip = self.timetable["trips"][trip_id]
            running = self.service_days.get(trip["service_id"], set())
            origin = trip["stops"][origin_index]
            destination = trip["stops"][destination_index]
            for day in days:
                service_date = day.strftime("%Y%m%d")
                if service_date not in running:
                    continue
                base = self.service_base(day)
                scheduled_departure = base + timedelta(seconds=origin[3] or 0)
                if not earliest <= scheduled_departure <= latest:
                    continue
                scheduled_arrival = base + timedelta(seconds=destination[2] or 0)
                departure = self._departure(
                    trip_id,
                    service_date,
                    origin,
                    destination,
                    scheduled_departure,
                    scheduled_arrival,
                    feed,
                )
                if departure.leaves(True) >= shown_from:
                    results.append(departure)
        results = merge_coupled(results)
        results.sort(key=lambda d: (d.expected_departure, d.scheduled_departure))
        return results if count is None else results[:count]

    def calls(
        self, departure: Departure, feed: RealtimeFeed | None
    ) -> list[tuple[str, datetime]]:
        """Return the stops after the origin up to the destination.

        Each with its expected arrival (the scheduled one without realtime).
        """
        trip = self.timetable["trips"].get(departure.trip_id)
        if trip is None:
            return []
        day = datetime.strptime(departure.service_date, "%Y%m%d").date()
        base = self.service_base(day)
        update = (
            feed.get(departure.trip_id, departure.service_date)
            if feed is not None
            else None
        )
        result: list[tuple[str, datetime]] = []
        for stop in trip["stops"]:
            sequence = int(stop[0])
            if (
                not departure.origin_sequence
                < sequence
                <= departure.destination_sequence
            ):
                continue
            seconds = stop[2] if stop[2] is not None else stop[3]
            scheduled = base + timedelta(seconds=seconds or 0)
            delay = 0
            if update is not None:
                estimate = estimate_call(
                    update, sequence, int(scheduled.timestamp()), None
                )
                delay = estimate.arrival_delay or 0
            result.append((str(stop[1]), scheduled + timedelta(seconds=delay)))
        return result

    def train_calls(
        self, trip_id: str, service_date: str, feed: RealtimeFeed | None
    ) -> list[TrainCall]:
        """Return every stop of a train on a service day."""
        trip = self.timetable["trips"].get(trip_id)
        if trip is None:
            return []
        base = self.service_base(datetime.strptime(service_date, "%Y%m%d").date())
        update = feed.get(trip_id, service_date) if feed is not None else None
        result: list[TrainCall] = []
        for stop in trip["stops"]:
            sequence = int(stop[0])
            arrival = base + timedelta(seconds=stop[2]) if stop[2] is not None else None
            departure = (
                base + timedelta(seconds=stop[3]) if stop[3] is not None else None
            )
            arrival_delay = departure_delay = None
            platform = None
            skipped = False
            if update is not None:
                estimate = estimate_call(
                    update,
                    sequence,
                    int(arrival.timestamp()) if arrival else None,
                    int(departure.timestamp()) if departure else None,
                )
                arrival_delay = estimate.arrival_delay
                departure_delay = estimate.departure_delay
                skipped = estimate.skipped
                if (
                    estimate.exact
                    and estimate.stop_id
                    and _same_station(stop, estimate.stop_id)
                ):
                    platform = self.timetable["platforms"].get(estimate.stop_id)
                    if platform is None:
                        # MÁV names the platform in the stop id: <station>_<n>.
                        match = _PLATFORM_SUFFIX.search(estimate.stop_id)
                        if match and match.group(1) != "0":
                            platform = match.group(1)
            result.append(
                TrainCall(
                    name=str(stop[1]),
                    sequence=sequence,
                    scheduled_arrival=arrival,
                    scheduled_departure=departure,
                    expected_arrival=(
                        arrival + timedelta(seconds=arrival_delay or 0)
                        if arrival
                        else None
                    ),
                    expected_departure=(
                        departure + timedelta(seconds=departure_delay or 0)
                        if departure
                        else None
                    ),
                    delay=departure_delay if departure else arrival_delay,
                    platform=platform,
                    skipped=skipped,
                )
            )
        return result

    def _departure(
        self,
        trip_id: str,
        service_date: str,
        origin: list[object],
        destination: list[object],
        scheduled_departure: datetime,
        scheduled_arrival: datetime,
        feed: RealtimeFeed | None,
    ) -> Departure:
        trip = self.timetable["trips"][trip_id]
        origin_sequence = int(str(origin[0]))
        destination_sequence = int(str(destination[0]))
        update = feed.get(trip_id, service_date) if feed is not None else None
        at_origin = CallEstimate(None, None, None, skipped=False, exact=False)
        at_destination = at_origin
        cancelled = False
        if update is not None:
            cancelled = update.cancelled
            at_origin = estimate_call(
                update,
                origin_sequence,
                None,
                int(scheduled_departure.timestamp()),
            )
            at_destination = estimate_call(
                update,
                destination_sequence,
                int(scheduled_arrival.timestamp()),
                None,
            )
            cancelled = cancelled or at_origin.skipped or at_destination.skipped
        delay = at_origin.departure_delay
        arrival_delay = at_destination.arrival_delay
        if arrival_delay is None:
            arrival_delay = delay
        platform_stop_id = (
            at_origin.stop_id
            if at_origin.exact
            and at_origin.stop_id
            and _same_station(origin, at_origin.stop_id)
            else None
        )
        return Departure(
            trip_id=trip_id,
            service_date=service_date,
            train=trip["train"],
            line=trip["line"],
            color=trip["color"],
            text_color=trip["text_color"],
            headsign=trip["headsign"],
            origin_sequence=origin_sequence,
            destination_sequence=destination_sequence,
            scheduled_departure=scheduled_departure,
            expected_departure=scheduled_departure + timedelta(seconds=delay or 0),
            scheduled_arrival=scheduled_arrival,
            expected_arrival=scheduled_arrival + timedelta(seconds=arrival_delay or 0),
            delay=delay,
            arrival_delay=arrival_delay,
            platform=(
                self.timetable["platforms"].get(platform_stop_id)
                if platform_stop_id
                else None
            ),
            platform_stop_id=platform_stop_id,
            cancelled=cancelled,
            realtime=update is not None and update.live,
        )


def _same_station(stop: list[Any] | list[object], stop_id: str) -> bool:
    """Whether a realtime stop id (<station>_<platform>) is the call's station.

    A feed that numbers the calls differently would otherwise give one
    station the platform of another.
    """
    if len(stop) < 5 or not stop[4]:
        return True
    return stop_id.split("_", maxsplit=1)[0] == str(stop[4]).split("_", maxsplit=1)[0]
