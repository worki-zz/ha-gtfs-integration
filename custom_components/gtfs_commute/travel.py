"""Travel state of a person: idle, approaching, at a station or on a train.

Pure Python without Home Assistant imports. ``step`` takes the previous
state and a new position; ``expire`` handles the passing of time between
two positions.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
import math

IDLE = "idle"
APPROACHING = "approaching"
AT_STATION = "at_station"
ON_TRAIN = "on_train"
STATES = [IDLE, APPROACHING, AT_STATION, ON_TRAIN]

EARTH_RADIUS = 6_371_000.0  # metres

# Positions less accurate than this are ignored.
MAX_ACCURACY = 1000.0
# Getting this much closer to a station counts as heading there.
APPROACH_STEP = 100.0
# Approaching ends after moving this much farther away again ...
APPROACH_SLACK = 300.0
# ... or after this long without getting closer.
APPROACH_TIMEOUT = timedelta(minutes=20)
# A train counts as taken if it left this close to the time the person left
# the station.
LEAVE_WINDOW = timedelta(minutes=3)
# On a train until this long after its expected arrival.
ARRIVAL_GRACE = timedelta(minutes=15)


@dataclass(slots=True, frozen=True)
class Position:
    """A position of a person."""

    latitude: float
    longitude: float
    accuracy: float
    time: datetime


@dataclass(slots=True, frozen=True)
class Zone:
    """The stations of a route and their radii (metres)."""

    route: str  # subentry id
    origin: tuple[float, float] | None
    destination: tuple[float, float] | None
    station_radius: float
    approach_radius: float
    # People for whom the route is not picked as the nearest.
    skip_nearest: frozenset[str] = frozenset()


@dataclass(slots=True, frozen=True)
class Train:
    """A departure that a person may take."""

    key: str
    route: str
    departure: datetime  # expected
    arrival: datetime  # expected
    cancelled: bool = False


@dataclass(slots=True)
class TravelState:
    """Where a person is in a journey."""

    state: str = IDLE
    route: str | None = None
    distance: float | None = None
    train: Train | None = None
    since: datetime | None = None
    # Internal
    last: Position | None = None
    at_station_seen: datetime | None = None
    closest: float | None = None
    closer_at: datetime | None = None


def distance(a: tuple[float, float], b: tuple[float, float]) -> float:
    """Return the great-circle distance of two points in metres."""
    lat1, lon1 = map(math.radians, a)
    lat2, lon2 = map(math.radians, b)
    h = (
        math.sin((lat2 - lat1) / 2) ** 2
        + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
    )
    return 2 * EARTH_RADIUS * math.asin(math.sqrt(h))


def nearest_route(
    zones: Sequence[Zone], position: Position, person: str | None = None
) -> str | None:
    """Return the route whose origin station is the nearest (None if unknown).

    Routes that ``person`` skips are left out.
    """
    if position.accuracy > MAX_ACCURACY:
        return None
    here = _point(position)
    near = [
        (distance(here, zone.origin), zone.route)
        for zone in zones
        if zone.origin is not None and person not in zone.skip_nearest
    ]
    return min(near)[1] if near else None


def _point(position: Position) -> tuple[float, float]:
    return (position.latitude, position.longitude)


def _changed(prev: TravelState, new: TravelState, now: datetime) -> TravelState:
    if new.state != prev.state or new.route != prev.route:
        new.since = now
    else:
        new.since = prev.since or now
    return new


def step(
    prev: TravelState,
    position: Position,
    zones: Sequence[Zone],
    trains: Callable[[str], Sequence[Train]],
) -> TravelState:
    """Return the state after a new position."""
    if position.accuracy > MAX_ACCURACY:
        return prev
    now = position.time
    here = _point(position)
    by_route = {zone.route: zone for zone in zones}

    # On a train: until it reaches the destination or should have.
    if prev.state == ON_TRAIN and prev.train is not None:
        zone = by_route.get(prev.train.route)
        arrived = (
            zone is not None
            and zone.destination is not None
            and distance(here, zone.destination) <= zone.station_radius
        )
        if (
            zone is not None
            and not arrived
            and now <= prev.train.arrival + ARRIVAL_GRACE
        ):
            return replace(
                prev,
                distance=distance(here, zone.destination) if zone.destination else None,
                last=position,
            )

    near = sorted(
        (distance(here, zone.origin), zone) for zone in zones if zone.origin is not None
    )

    # At a station.
    at = [(d, zone) for d, zone in near if d <= zone.station_radius]
    if at:
        d, zone = at[0]
        return _changed(
            prev,
            TravelState(
                state=AT_STATION,
                route=zone.route,
                distance=d,
                last=position,
                at_station_seen=now,
            ),
            now,
        )

    # Just left a station: on a train if one left then and we head its way.
    if prev.state == AT_STATION and prev.route in by_route:
        zone = by_route[prev.route]
        train = _train_taken(prev, position, zone, trains(zone.route))
        if train is not None:
            return _changed(
                prev,
                TravelState(
                    state=ON_TRAIN,
                    route=zone.route,
                    distance=(
                        distance(here, zone.destination) if zone.destination else None
                    ),
                    train=train,
                    last=position,
                ),
                now,
            )

    # Approaching the nearest station within its approach radius.
    for d, zone in near:
        if d > zone.approach_radius:
            continue
        if prev.state == APPROACHING and prev.route == zone.route:
            closest = min(prev.closest or d, d)
            if d <= closest + APPROACH_SLACK:
                closer = d < (prev.distance or d) - 1
                return replace(
                    prev,
                    distance=d,
                    closest=closest,
                    closer_at=now if closer else prev.closer_at,
                    last=position,
                )
        elif prev.last is not None and zone.origin is not None:
            before = distance(_point(prev.last), zone.origin)
            if before - d >= APPROACH_STEP:
                return _changed(
                    prev,
                    TravelState(
                        state=APPROACHING,
                        route=zone.route,
                        distance=d,
                        closest=d,
                        closer_at=now,
                        last=position,
                    ),
                    now,
                )
        break  # only the nearest station within reach counts

    return _changed(prev, TravelState(state=IDLE, last=position), now)


def _train_taken(
    prev: TravelState, position: Position, zone: Zone, trains: Sequence[Train]
) -> Train | None:
    """Return the train taken when leaving the station of ``zone``."""
    if prev.last is None or zone.destination is None:
        return None
    # Heading for the destination, not away from it.
    if distance(_point(position), zone.destination) >= distance(
        _point(prev.last), zone.destination
    ):
        return None
    start = (prev.at_station_seen or prev.last.time) - LEAVE_WINDOW
    end = position.time + LEAVE_WINDOW
    candidates = [
        train
        for train in trains
        if not train.cancelled and start <= train.departure <= end
    ]
    if not candidates:
        return None
    # The latest train that had left by now; else the first one about to.
    left = [t for t in candidates if t.departure <= position.time]
    if left:
        return max(left, key=lambda t: t.departure)
    return min(candidates, key=lambda t: t.departure)


def expire(prev: TravelState, now: datetime) -> TravelState:
    """Return the state after time passed without a new position."""
    arrived = (
        prev.state == ON_TRAIN
        and prev.train is not None
        and now > prev.train.arrival + ARRIVAL_GRACE
    )
    timed_out = (
        prev.state == APPROACHING
        and prev.closer_at is not None
        and now - prev.closer_at > APPROACH_TIMEOUT
    )
    if arrived or timed_out:
        return _changed(prev, TravelState(state=IDLE, last=prev.last), now)
    return prev
