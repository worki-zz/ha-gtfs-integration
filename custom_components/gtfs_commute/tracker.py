"""Follows the people of a feed and keeps fast refresh on while they travel."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
from datetime import datetime, timedelta
import logging
from typing import TYPE_CHECKING

from homeassistant.core import (
    CALLBACK_TYPE,
    Event,
    EventStateChangedData,
    HomeAssistant,
    State,
    callback,
)
from homeassistant.helpers.event import async_track_state_change_event
from homeassistant.util import dt as dt_util

from .travel import (
    IDLE,
    MAX_ACCURACY,
    Position,
    Train,
    TravelState,
    Zone,
    expire,
    nearest_route,
    step,
)

if TYPE_CHECKING:
    from .coordinator import GtfsCommuteCoordinator
    from .departures import Departure

_LOGGER = logging.getLogger(__name__)

# Trains looked at when someone leaves a station.
TRAIN_WINDOW = timedelta(minutes=30)


def position_of(state: State | None) -> Position | None:
    """Return the position of a person entity, if it has one."""
    if state is None:
        return None
    attributes = state.attributes
    try:
        latitude = float(attributes["latitude"])
        longitude = float(attributes["longitude"])
    except KeyError, TypeError, ValueError:
        return None
    try:
        accuracy = float(attributes.get("gps_accuracy") or 0)
    except TypeError, ValueError:
        accuracy = 0.0
    return Position(latitude, longitude, accuracy, state.last_updated)


class TravelTracker:
    """Travel state of each followed person of one feed."""

    def __init__(
        self,
        hass: HomeAssistant,
        coordinator: GtfsCommuteCoordinator,
        persons: list[str],
    ) -> None:
        """Set up the tracker (call ``async_start`` to begin)."""
        self.hass = hass
        self.coordinator = coordinator
        self.persons = persons
        self.states: dict[str, TravelState] = {
            person: TravelState() for person in persons
        }
        # Last position of each person (for the nearest station).
        self.positions: dict[str, Position] = {}
        self._listeners: list[CALLBACK_TYPE] = []

    @callback
    def async_start(self) -> CALLBACK_TYPE:
        """Follow the people; returns the function that stops it."""
        for person in self.persons:
            position = position_of(self.hass.states.get(person))
            if position is not None:
                self._update(person, position)
        if not self.persons:
            return lambda: None
        return async_track_state_change_event(
            self.hass, self.persons, self._state_changed
        )

    @callback
    def async_add_listener(self, update: CALLBACK_TYPE) -> Callable[[], None]:
        """Call ``update`` whenever a travel state changes."""
        self._listeners.append(update)
        return lambda: self._listeners.remove(update)

    def zones(self) -> list[Zone]:
        """Return the stations and radii of the routes."""
        timetable = self.coordinator.state.timetable
        locations: dict[str, list[float]] = (
            timetable.get("locations", {}) if timetable else {}
        )
        zones = []
        for route in self.coordinator.routes:
            origin = locations.get(route.origin)
            destination = locations.get(route.destination)
            zones.append(
                Zone(
                    route=route.subentry_id,
                    origin=(origin[0], origin[1]) if origin else None,
                    destination=(destination[0], destination[1])
                    if destination
                    else None,
                    station_radius=route.station_radius,
                    approach_radius=route.approach_radius,
                    skip_nearest=frozenset(route.skip_nearest),
                )
            )
        return zones

    def nearest(self, person: str) -> str | None:
        """Return the route whose origin is the nearest to the person."""
        position = self.positions.get(person)
        return nearest_route(self.zones(), position, person) if position else None

    def trains(self, route: str) -> list[Train]:
        """Return the trains of a route around now."""
        return [
            Train(
                key=departure.key,
                route=route,
                departure=departure.expected_departure,
                arrival=departure.expected_arrival,
                cancelled=departure.cancelled,
                path=self._path(route, departure),
            )
            for departure in self.coordinator.departures_window(
                route, TRAIN_WINDOW, TRAIN_WINDOW
            )
        ]

    def _path(
        self, route: str, departure: Departure
    ) -> tuple[tuple[float, float], ...]:
        """Return a train's track from origin to destination.

        Its shape (shapes.txt) if the feed has one, otherwise the line
        through its stops.
        """
        timetable = self.coordinator.state.timetable
        if not timetable:
            return ()
        trip = timetable["trips"].get(departure.trip_id)
        if trip is None:
            return ()
        config = next(
            (r for r in self.coordinator.routes if r.subentry_id == route), None
        )
        stored = timetable["routes"].get(config.key) if config is not None else None
        shape = trip.get("shape")
        track = stored["tracks"].get(shape) if stored and shape else None
        if track:
            return tuple((point[0], point[1]) for point in track)
        locations = timetable.get("locations", {})
        path = []
        for stop in trip["stops"]:
            if not (
                departure.origin_sequence
                <= int(stop[0])
                <= departure.destination_sequence
            ):
                continue
            point = locations.get(stop[1])
            if point:
                path.append((point[0], point[1]))
        return tuple(path)

    @callback
    def _state_changed(self, event: Event[EventStateChangedData]) -> None:
        position = position_of(event.data["new_state"])
        if position is not None:
            self._update(event.data["entity_id"], position)

    @callback
    def _update(self, person: str, position: Position) -> None:
        prev = self._current(self.states[person])
        zones = self.zones()
        new = step(prev, position, zones, self.trains)
        self.states[person] = new
        if position.accuracy <= MAX_ACCURACY:
            self.positions[person] = position
        if new.state != prev.state or new.route != prev.route:
            _LOGGER.debug("%s: %s -> %s", person, prev.state, new.state)
        self._changed()

    def _current(self, state: TravelState) -> TravelState:
        """Return the state with its train's latest expected arrival.

        The train is noted on boarding; a delay that grows on the way must
        not end the ride before the train arrives.
        """
        train = state.train
        if train is None:
            return state
        departure = self.coordinator.find_departure(train.route, train.key)
        if departure is None or departure.expected_arrival == train.arrival:
            return state
        return replace(state, train=replace(train, arrival=departure.expected_arrival))

    @callback
    def async_tick(self, now: datetime | None = None) -> None:
        """Let time pass: trains arrive, approaching times out."""
        now = now or dt_util.utcnow()
        changed = False
        for person, state in self.states.items():
            prev = self._current(state)
            if prev is not state:
                self.states[person] = prev
            new = expire(prev, now, self.zones())
            if new is not prev:
                self.states[person] = new
                changed = True
        if changed:
            self._changed()
        else:
            self._hold_fast()

    @callback
    def _changed(self) -> None:
        self._hold_fast()
        for update in list(self._listeners):
            update()

    @callback
    def _hold_fast(self) -> None:
        """Keep fast refresh on while anyone travels."""
        if any(state.state != IDLE for state in self.states.values()):
            self.coordinator.async_hold_fast()
