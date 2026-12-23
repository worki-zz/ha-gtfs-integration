"""Sends the live train notifications of a feed to people's phones."""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import datetime, timedelta
import logging
import re
from typing import TYPE_CHECKING, Any

from homeassistant.core import CALLBACK_TYPE, Event, HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util, slugify

from .departures import Departure
from .notify_plan import (
    STATION,
    STOP_ACTION,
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
from .travel import APPROACHING, AT_STATION, ON_TRAIN, Train, TravelState

if TYPE_CHECKING:
    from .coordinator import GtfsCommuteCoordinator, RouteConfig

_LOGGER = logging.getLogger(__name__)

# Trains looked at before boarding.
WAIT_BEFORE = timedelta(hours=1)
WAIT_AFTER = timedelta(hours=6)
# The ride's notification ends this long after the train's expected arrival.
ARRIVED_AFTER = timedelta(minutes=2)
# After getting off, no waiting notification at that station for this long
# (unless the route is followed with the bell).
ARRIVAL_QUIET = timedelta(minutes=15)
# A follow turned off by hand ends after this long away from its route.
MUTE_AWAY = timedelta(minutes=30)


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


@dataclass(slots=True, frozen=True)
class Target:
    """What a person's notification is about."""

    route: str  # subentry id
    train: str | None  # trip_id|service_date
    phase: str | None  # WAY, STATION or TRAIN; None: a followed train (by time)
    manual: bool = False  # followed by hand (bell, Follow this train, action)


@dataclass(slots=True)
class Muted:
    """The automatic follow a person turned off by hand.

    It stays off for that route (or train) until the person boards a train,
    is at or near another route's station, or is away from it a while.
    """

    route: str
    train: str | None
    away: datetime | None = None  # no automatic situation since then

    def covers(self, auto: Target) -> bool:
        """Return whether this situation is turned off."""
        return auto.route == self.route and auto.train == self.train

    def keep(self, auto: Target | None, now: datetime) -> bool:
        """Return whether it stays off (and note the time away)."""
        if auto is None:
            if self.away is None:
                self.away = now
            return now - self.away <= MUTE_AWAY
        self.away = None
        return self.covers(auto)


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
        # person -> (route, until, train key or None): followed by hand.
        self.follows: dict[str, tuple[str, datetime, str | None]] = {}
        # Followed people who boarded: their ride is shown to the end.
        self.riding: set[str] = set()
        # person -> (station got off at, until): no waiting notification there.
        self.arrived: dict[str, tuple[str, datetime]] = {}
        # person -> the automatic (location based) follow turned off by hand,
        # as (route, train key or None); kept while that situation lasts.
        self.muted: dict[str, Muted] = {}

    @callback
    def async_start(self) -> CALLBACK_TYPE:
        """Follow travel states and departures; returns the stop function."""
        removers = [
            self.coordinator.async_add_listener(self.async_update),
            self.hass.bus.async_listen("mobile_app_notification_action", self._action),
        ]
        if self.coordinator.tracker is not None:
            removers.append(
                self.coordinator.tracker.async_add_listener(self.async_update)
            )
        shown = dict(self.coordinator.state.live_tags)
        self.async_update()
        # Shown before a restart or reload but not wanted now: cleared.
        for person, tag in shown.items():
            memory = self.memory.get(person)
            if memory is None or memory.tag != tag:
                self._send(person, [Clear(tag)])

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
        now = dt_util.utcnow()
        if until is None or until <= now:
            self.follows.pop(person, None)
            self.riding.discard(person)
            auto = self.automatic(person, now)
            if auto is not None:
                self.muted[person] = Muted(auto.route, auto.train)
        else:
            self.muted.pop(person, None)
            self.follows[person] = (route, until, train)
        # The Travel sensors show the followed train; this also runs async_update.
        self.coordinator.async_update_listeners()

    @callback
    def _action(self, event: Event) -> None:
        """Stop following when the notification's button is pressed."""
        action = str(event.data.get("action", ""))
        if not action.startswith(STOP_ACTION):
            return
        tag = action.removeprefix(STOP_ACTION)
        for person, memory in self.memory.items():
            if memory.tag == tag:
                target = self.target(person, dt_util.utcnow())
                route = target.route if target is not None else ""
                self.async_follow(person, route, None)
                return

    def following(self, person: str) -> tuple[str, str | None] | None:
        """Return the route and train a person follows, if any.

        The same decision as the notification's (``target``).
        """
        target = self.target(person, dt_util.utcnow())
        return (target.route, target.train) if target is not None else None

    def _boarded(self, person: str) -> Train | None:
        """Return the train the person is on (by location), if any."""
        tracker = self.coordinator.tracker
        travel = tracker.states.get(person) if tracker is not None else None
        if travel is None or travel.state != ON_TRAIN:
            return None
        return travel.train

    def _boarded_followed(self, person: str) -> Train | None:
        """Return the train the person boarded if that ends their follow.

        Boarding the followed train, or any train of the followed route,
        ends the follow (the ride is shown). Another train does not: the
        follow by hand is stronger.
        """
        follow = self.follows.get(person)
        train = self._boarded(person)
        if follow is None or train is None:
            return None
        route, _until, key = follow
        if (key is None and train.route == route) or key == train.key:
            return train
        return None

    def automatic(self, person: str, now: datetime) -> Target | None:
        """Return the location based follow, muted or not."""
        train = self._boarded(person)
        if train is not None:
            ridden = self._route(train.route)
            if person in self.riding or (
                person in self.persons
                and ridden is not None
                and person not in ridden.skip_ride
            ):
                return Target(train.route, train.key, TRAIN)
            return None
        tracker = self.coordinator.tracker
        travel = tracker.states.get(person) if tracker is not None else None
        if (
            person not in self.persons
            or travel is None
            or travel.state not in (APPROACHING, AT_STATION)
            or not travel.route
        ):
            return None
        route = self._station_route(person, self._route(travel.route))
        if route is None or route.origin in self._quiet(person, travel, now):
            # Just got off here: not the way back right away.
            return None
        return Target(
            route.subentry_id, None, STATION if travel.state == AT_STATION else WAY
        )

    def _station_route(
        self, person: str, route: RouteConfig | None
    ) -> RouteConfig | None:
        """Return the route whose station notification the person gets there.

        The route itself, or another one from the same station if the person
        has no station notification of this one.
        """
        if route is None or person not in route.skip_station:
            return route
        return next(
            (
                other
                for other in self.coordinator.routes
                if other.origin == route.origin and person not in other.skip_station
            ),
            None,
        )

    def _quiet(self, person: str, travel: TravelState, now: datetime) -> set[str]:
        """Return the stations the person just got off at (no waiting there).

        From reaching the destination (by location), or from the arrival of
        a ride that ended by time.
        """
        stations = set()
        got_off = self.arrived.get(person)
        if got_off is not None and now < got_off[1]:
            stations.add(got_off[0])
        if travel.arrived is not None:
            ridden, when = travel.arrived
            route = self._route(ridden)
            if route is not None and now < when + ARRIVAL_QUIET:
                stations.add(route.destination)
        return stations

    def target(self, person: str, now: datetime) -> Target | None:
        """Return what the person's notification is about, if anything.

        A follow by hand wins; boarding what it follows ends it (the ride is
        shown). Otherwise the automatic follow, unless turned off by hand.
        """
        boarded = self._boarded_followed(person)
        if boarded is not None:
            return Target(boarded.route, boarded.key, TRAIN)
        follow = self.follows.get(person)
        if follow is not None:
            route, _until, key = follow
            # A followed train: waited for until it leaves, then its ride.
            return Target(route, key, None if key else STATION, manual=True)
        auto = self.automatic(person, now)
        muted = self.muted.get(person)
        if auto is None or (muted is not None and muted.covers(auto)):
            return None
        return auto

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
        self.coordinator.set_live_tags(
            {person: memory.tag for person, memory in self.memory.items() if memory.tag}
        )

    def _route(self, route_id: str | None) -> RouteConfig | None:
        return next(
            (r for r in self.coordinator.routes if r.subentry_id == route_id), None
        )

    def _end_follow(self, person: str) -> None:
        del self.follows[person]
        # The Travel sensors drop the followed train (not re-entrant).
        self.hass.loop.call_soon(self.coordinator.async_update_listeners)

    def situation(self, person: str, now: datetime, memory: Memory) -> Situation | None:
        """Return what a person is doing, if it needs a notification."""
        muted = self.muted.get(person)
        auto = self.automatic(person, now)
        if muted is not None and not muted.keep(auto, now):
            # The route turned off by hand is over.
            del self.muted[person]
        if self._boarded_followed(person) is not None:
            # Boarded what was followed: the follow ends, the ride is shown.
            del self.follows[person]
            self.riding.add(person)
        if self._boarded(person) is None:
            self.riding.discard(person)
        target = self.target(person, now)
        boarded = self._boarded(person)
        if target is None and boarded is not None:
            # Turned off by hand: nothing shown, but the arrival still counts.
            route = self._route(boarded.route)
            if route is not None:
                self._ride(person, route, boarded.key, now)
        if target is None:
            return None
        route = self._route(target.route)
        if route is None:
            return None
        if target.phase == TRAIN:
            assert target.train is not None
            return self._ride(person, route, target.train, now)
        if target.phase is not None:
            return self._waiting(person, route, target.phase, now, memory)

        # Following one train: waited for (as at the station) until it leaves
        # the person's origin, then shown as if on board, wherever the person
        # is. A cancelled one is shown as cancelled until it would have left.
        assert target.train is not None
        departure = self.coordinator.find_departure(route.subentry_id, target.train)
        if departure is not None:
            live = self.coordinator.departure_live(departure, now)
            # The last known expected time, also while the feed is stale.
            leaves = departure.leaves(True)
            if leaves > now:
                return self._waiting(person, route, STATION, now, memory, target.train)
            if live and departure.cancelled:
                if leaves + timedelta(minutes=route.missed_buffer) > now:
                    return self._waiting(
                        person, route, STATION, now, memory, target.train
                    )
                departure = None
        ride = (
            self._ride(person, route, target.train, now)
            if departure is not None
            else None
        )
        if ride is None:
            # The followed train arrived, or is gone: following ends.
            self._end_follow(person)
            return None
        # Fast refresh while the followed train runs (not before it leaves).
        self.coordinator.async_hold_fast()
        return ride

    def _base(
        self, person: str, route: RouteConfig, phase: str, now: datetime
    ) -> Situation:
        return Situation(
            person=person.split(".", 1)[-1],
            route=route.subentry_id,
            phase=phase,
            origin=route.origin,
            destination=route.destination,
            live=self.coordinator.is_live(now),
            now=now,
            delay_threshold=route.delay_threshold,
        )

    def _waiting(
        self,
        person: str,
        route: RouteConfig,
        phase: str,
        now: datetime,
        memory: Memory,
        followed: str | None = None,
    ) -> Situation | None:
        """Before boarding: the next train (or the followed one)."""
        coordinator = self.coordinator
        departures = coordinator.departures_window(
            route.subentry_id, WAIT_BEFORE, WAIT_AFTER
        )
        buffer = timedelta(minutes=route.missed_buffer)
        feed_live = coordinator.is_live(now)

        def live(departure: Departure) -> bool:
            return feed_live and departure.realtime

        def waiting_for(departure: Departure) -> bool:
            if departure.leaves(live(departure)) + buffer < now:
                return False  # left, or missed
            if departure.cancelled and live(departure):
                # Only the followed train, or the one already shown at the
                # station.
                return departure.key == followed or (
                    phase == STATION and departure.key == memory.train
                )
            return True

        trains = sorted(
            (d for d in departures if waiting_for(d)),
            key=lambda d: (d.leaves(live(d)), d.scheduled_departure),
        )
        if not trains:
            return None
        train = next((d for d in trains if d.key == followed), trains[0])
        later = trains[trains.index(train) + 1 :]
        following = next((d for d in later if not (live(d) and d.cancelled)), None)
        train_live = live(train)
        return replace(
            self._base(person, route, phase, now),
            train=TrainView(
                key=train.key,
                line=_line(train),
                headsign=train.headsign,
                departure=dt_util.as_local(train.leaves(train_live)),
                delay=_minutes(train.delay) if train_live else 0,
                # Without a platform from the feed: the usual one.
                platform=(train.platform if feed_live else None)
                or train.usual_platform,
                platform_changed=train.platform_changed if feed_live else False,
                cancelled=train.cancelled if train_live else False,
                live=train_live,
                # Times are whole minutes: left once its minute is over.
                departed=train.leaves(train_live) + timedelta(minutes=1) <= now,
            ),
            next_departure=(
                dt_util.as_local(following.leaves(live(following)))
                if following
                else None
            ),
        )

    def _ride(
        self, person: str, route: RouteConfig, key: str, now: datetime
    ) -> Situation | None:
        """On the train (or following it): None once it arrived."""
        coordinator = self.coordinator
        departure = coordinator.find_departure(route.subentry_id, key)
        if departure is None:
            return None
        live = coordinator.departure_live(departure, now)
        index = coordinator.index
        calls = (
            index.calls(departure, coordinator.data if live else None)
            if index is not None
            else []
        )
        # The last known expected times, also while the feed is stale.
        leaves = departure.expected_departure
        arrives = departure.expected_arrival
        if now > arrives + ARRIVED_AFTER:
            # Arrived: the notification ends; no "arrived" state.
            self.arrived[person] = (route.destination, arrives + ARRIVAL_QUIET)
            return None
        # Only a stop in between: the destination is already on the first line.
        next_stop = next((name for name, time in calls[:-1] if time > now), None)
        return replace(
            self._base(person, route, TRAIN, now),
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
                live=live,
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
                person: {"route": muted.route, "train": muted.train}
                for person, muted in self.muted.items()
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
