"""GTFS-RT trip updates: parse the feed and estimate a trip's call at a stop.

Pure Python without Home Assistant imports.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from google.protobuf.message import DecodeError
from google.transit import gtfs_realtime_pb2

_CANCELED = gtfs_realtime_pb2.TripDescriptor.CANCELED
_SKIPPED = gtfs_realtime_pb2.TripUpdate.StopTimeUpdate.SKIPPED


class RealtimeFeedError(Exception):
    """The response is not a GTFS-RT feed."""


@dataclass(slots=True)
class StopUpdate:
    """Prediction for one call of a trip."""

    stop_sequence: int | None
    stop_id: str
    arrival_delay: int | None = None
    arrival_time: int | None = None
    departure_delay: int | None = None
    departure_time: int | None = None
    skipped: bool = False


@dataclass(slots=True)
class TripRealtime:
    """Realtime state of one trip on one service day."""

    trip_id: str
    start_date: str | None
    cancelled: bool = False
    updates: list[StopUpdate] = field(default_factory=list)
    # False for a train that has not started and has no delay yet: MÁV lists
    # the day's later trains with zero delays, which is no observation.
    live: bool = True


@dataclass(slots=True)
class CallEstimate:
    """What the realtime feed says about one call."""

    arrival_delay: int | None
    departure_delay: int | None
    stop_id: str | None
    skipped: bool
    exact: bool


@dataclass(slots=True)
class RealtimeFeed:
    """A parsed trip updates feed."""

    timestamp: int | None
    trips: dict[tuple[str, str | None], TripRealtime]

    def get(self, trip_id: str, service_date: str) -> TripRealtime | None:
        """Return the update of a trip on a service day."""
        return self.trips.get((trip_id, service_date)) or self.trips.get(
            (trip_id, None)
        )


def parse_trip_updates(data: bytes) -> RealtimeFeed:
    """Parse a GTFS-RT trip updates feed; raise if it is not one."""
    if not data:
        raise RealtimeFeedError("Empty response")
    if data.lstrip()[:1] == b"<":
        raise RealtimeFeedError("HTML or XML instead of a GTFS-RT feed")
    message = gtfs_realtime_pb2.FeedMessage()
    try:
        message.ParseFromString(data)
    except DecodeError as err:
        raise RealtimeFeedError(f"Not a GTFS-RT feed: {err}") from err
    if not message.header.gtfs_realtime_version:
        raise RealtimeFeedError("GTFS-RT header without a version")

    trips: dict[tuple[str, str | None], TripRealtime] = {}
    for entity in message.entity:
        if not entity.HasField("trip_update"):
            continue
        update = entity.trip_update
        trip = update.trip
        if not trip.trip_id:
            continue
        start_date = trip.start_date or None
        result = TripRealtime(
            trip_id=trip.trip_id,
            start_date=start_date,
            cancelled=trip.schedule_relationship == _CANCELED,
        )
        for stu in update.stop_time_update:
            stop = StopUpdate(
                stop_sequence=stu.stop_sequence
                if stu.HasField("stop_sequence")
                else None,
                stop_id=stu.stop_id,
                skipped=stu.schedule_relationship == _SKIPPED,
            )
            if stu.HasField("arrival"):
                if stu.arrival.HasField("delay"):
                    stop.arrival_delay = stu.arrival.delay
                if stu.arrival.HasField("time"):
                    stop.arrival_time = stu.arrival.time
            if stu.HasField("departure"):
                if stu.departure.HasField("delay"):
                    stop.departure_delay = stu.departure.delay
                if stu.departure.HasField("time"):
                    stop.departure_time = stu.departure.time
            result.updates.append(stop)
        result.updates.sort(
            key=lambda s: s.stop_sequence if s.stop_sequence is not None else -1
        )
        trips[(trip.trip_id, start_date)] = result
    timestamp = (
        message.header.timestamp if message.header.HasField("timestamp") else None
    )
    for result in trips.values():
        result.live = _observed(result, timestamp)
    return RealtimeFeed(timestamp=timestamp, trips=trips)


def _observed(trip: TripRealtime, timestamp: int | None) -> bool:
    """Whether the update says more than the timetable.

    True when the trip is cancelled, skips a stop, has a delay, or has
    started (its first predicted time is not after the feed's time).
    """
    if trip.cancelled or timestamp is None:
        return True
    for stop in trip.updates:
        if stop.skipped or stop.arrival_delay or stop.departure_delay:
            return True
    for stop in trip.updates:
        first = stop.departure_time or stop.arrival_time
        if first is not None:
            return first <= timestamp
    return False


def estimate_call(
    trip: TripRealtime,
    stop_sequence: int,
    scheduled_arrival: int | None,
    scheduled_departure: int | None,
) -> CallEstimate:
    """Estimate the delays of a trip at one call (stop_sequence).

    Times are POSIX timestamps. A call without its own update takes the
    delay of the nearest earlier update (GTFS-RT propagation); before the
    first update there is no prediction.
    """
    previous: StopUpdate | None = None
    for stop in trip.updates:
        if stop.stop_sequence is None:
            continue
        if stop.stop_sequence == stop_sequence:
            arrival = _delay(stop.arrival_delay, stop.arrival_time, scheduled_arrival)
            departure = _delay(
                stop.departure_delay, stop.departure_time, scheduled_departure
            )
            return CallEstimate(
                arrival_delay=arrival if arrival is not None else departure,
                departure_delay=departure if departure is not None else arrival,
                stop_id=stop.stop_id or None,
                skipped=stop.skipped,
                exact=True,
            )
        if stop.stop_sequence < stop_sequence:
            previous = stop
        else:
            break
    if previous is None:
        return CallEstimate(None, None, None, skipped=False, exact=False)
    delay = previous.departure_delay
    if delay is None:
        delay = previous.arrival_delay
    return CallEstimate(delay, delay, None, skipped=False, exact=False)


def _delay(delay: int | None, time: int | None, scheduled: int | None) -> int | None:
    if delay is not None:
        return delay
    if time is not None and scheduled is not None:
        return time - scheduled
    return None
