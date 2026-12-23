"""Travel state of a person: idle, approaching, at a station or on a train.

Pure Python without Home Assistant imports. ``step`` takes the previous
state and a new position; ``expire`` handles the passing of time between
two positions.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from itertools import pairwise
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
# A train counts as taken if it was expected to leave from this long before
# the person was last at the station (it may leave late without realtime
# saying so) ...
LATE_WINDOW = timedelta(minutes=15)
# ... until this long after the person left the station.
LEAVE_WINDOW = timedelta(minutes=3)
# On a train until this long after its expected arrival.
ARRIVAL_GRACE = timedelta(minutes=15)
# Leaving a station counts as taking a train only this far along its track.
BOARD_STEP = 300.0
# On a train only this close to its track.
CORRIDOR = 500.0
# After leaving a station, taking a train is looked for this long (the
# person counts as still at the station meanwhile).
LEAVING = timedelta(minutes=5)
# On a train only this close (along its track) to where it should be by its
# expected times; without live data only running ahead of it counts.
POSITION_SLACK = 1500.0
# Positions in a row that decide: boarding needs this many matching ones,
# a ride ends after this many that do not match.
CONFIRM = 2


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
    # [latitude, longitude] of its stops from the origin to the destination.
    path: tuple[tuple[float, float], ...] = ()
    # (metres along ``path``, expected time) of its stops, in order.
    timing: tuple[tuple[float, datetime], ...] = ()
    live: bool = False  # the times come from realtime data


@dataclass(slots=True)
class TravelState:
    """Where a person is in a journey."""

    state: str = IDLE
    route: str | None = None
    distance: float | None = None
    train: Train | None = None
    since: datetime | None = None
    # Got off a train at its destination: (route ridden, when).
    arrived: tuple[str, datetime] | None = None
    # Internal
    last: Position | None = None
    at_station_seen: datetime | None = None
    left_at: datetime | None = None  # left the station's radius then
    pending: str | None = None  # a train matched once after leaving
    misses: int = 0  # positions in a row away from the train on board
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

    # On a train: until it reaches the destination (not before its arrival
    # time), leaves its track, or should have arrived long ago.
    arrived: tuple[str, datetime] | None = None
    if prev.state == ON_TRAIN and prev.train is not None:
        train = prev.train
        zone = by_route.get(train.route)
        to_go = (
            distance(here, zone.destination)
            if zone is not None and zone.destination is not None
            else None
        )
        there = zone is not None and to_go is not None and to_go <= zone.station_radius
        if there and now >= train.arrival:
            arrived = (train.route, now)
        elif (
            zone is not None
            and not off_track(here, position.accuracy, train.path)
            and now <= train.arrival + ARRIVAL_GRACE
        ):
            misses = (
                0
                if near_train(here, position.accuracy, train, now)
                else prev.misses + 1
            )
            if misses < CONFIRM:
                return replace(prev, distance=to_go, last=position, misses=misses)
    new = _place(prev, position, zones, trains)
    if new.state == ON_TRAIN:
        new.arrived = None
    elif new.arrived is None:
        new.arrived = arrived or prev.arrived
    return new


def _place(
    prev: TravelState,
    position: Position,
    zones: Sequence[Zone],
    trains: Callable[[str], Sequence[Train]],
) -> TravelState:
    """Return the state at a position when not (or no longer) on a train."""
    now = position.time
    here = _point(position)
    by_route = {zone.route: zone for zone in zones}

    # Routes from the same station tie: kept in their configured order.
    near = sorted(
        (
            (distance(here, zone.origin), zone)
            for zone in zones
            if zone.origin is not None
        ),
        key=lambda item: item[0],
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

    # Just left a station: on a train if one left then and we are on its
    # track; looked for a few minutes, meanwhile still at the station.
    if prev.state == AT_STATION and prev.route in by_route:
        zone = by_route[prev.route]
        # Every route from this station: the one whose track we are on.
        train = None
        for other in [zone, *(z for z in zones if z.route != zone.route)]:
            if other.origin != zone.origin:
                continue
            train = _train_taken(prev, position, other, trains(other.route))
            if train is not None:
                zone = other
                break
        left_at = prev.left_at or now
        away = distance(here, zone.origin) if zone.origin is not None else None
        confirmed = train is not None and prev.pending == train.key
        if (
            not confirmed
            and away is not None
            and (train is not None or away <= zone.approach_radius)
            and now - left_at <= LEAVING
        ):
            # Looked for a while; a train found once needs one more match.
            return replace(
                prev,
                distance=away,
                last=position,
                left_at=left_at,
                pending=train.key if train is not None else None,
            )
        if confirmed and train is not None:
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
    start = (prev.at_station_seen or prev.last.time) - LATE_WINDOW
    end = position.time + LEAVE_WINDOW
    here = _point(position)
    candidates = [
        train
        for train in trains
        if not train.cancelled
        and start <= train.departure <= end
        and _heading(here, position.accuracy, zone, train)
        and near_train(here, position.accuracy, train, position.time)
    ]
    if not candidates:
        return None
    # The latest train that had left by now; else the first one about to.
    left = [t for t in candidates if t.departure <= position.time]
    if left:
        return max(left, key=lambda t: t.departure)
    return min(candidates, key=lambda t: t.departure)


def _heading(
    here: tuple[float, float], accuracy: float, zone: Zone, train: Train
) -> bool:
    """Return whether a position is on the way of a train that just left.

    At least ``BOARD_STEP`` along its track (and near it); without the
    stops' locations, that much closer to the destination than the origin.
    """
    if len(train.path) >= 2:
        along, off = _along(here, train.path)
        return along >= BOARD_STEP and off - accuracy <= CORRIDOR
    if zone.origin is None or zone.destination is None:
        return False
    return (
        distance(zone.origin, zone.destination) - distance(here, zone.destination)
        >= BOARD_STEP
    )


def near_train(
    here: tuple[float, float], accuracy: float, train: Train, now: datetime
) -> bool:
    """Return whether a position fits where the train should be now.

    Within ``POSITION_SLACK`` along its track of the place its expected times
    give; without live data it may be late, so only being ahead counts.
    Without a track or times it fits.
    """
    expected = _expected_along(train.timing, now)
    if expected is None or len(train.path) < 2:
        return True
    ahead = _along(here, train.path)[0] - expected
    slack = POSITION_SLACK + accuracy
    if train.live:
        return abs(ahead) <= slack
    return ahead <= slack


def _expected_along(
    timing: Sequence[tuple[float, datetime]], now: datetime
) -> float | None:
    """Return how far along its track a train should be (linear in time)."""
    if len(timing) < 2:
        return None
    if now <= timing[0][1]:
        return timing[0][0]
    for (a_along, a_time), (b_along, b_time) in pairwise(timing):
        if now <= b_time:
            span = (b_time - a_time).total_seconds()
            part = (now - a_time).total_seconds() / span if span > 0 else 1.0
            return a_along + (b_along - a_along) * part
    return timing[-1][0]


def along(point: tuple[float, float], path: Sequence[tuple[float, float]]) -> float:
    """Return how far along a track (metres) the point nearest to it is."""
    return _along(point, path)[0]


def off_track(
    here: tuple[float, float], accuracy: float, path: Sequence[tuple[float, float]]
) -> bool:
    """Return whether a position is surely farther than ``CORRIDOR`` from a track."""
    if len(path) < 2:
        return False
    return _along(here, path)[1] - accuracy > CORRIDOR


def _along(
    here: tuple[float, float], path: Sequence[tuple[float, float]]
) -> tuple[float, float]:
    """Return how far along a track the nearest point is, and how far off.

    Metres, on a flat map around ``here`` (fine for a few tens of km).
    """
    scale = math.radians(1) * EARTH_RADIUS
    cos = math.cos(math.radians(here[0]))

    def flat(point: tuple[float, float]) -> tuple[float, float]:
        return ((point[1] - here[1]) * cos * scale, (point[0] - here[0]) * scale)

    points = [flat(point) for point in path]
    best = (0.0, math.inf)
    walked = 0.0
    for (ax, ay), (bx, by) in pairwise(points):
        dx, dy = bx - ax, by - ay
        length = math.hypot(dx, dy)
        t = 0.0 if length == 0 else max(0.0, min(1.0, -(ax * dx + ay * dy) / length**2))
        off = math.hypot(ax + t * dx, ay + t * dy)
        if off < best[1]:
            best = (walked + t * length, off)
        walked += length
    return best


def expire(prev: TravelState, now: datetime, zones: Sequence[Zone] = ()) -> TravelState:
    """Return the state after time passed without a new position.

    A train standing at the destination (the person is there) arrives at its
    arrival time even without a new position.
    """
    if prev.state == ON_TRAIN and prev.train is not None:
        zone = next((z for z in zones if z.route == prev.train.route), None)
        if (
            zone is not None
            and prev.distance is not None
            and prev.distance <= zone.station_radius
            and now >= prev.train.arrival
            and prev.last is not None
        ):
            new = _place(prev, replace(prev.last, time=now), zones, lambda _r: [])
            new.arrived = (prev.train.route, now)
            return new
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
    # Left the station and no train found in time (also without a new
    # position, e.g. at home where the phone rarely sends one).
    left = (
        prev.state == AT_STATION
        and prev.left_at is not None
        and now - prev.left_at > LEAVING
    )
    if arrived or timed_out or left:
        new = _changed(prev, TravelState(state=IDLE, last=prev.last), now)
        new.arrived = prev.arrived
        return new
    return prev
