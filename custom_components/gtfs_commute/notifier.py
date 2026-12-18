"""Sends the live train notifications of a feed to people's phones."""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import datetime, timedelta
import logging
import re
from typing import TYPE_CHECKING, Any

from homeassistant.core import CALLBACK_TYPE, HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util, slugify

from .departures import Departure
from .notify_plan import (
    STATION,
    TRAIN,
    WAY,
    Clear,
    Memory,
    Notification,
    RideView,
    Situation,
    TrainView,
    payload,
    plan,
)
from .travel import APPROACHING, AT_STATION, ON_TRAIN

if TYPE_CHECKING:
    from .coordinator import GtfsCommuteCoordinator, RouteConfig

_LOGGER = logging.getLogger(__name__)

# Realtime data older than the normal interval plus this is not live (as on
# the card).
LIVE_GRACE = timedelta(minutes=1)
# Trains looked at before boarding.
WAIT_BEFORE = timedelta(hours=1)
WAIT_AFTER = timedelta(hours=6)
# The train a person is on is looked for this far back and ahead.
RIDE_BEFORE = timedelta(hours=6)
RIDE_AFTER = timedelta(hours=1)
# The ride's notification ends this long after the train's expected arrival.
ARRIVED_AFTER = timedelta(minutes=2)
# After getting off, no waiting notification at that station for this long
# (unless the route is followed with the bell).
ARRIVAL_QUIET = timedelta(minutes=15)


@dataclass(slots=True, frozen=True)
class Phone:
    """A Companion app that can show live notifications."""

    service: str  # notify service, without the domain
    android: bool


def phones_of(hass: HomeAssistant, person: str) -> list[Phone]:
    """Return the Companion apps of a person (its mobile_app trackers)."""
    state = hass.states.get(person)
    if state is None:
        return []
    registry = er.async_get(hass)
    phones: list[Phone] = []
    for tracker in state.attributes.get("device_trackers") or []:
        entry = registry.async_get(tracker)
        if entry is None or entry.platform != "mobile_app" or not entry.config_entry_id:
            continue
        config_entry = hass.config_entries.async_get_entry(entry.config_entry_id)
        if config_entry is None:
            continue
        name = config_entry.data.get("device_name")
        if not name:
            continue
        service = f"mobile_app_{slugify(name)}"
        if not hass.services.has_service("notify", service):
            continue
        os_name = str(config_entry.data.get("os_name", ""))
        phone = Phone(service, "android" in os_name.casefold())
        if phone not in phones:
            phones.append(phone)
    return phones


def _minutes(seconds: int | None) -> int:
    return max(0, round((seconds or 0) / 60))


def _line(departure: Departure) -> str:
    """Line name; with the train's number for a line without one (MÁV "Sz")."""
    line = departure.line or departure.train
    if any(c.isdigit() for c in line):
        return line
    number = re.search(r"\d+", departure.train)
    return f"{line} {number.group()}" if number else line


def _key(departure: Departure) -> str:
    return f"{departure.trip_id}|{departure.service_date}"


class LiveNotifier:
    """Live notifications of the people of one feed."""

    def __init__(
        self,
        hass: HomeAssistant,
        coordinator: GtfsCommuteCoordinator,
        persons: list[str],
        path: str | None,
    ) -> None:
        """Set up the notifier (call ``async_start`` to begin)."""
        self.hass = hass
        self.coordinator = coordinator
        self.persons = persons
        self.path = path or None
        self.memory: dict[str, Memory] = {}
        # person -> (route, until, train key or None): followed without being
        # near the station; with a train, that train first, then the route.
        self.follows: dict[str, tuple[str, datetime, str | None]] = {}
        # Followed people who boarded: their ride is shown to the end.
        self.riding: set[str] = set()
        # person -> (station got off at, until): no waiting notification there.
        self.arrived: dict[str, tuple[str, datetime]] = {}
        # person -> the automatic (location based) follow turned off by hand,
        # as (route, train key or None); kept while that situation lasts.
        self.muted: dict[str, tuple[str, str | None]] = {}

    @callback
    def async_start(self) -> CALLBACK_TYPE:
        """Follow travel states and departures; returns the stop function."""
        removers = [self.coordinator.async_add_listener(self.async_update)]
        if self.coordinator.tracker is not None:
            removers.append(
                self.coordinator.tracker.async_add_listener(self.async_update)
            )
        self.async_update()

        def stop() -> None:
            for remove in removers:
                remove()

        return stop

    @callback
    def async_follow(
        self, person: str, route: str, until: datetime | None, train: str | None = None
    ) -> None:
        """Send live notifications of a route (or one train) until then.

        Stopping also turns off the automatic (location based) follow of the
        moment, until the person's situation changes.
        """
        if until is None or until <= dt_util.utcnow():
            self.follows.pop(person, None)
            self.riding.discard(person)
            auto = self.automatic(person, dt_util.utcnow())
            if auto is not None:
                self.muted[person] = auto
        else:
            self.muted.pop(person, None)
            self.follows[person] = (route, until, train)
        # The Travel sensors show the followed train; this also runs async_update.
        self.coordinator.async_update_listeners()

    def following(self, person: str) -> tuple[str, str | None] | None:
        """Return the route and train a person follows, if any.

        A follow started by hand wins; otherwise the automatic one (waiting at
        or approaching the station, or on board), unless turned off.
        """
        follow = self.follows.get(person)
        if follow:
            return (follow[0], follow[2])
        auto = self.automatic(person, dt_util.utcnow())
        return None if auto is None or self.muted.get(person) == auto else auto

    def automatic(self, person: str, now: datetime) -> tuple[str, str | None] | None:
        """Return the location based follow (route, train key), muted or not."""
        tracker = self.coordinator.tracker
        travel = tracker.states.get(person) if tracker is not None else None
        if travel is None:
            return None
        if travel.state == ON_TRAIN and travel.train:
            if person in self.persons or person in self.riding:
                return (travel.train.route, travel.train.key)
            return None
        if (
            person in self.persons
            and travel.state in (APPROACHING, AT_STATION)
            and travel.route
        ):
            route = self._route(travel.route)
            quiet = self.arrived.get(person)
            if route is None or (
                quiet is not None and now < quiet[1] and route.origin == quiet[0]
            ):
                # Just got off here: not the way back right away.
                return None
            return (travel.route, None)
        return None

    def is_live(self, now: datetime) -> bool:
        """Return whether the realtime data is fresh."""
        last = self.coordinator.health.rt_last_success
        return (
            last is not None
            and now - last <= self.coordinator.normal_interval + LIVE_GRACE
        )

    @callback
    def async_update(self) -> None:
        """Send what changed for each person."""
        now = dt_util.utcnow()
        for person, (_route, until, _train) in list(self.follows.items()):
            if until <= now:
                del self.follows[person]
        for person in dict.fromkeys(
            [*self.persons, *self.follows, *self.riding, *self.memory]
        ):
            memory = self.memory.setdefault(person, Memory())
            try:
                situation = self.situation(person, now, memory)
            except Exception:
                _LOGGER.exception("Live notification of %s failed", person)
                continue
            items = plan(situation, memory)
            if items:
                self._send(person, items)
            if situation is None and memory.tag is None:
                self.memory.pop(person, None)

    def _route(self, route_id: str | None) -> RouteConfig | None:
        return next(
            (r for r in self.coordinator.routes if r.subentry_id == route_id), None
        )

    def situation(self, person: str, now: datetime, memory: Memory) -> Situation | None:
        """Return what a person is doing, if it needs a notification."""
        tracker = self.coordinator.tracker
        travel = tracker.states.get(person) if tracker is not None else None
        live = self.is_live(now)
        notifying = person in self.persons
        muted = self.muted.get(person)
        if muted is not None and muted != self.automatic(person, now):
            # The situation turned off by hand is over.
            del self.muted[person]
            muted = None
        if travel is not None and travel.state == ON_TRAIN and travel.train:
            if person in self.follows:
                # A followed route ends when boarding; the ride is still shown.
                del self.follows[person]
                self.riding.add(person)
            route = self._route(travel.train.route)
            if route is None or not (notifying or person in self.riding):
                return None
            ride = self._ride(person, route, travel.train.key, now, live)
            # Turned off by hand: nothing shown (the arrival still counts).
            return None if muted == (travel.train.route, travel.train.key) else ride
        self.riding.discard(person)
        follow = self.follows.get(person)
        if follow is not None and follow[2]:
            # Following one train: waited for (as at the station) until it
            # leaves the person's origin, then shown as if on board, wherever
            # the person is.
            route = self._route(follow[0])
            if route is None:
                return None
            if self._before_departure(route, follow[2], now, live):
                return self._waiting(person, route, STATION, now, live, memory)
            ride = self._ride(person, route, follow[2], now, live)
            if ride is None:
                # The followed train arrived: following ends.
                del self.follows[person]
                # The Travel sensors drop the followed train (not re-entrant).
                self.hass.loop.call_soon(self.coordinator.async_update_listeners)
            return ride
        if (
            notifying
            and travel is not None
            and travel.state in (APPROACHING, AT_STATION)
            and travel.route
            and muted != (travel.route, None)
        ):
            route = self._route(travel.route)
            phase = STATION if travel.state == AT_STATION else WAY
            quiet = self.arrived.get(person)
            if (
                route is not None
                and quiet is not None
                and now < quiet[1]
                and route.origin == quiet[0]
            ):
                # Just got off here: not the way back right away.
                return None
        elif person in self.follows:
            # Followed with the bell: as if waiting at the station.
            route = self._route(self.follows[person][0])
            phase = STATION
        else:
            return None
        if route is None:
            return None
        return self._waiting(person, route, phase, now, live, memory)

    def _before_departure(
        self, route: RouteConfig, key: str, now: datetime, live: bool
    ) -> bool:
        """Return whether a train has not left the route's origin yet."""
        departure = next(
            (
                d
                for d in self.coordinator.departures_window(
                    route.subentry_id, RIDE_BEFORE, RIDE_AFTER
                )
                if _key(d) == key
            ),
            None,
        )
        if departure is None:
            return False
        leaves = (
            departure.expected_departure
            if live and not departure.cancelled
            else departure.scheduled_departure
        )
        return leaves > now

    def _base(
        self, person: str, route: RouteConfig, phase: str, now: datetime, live: bool
    ) -> Situation:
        return Situation(
            person=person.split(".", 1)[-1],
            route=route.subentry_id,
            phase=phase,
            origin=route.origin,
            destination=route.destination,
            live=live,
            now=now,
            delay_threshold=route.delay_threshold,
        )

    def _waiting(
        self,
        person: str,
        route: RouteConfig,
        phase: str,
        now: datetime,
        live: bool,
        memory: Memory,
    ) -> Situation | None:
        departures = self.coordinator.departures_window(
            route.subentry_id, WAIT_BEFORE, WAIT_AFTER
        )
        buffer = timedelta(minutes=route.missed_buffer)

        def leaves(departure: Departure) -> datetime:
            if departure.cancelled or not live:
                return departure.scheduled_departure
            return departure.expected_departure

        def waiting_for(departure: Departure) -> bool:
            if leaves(departure) + buffer < now:
                return False  # left, or missed
            if departure.cancelled and live:
                # Only the train already shown, and only at the station.
                return phase == STATION and _key(departure) == memory.train
            return True

        trains = sorted(
            (d for d in departures if waiting_for(d)),
            key=lambda d: (leaves(d), d.scheduled_departure),
        )
        if not trains:
            return None
        train = trains[0]
        follow = self.follows.get(person)
        if follow is not None and follow[0] == route.subentry_id and follow[2]:
            # Following one train: that one while it can still be caught.
            train = next((d for d in trains if _key(d) == follow[2]), train)
        later = trains[trains.index(train) + 1 :]
        following = next((d for d in later if not (live and d.cancelled)), None)
        return replace(
            self._base(person, route, phase, now, live),
            train=TrainView(
                key=_key(train),
                line=_line(train),
                headsign=train.headsign,
                departure=dt_util.as_local(leaves(train)),
                delay=_minutes(train.delay) if live else 0,
                platform=train.platform if live else None,
                platform_changed=train.platform_changed if live else False,
                cancelled=train.cancelled if live else False,
            ),
            next_departure=(dt_util.as_local(leaves(following)) if following else None),
        )

    def _ride(
        self, person: str, route: RouteConfig, key: str, now: datetime, live: bool
    ) -> Situation | None:
        departure = next(
            (
                d
                for d in self.coordinator.departures_window(
                    route.subentry_id, RIDE_BEFORE, RIDE_AFTER
                )
                if _key(d) == key
            ),
            None,
        )
        if departure is None:
            return None
        index = self.coordinator.index
        calls = (
            index.calls(departure, self.coordinator.data if live else None)
            if index is not None
            else []
        )
        leaves = departure.expected_departure if live else departure.scheduled_departure
        arrives = departure.expected_arrival if live else departure.scheduled_arrival
        if now > arrives + ARRIVED_AFTER:
            # Arrived: the notification ends; no "arrived" state.
            self.arrived[person] = (route.destination, arrives + ARRIVAL_QUIET)
            return None
        # Only a stop in between: the destination is already on the first line.
        next_stop = next((name for name, time in calls[:-1] if time > now), None)
        return replace(
            self._base(person, route, TRAIN, now, live),
            ride=RideView(
                key=key,
                line=_line(departure),
                arrival=dt_util.as_local(arrives),
                delay=_minutes(departure.arrival_delay) if live else 0,
                next_stop=next_stop,
                progress=int((now - leaves).total_seconds() // 60),
                progress_max=int((arrives - leaves).total_seconds() // 60),
                stops=tuple(
                    int((time - leaves).total_seconds() // 60)
                    for _name, time in calls[:-1]
                ),
            ),
        )

    @callback
    def _send(self, person: str, items: list[Notification | Clear]) -> None:
        phones = phones_of(self.hass, person)
        if not phones:
            _LOGGER.debug("%s has no Companion app for live notifications", person)
            return
        for item in items:
            for phone in phones:
                self.coordinator.config_entry.async_create_background_task(
                    self.hass,
                    self._call(phone, payload(item, phone.android, self.path)),
                    f"gtfs_commute live notification {phone.service}",
                )

    async def _call(self, phone: Phone, data: dict[str, Any]) -> None:
        try:
            await self.hass.services.async_call(
                "notify", phone.service, data, blocking=True
            )
        except HomeAssistantError as err:
            _LOGGER.warning("Live notification to %s failed: %s", phone.service, err)

    def diagnostics(self) -> dict[str, Any]:
        """Return the state of the notifications (no device names)."""
        return {
            "persons": self.persons,
            "path": bool(self.path),
            "follows": {
                person: {"route": route, "until": until.isoformat(), "train": train}
                for person, (route, until, train) in self.follows.items()
            },
            "muted": {
                person: {"route": route, "train": train}
                for person, (route, train) in self.muted.items()
            },
            "items": {
                person: {"tag": memory.tag, "phase": memory.phase}
                for person, memory in self.memory.items()
            },
            "phones": {
                person: [
                    "android" if phone.android else "ios"
                    for phone in phones_of(self.hass, person)
                ]
                for person in dict.fromkeys([*self.persons, *self.follows])
            },
        }
