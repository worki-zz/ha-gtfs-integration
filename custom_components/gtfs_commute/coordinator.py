"""Runtime of a feed: static timetable, realtime refresh and departures."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta
from email.utils import parsedate_to_datetime
import logging
from pathlib import Path
from typing import TYPE_CHECKING, Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import CALLBACK_TYPE, HomeAssistant, callback
from homeassistant.helpers.event import async_track_point_in_utc_time
from homeassistant.helpers.storage import Store
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator
from homeassistant.util import dt as dt_util

from .client import FeedClient, FeedHttpError
from .const import (
    CONF_APPROACH_RADIUS,
    CONF_DELAY_THRESHOLD,
    CONF_DEPARTURES,
    CONF_DESTINATION,
    CONF_FAST_DURATION,
    CONF_FAST_INTERVAL,
    CONF_MISSED_BUFFER,
    CONF_NORMAL_INTERVAL,
    CONF_ORIGIN,
    CONF_PAUSE_ENTITIES,
    CONF_PAUSE_ZONES,
    CONF_PERSON_SETTINGS,
    CONF_SKIP_NEAREST,
    CONF_SKIP_RIDE,
    CONF_SKIP_STATION,
    CONF_STATION_RADIUS,
    DATA_FOLDER,
    DEFAULT_APPROACH_RADIUS,
    DEFAULT_DELAY_THRESHOLD,
    DEFAULT_DEPARTURES,
    DEFAULT_FAST_DURATION,
    DEFAULT_FAST_INTERVAL,
    DEFAULT_MISSED_BUFFER,
    DEFAULT_NORMAL_INTERVAL,
    DEFAULT_STATION_RADIUS,
    DOMAIN,
    LOOKAHEAD,
    MIN_FAST_INTERVAL,
    PLATFORM_LOG_SIZE,
    RT_STALE_AFTER,
    STORAGE_VERSION,
    SUBENTRY_ROUTE,
    TRAVEL_FAST_HOLD,
)
from .departures import Departure, TimetableIndex
from .history import (
    AVERAGE_AFTER,
    AVERAGE_BEFORE,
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
from .realtime import RealtimeFeed, RealtimeFeedError, parse_trip_updates

if TYPE_CHECKING:
    from .notifier import LiveNotifier
    from .tracker import TravelTracker
from .static import (
    TIMETABLE_FORMAT,
    StaticFeedError,
    Timetable,
    extract_timetable,
    route_key,
)

_LOGGER = logging.getLogger(__name__)


# A train is looked up this far before and after now.
FIND_WINDOW = timedelta(hours=12)
# Realtime data older than the normal interval plus this is not live.
LIVE_GRACE = timedelta(minutes=1)

STATIC_TIMEOUT = 180


@dataclass(slots=True)
class FeedHealth:
    """What the feed status sensors show."""

    rt_last_success: datetime | None = None
    rt_last_attempt: datetime | None = None
    rt_last_error: str | None = None
    rt_failures: int = 0
    rt_feed_time: datetime | None = None
    static_last_check: datetime | None = None
    static_last_error: str | None = None
    static_busy: bool = False

    def rt_status(self, now: datetime) -> str:
        """Return ok, stale, error or waiting."""
        if self.rt_last_success is None:
            return "error" if self.rt_failures else "waiting"
        if now - self.rt_last_success > RT_STALE_AFTER:
            return "stale"
        if self.rt_failures:
            return "error"
        return "ok"


@dataclass(slots=True)
class RouteConfig:
    """A configured route."""

    subentry_id: str
    origin: str
    destination: str
    count: int = DEFAULT_DEPARTURES
    station_radius: int = DEFAULT_STATION_RADIUS
    approach_radius: int = DEFAULT_APPROACH_RADIUS
    delay_threshold: int = DEFAULT_DELAY_THRESHOLD
    missed_buffer: int = DEFAULT_MISSED_BUFFER
    # People for whom the route is not picked as the nearest while idle.
    skip_nearest: tuple[str, ...] = ()
    # People who get no station (approaching, waiting) or ride notification.
    skip_station: tuple[str, ...] = ()
    skip_ride: tuple[str, ...] = ()

    @property
    def key(self) -> str:
        """Return the route's key in the timetable."""
        return route_key(self.origin, self.destination)


@dataclass(slots=True, frozen=True)
class PersonSettings:
    """Settings of one tracked person (feed options)."""

    # The automatic follow pauses while any of these is on ...
    pause_entities: tuple[str, ...] = ()
    # ... or while the person is in one of these zones.
    pause_zones: tuple[str, ...] = ()


@dataclass(slots=True)
class StoredState:
    """What is kept between restarts."""

    last_modified: str | None = None
    downloads: list[str] = field(default_factory=list)
    routes: list[list[str]] = field(default_factory=list)
    timetable: Timetable | None = None
    last_update: str | None = None
    platform_log: list[dict[str, Any]] = field(default_factory=list)
    fast_until: str | None = None
    # person -> tag of the live notification on their phones.
    live_tags: dict[str, str] = field(default_factory=dict)


def _left_out(entry: ConfigEntry, route: str, key: str) -> tuple[str, ...]:
    """Return the people whose settings leave a route out of a list."""
    return tuple(
        person
        for person, settings in entry.options.get(CONF_PERSON_SETTINGS, {}).items()
        if route in settings.get(key, ())
    )


class GtfsCommuteCoordinator(DataUpdateCoordinator[RealtimeFeed | None]):
    """Refreshes the realtime feed and keeps the timetable and departures.

    A failed refresh keeps the last good feed, so the departures keep their
    last known delays instead of becoming unavailable.
    """

    config_entry: ConfigEntry

    def __init__(
        self, hass: HomeAssistant, entry: ConfigEntry, client: FeedClient
    ) -> None:
        """Set up the coordinator."""
        options = entry.options
        self.normal_interval = timedelta(
            minutes=options.get(CONF_NORMAL_INTERVAL, DEFAULT_NORMAL_INTERVAL)
        )
        self.fast_interval = timedelta(
            seconds=max(
                options.get(CONF_FAST_INTERVAL, DEFAULT_FAST_INTERVAL),
                MIN_FAST_INTERVAL,
            )
        )
        self.fast_duration = timedelta(
            minutes=options.get(CONF_FAST_DURATION, DEFAULT_FAST_DURATION)
        )
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=f"{DOMAIN} {entry.title}",
            update_interval=self.normal_interval,
            always_update=True,
        )
        self.fast_until: datetime | None = None
        self._fast_timer: CALLBACK_TYPE | None = None
        self.client = client
        self.health = FeedHealth()
        self.state = StoredState()
        self.index: TimetableIndex | None = None
        self.departures: dict[str, list[Departure]] = {}
        self.routes = [
            RouteConfig(
                subentry_id=subentry.subentry_id,
                origin=subentry.data[CONF_ORIGIN],
                destination=subentry.data[CONF_DESTINATION],
                count=subentry.data.get(CONF_DEPARTURES, DEFAULT_DEPARTURES),
                station_radius=subentry.data.get(
                    CONF_STATION_RADIUS, DEFAULT_STATION_RADIUS
                ),
                approach_radius=subentry.data.get(
                    CONF_APPROACH_RADIUS, DEFAULT_APPROACH_RADIUS
                ),
                delay_threshold=subentry.data.get(
                    CONF_DELAY_THRESHOLD, DEFAULT_DELAY_THRESHOLD
                ),
                missed_buffer=subentry.data.get(
                    CONF_MISSED_BUFFER, DEFAULT_MISSED_BUFFER
                ),
                skip_nearest=_left_out(entry, subentry.subentry_id, CONF_SKIP_NEAREST),
                skip_station=_left_out(entry, subentry.subentry_id, CONF_SKIP_STATION),
                skip_ride=_left_out(entry, subentry.subentry_id, CONF_SKIP_RIDE),
            )
            for subentry in entry.subentries.values()
            if subentry.subentry_type == SUBENTRY_ROUTE
        ]
        self.person_settings: dict[str, PersonSettings] = {
            person: PersonSettings(
                pause_entities=tuple(settings.get(CONF_PAUSE_ENTITIES, ())),
                pause_zones=tuple(settings.get(CONF_PAUSE_ZONES, ())),
            )
            for person, settings in entry.options.get(CONF_PERSON_SETTINGS, {}).items()
        }
        self._store: Store[dict[str, Any]] = Store(
            hass, STORAGE_VERSION, f"{DOMAIN}.{entry.entry_id}"
        )
        self._zip_path = Path(hass.config.path(DATA_FOLDER, f"{entry.entry_id}.zip"))
        self._platform_seen: dict[str, dict[str, Any]] = {}
        # Realtime history of departures and platform statistics, stored
        # apart from the timetable because they change with every refresh.
        self._history_store: Store[dict[str, Any]] = Store(
            hass, STORAGE_VERSION, f"{DOMAIN}.{entry.entry_id}.history"
        )
        self.history: History = {}
        self.platform_stats: PlatformStats = {}
        # Route -> (median delay in minutes, trains counted), if enough data.
        self.averages: dict[str, tuple[int, int] | None] = {}
        self.tracker: TravelTracker | None = None
        self.notifier: LiveNotifier | None = None

    # --- storage -----------------------------------------------------------

    async def async_load(self) -> None:
        """Load the stored state."""
        data = await self._store.async_load() or {}
        self.state = StoredState(
            last_modified=data.get("last_modified"),
            downloads=list(data.get("downloads", [])),
            routes=list(data.get("routes", [])),
            timetable=data.get("timetable"),
            last_update=data.get("last_update"),
            platform_log=list(data.get("platform_log", [])),
            fast_until=data.get("fast_until"),
            live_tags=dict(data.get("live_tags", {})),
        )
        for item in self.state.platform_log:
            self._platform_seen[item["key"]] = item
        stored = await self._history_store.async_load() or {}
        self.history = dict(stored.get("departures", {}))
        self.platform_stats = dict(stored.get("platforms", {}))
        timetable = self.state.timetable
        if timetable is not None and timetable.get("format") == TIMETABLE_FORMAT:
            self.index = TimetableIndex(timetable)

    def _data_to_store(self) -> dict[str, Any]:
        return {
            "last_modified": self.state.last_modified,
            "downloads": self.state.downloads,
            "routes": self.state.routes,
            "timetable": self.state.timetable,
            "last_update": self.state.last_update,
            "platform_log": self.state.platform_log,
            "fast_until": self.state.fast_until,
            "live_tags": self.state.live_tags,
        }

    def _save_history(self) -> None:
        self._history_store.async_delay_save(
            lambda: {"departures": self.history, "platforms": self.platform_stats},
            120,
        )

    def set_live_tags(self, tags: dict[str, str]) -> None:
        """Remember the live notifications shown (to clear after a restart)."""
        if tags != self.state.live_tags:
            self.state.live_tags = tags
            self._save(delay=10)

    def _save(self, delay: float = 0) -> None:
        if delay:
            self._store.async_delay_save(self._data_to_store, delay)
        else:
            self.hass.async_create_task(self._store.async_save(self._data_to_store()))

    # --- fast mode ---------------------------------------------------------

    async def async_restore_fast(self) -> None:
        """Continue a fast mode that was on before a restart or reload."""
        until = dt_util.parse_datetime(self.state.fast_until or "")
        if until is not None and until > dt_util.utcnow():
            self._set_fast(until)

    async def async_start_fast(
        self, duration: timedelta | None = None, extend: bool = False
    ) -> None:
        """Refresh now, then often until ``duration`` (default: the option).

        With ``extend`` a fast mode that is already on is only lengthened,
        never shortened, and no extra download is made for it.
        """
        until = dt_util.utcnow() + (duration or self.fast_duration)
        if extend and self.fast_until is not None:
            if until > self.fast_until:
                self._set_fast(until)
                self.state.fast_until = until.isoformat()
                self._save()
            return
        self._set_fast(until)
        self.state.fast_until = until.isoformat()
        self._save()
        await self.async_refresh()

    @callback
    def async_stop_fast(self) -> None:
        """Go back to the normal interval."""
        self._cancel_fast_timer()
        self.fast_until = None
        self.state.fast_until = None
        self.update_interval = self.normal_interval
        self._save()
        self._schedule_refresh()
        self.async_update_listeners()

    def _set_fast(self, until: datetime) -> None:
        self._cancel_fast_timer()
        self.fast_until = until
        self.update_interval = self.fast_interval

        @callback
        def _end(_now: datetime) -> None:
            self._fast_timer = None
            self.async_stop_fast()

        self._fast_timer = async_track_point_in_utc_time(self.hass, _end, until)
        self._schedule_refresh()
        self.async_update_listeners()

    def _cancel_fast_timer(self) -> None:
        if self._fast_timer is not None:
            self._fast_timer()
            self._fast_timer = None

    async def async_shutdown(self) -> None:
        """Stop the fast mode timer with the coordinator."""
        self._cancel_fast_timer()
        await super().async_shutdown()

    # --- static timetable --------------------------------------------------

    def _route_signature(self) -> list[list[str]]:
        return sorted([route.origin, route.destination] for route in self.routes)

    def downloads_last_hour(self, now: datetime) -> int:
        """Return how many ZIP downloads happened in the last hour."""
        hour_ago = now - timedelta(hours=1)
        return sum(
            1
            for stamp in self.state.downloads
            if (parsed := dt_util.parse_datetime(stamp)) and parsed > hour_ago
        )

    async def async_ensure_timetable(self) -> None:
        """Make sure there is a timetable for the configured routes.

        Downloads the ZIP only if there is none; otherwise extracts the routes
        again from the local ZIP when they changed.
        """
        if not await self.hass.async_add_executor_job(self._zip_path.exists):
            await self.async_check_static(force=True)
            return
        timetable = self.state.timetable
        if (
            timetable is None
            or timetable.get("format") != TIMETABLE_FORMAT
            or self.state.routes != self._route_signature()
        ):
            await self._async_extract()

    async def async_check_static(self, force: bool = False) -> None:
        """Download the ZIP if the provider published a new one."""
        if self.health.static_busy:
            return
        self.health.static_busy = True
        try:
            await self._async_check_static(force)
        finally:
            self.health.static_busy = False
            self.async_update_listeners()

    async def _async_check_static(self, force: bool) -> None:
        provider = self.client.provider
        now = dt_util.utcnow()
        self.health.static_last_check = now
        new_modified: str | None = None
        if provider.last_modified_url is not None:
            try:
                response = await self.client.fetch(provider.last_modified_url)
            except FeedHttpError as err:
                self._static_error(f"Last-modified check failed: {err}")
                return
            new_modified = response.body.decode("utf-8", "replace").strip()
            if _http_date(new_modified) is None:
                self._static_error(f"Unexpected last-modified answer: {new_modified!r}")
                return
            if not force and new_modified == self.state.last_modified:
                self.health.static_last_error = None
                return
        elif not force:
            return

        if self.downloads_last_hour(now) >= provider.max_static_downloads_per_hour:
            self._static_error("ZIP download skipped: hourly limit reached")
            return
        self.state.downloads = [
            stamp
            for stamp in self.state.downloads
            if (parsed := dt_util.parse_datetime(stamp))
            and parsed > now - timedelta(hours=1)
        ] + [now.isoformat()]
        self._save()
        try:
            response = await self.client.fetch(provider.static_url, STATIC_TIMEOUT)
        except FeedHttpError as err:
            self._static_error(f"ZIP download failed: {err}")
            return
        if response.body[:2] != b"PK":
            self._static_error("The download is not a ZIP file")
            return
        await self.hass.async_add_executor_job(self._write_zip, response.body)
        self.state.last_modified = new_modified
        if await self._async_extract():
            _LOGGER.info(
                "New timetable of %s (%s)", self.config_entry.title, new_modified
            )

    def _write_zip(self, body: bytes) -> None:
        self._zip_path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self._zip_path.with_suffix(".tmp")
        temporary.write_bytes(body)
        temporary.replace(self._zip_path)

    async def _async_extract(self) -> bool:
        routes = [(route.origin, route.destination) for route in self.routes]
        try:
            timetable = await self.hass.async_add_executor_job(self._extract, routes)
        except (OSError, StaticFeedError) as err:
            self._static_error(f"Timetable extraction failed: {err}")
            return False
        self.state.timetable = timetable
        self.state.routes = self._route_signature()
        self.state.last_update = dt_util.utcnow().isoformat()
        self.index = TimetableIndex(timetable)
        self.health.static_last_error = None
        self._save()
        self.async_refresh_departures()
        return True

    def _extract(self, routes: list[tuple[str, str]]) -> Timetable:
        return extract_timetable(self._zip_path.read_bytes(), routes)

    def _static_error(self, message: str) -> None:
        _LOGGER.warning("%s: %s", self.config_entry.title, message)
        self.health.static_last_error = message

    @property
    def timetable_published(self) -> datetime | None:
        """Return when the provider published the current ZIP."""
        return _http_date(self.state.last_modified)

    # --- realtime ----------------------------------------------------------

    async def _async_update_data(self) -> RealtimeFeed | None:
        now = dt_util.utcnow()
        self.health.rt_last_attempt = now
        feed = self.data
        try:
            response = await self.client.fetch(self.client.provider.trip_updates_url)
            feed = await self.hass.async_add_executor_job(
                parse_trip_updates, response.body
            )
        except (FeedHttpError, RealtimeFeedError) as err:
            self.health.rt_failures += 1
            self.health.rt_last_error = str(err)
            if self.health.rt_failures == 1:
                _LOGGER.warning(
                    "%s realtime update failed: %s", self.config_entry.title, err
                )
        else:
            if self.health.rt_failures:
                _LOGGER.info("%s realtime update works again", self.config_entry.title)
            self.health.rt_failures = 0
            self.health.rt_last_error = None
            self.health.rt_last_success = now
            self.health.rt_feed_time = (
                dt_util.utc_from_timestamp(feed.timestamp) if feed.timestamp else None
            )
        self._compute_departures(feed)
        return feed

    @callback
    def async_refresh_departures(self) -> None:
        """Recompute the departures (time passed or timetable changed)."""
        self._compute_departures(self.data)
        self.async_update_listeners()

    def _compute_departures(self, feed: RealtimeFeed | None) -> None:
        if self.index is None:
            self.departures = {}
            return
        now = dt_util.utcnow()
        index = self.index
        changed = False
        for route in self.routes:
            recent = index.departures(
                route.key, now, feed, None, AVERAGE_AFTER, AVERAGE_BEFORE
            )
            changed |= record(self.history, recent, route.origin)
            changed |= record_platforms(
                self.platform_stats, recent, route.origin, index.tz
            )
            self.averages[route.subentry_id] = average_delay(
                overlay(self.history, recent, route.origin, now), now
            )
        changed |= prune(self.history, now)
        changed |= prune_platforms(self.platform_stats, now.astimezone(index.tz).date())
        if changed:
            self._save_history()
        self.departures = {
            route.subentry_id: self._decorate(
                route,
                index.departures(route.key, now, feed, route.count, LOOKAHEAD),
                now,
            )
            for route in self.routes
        }
        self._log_platforms(now)

    def departures_window(
        self, subentry_id: str, before: timedelta, after: timedelta
    ) -> list[Departure]:
        """Return every departure of a route from ``before`` ago to ``after``."""
        route = next((r for r in self.routes if r.subentry_id == subentry_id), None)
        if route is None or self.index is None:
            return []
        now = dt_util.utcnow()
        departures = self.index.departures(
            route.key, now, self.data, None, after, before
        )
        return self._decorate(route, departures, now)

    def is_live(self, now: datetime | None = None) -> bool:
        """Return whether the realtime data is fresh (as on the card)."""
        last = self.health.rt_last_success
        now = now or dt_util.utcnow()
        return last is not None and now - last <= self.normal_interval + LIVE_GRACE

    def departure_live(self, departure: Departure, now: datetime | None = None) -> bool:
        """Return whether a train has live data.

        The feed is fresh and it says something about the train: it started,
        has a delay or is cancelled (``Departure.realtime``).
        """
        return departure.realtime and self.is_live(now)

    def find_departure(self, subentry_id: str, key: str) -> Departure | None:
        """Return a train of a route by its key (trip_id|date), around now.

        Every part that follows one train looks it up here, so each finds
        the same trains.
        """
        return next(
            (
                d
                for d in self.departures_window(subentry_id, FIND_WINDOW, FIND_WINDOW)
                if d.key == key
            ),
            None,
        )

    @callback
    def async_hold_fast(self) -> None:
        """Keep fast refresh on a while longer (someone travels or follows)."""
        until = self.fast_until
        if until is not None and until - dt_util.utcnow() > TRAVEL_FAST_HOLD / 2:
            return
        self.config_entry.async_create_background_task(
            self.hass,
            self.async_start_fast(TRAVEL_FAST_HOLD, extend=True),
            "gtfs_commute hold fast refresh",
        )

    def _decorate(
        self, route: RouteConfig, departures: list[Departure], now: datetime
    ) -> list[Departure]:
        """Add the history, the usual platform and platform changes."""
        assert self.index is not None
        departures = overlay(self.history, departures, route.origin, now)
        for departure in departures:
            departure.usual_platform = usual_platform(
                self.platform_stats, departure, route.origin, self.index.tz
            )
        self._mark_platform_changes(route, departures)
        return departures

    def _mark_platform_changes(
        self, route: RouteConfig, departures: list[Departure]
    ) -> None:
        """Flag the departures whose platform changed.

        Changed after it was first given, or differs from the platform the
        train leaves from on (almost) every day.
        """
        for departure in departures:
            item = self._platform_seen.get(
                f"{departure.trip_id}|{departure.service_date}|{route.origin}"
            )
            departure.platform_changed = bool(
                departure.platform
                and (
                    (
                        item
                        and item.get("platform_changed_from")
                        and item["platform"] == departure.platform
                    )
                    or (
                        departure.usual_platform
                        and departure.usual_platform != departure.platform
                    )
                )
            )

    def _log_platforms(self, now: datetime) -> None:
        """Note when a departure first got realtime data and a platform."""
        changed = False
        for route in self.routes:
            for departure in self.departures.get(route.subentry_id, []):
                if departure.platform_stop_id is None:
                    continue
                key = f"{departure.trip_id}|{departure.service_date}|{route.origin}"
                item = self._platform_seen.get(key)
                minutes_before = round(
                    (departure.scheduled_departure - now).total_seconds() / 60
                )
                if item is None:
                    item = {
                        "key": key,
                        "station": route.origin,
                        "train": departure.train,
                        "scheduled_departure": (
                            departure.scheduled_departure.isoformat()
                        ),
                        "first_update": now.isoformat(),
                        "first_update_minutes_before": minutes_before,
                        "platform": departure.platform,
                        "stop_id": departure.platform_stop_id,
                        "platform_minutes_before": (
                            minutes_before if departure.platform else None
                        ),
                    }
                    self._platform_seen[key] = item
                    self.state.platform_log.append(item)
                    changed = True
                elif departure.platform and item["platform"] != departure.platform:
                    if item["platform"] is None:
                        item["platform_minutes_before"] = minutes_before
                    else:
                        item["platform_changed_from"] = item["platform"]
                    item["platform"] = departure.platform
                    item["stop_id"] = departure.platform_stop_id
                    changed = True
        if changed:
            overflow = len(self.state.platform_log) - PLATFORM_LOG_SIZE
            for item in self.state.platform_log[: max(overflow, 0)]:
                self._platform_seen.pop(item["key"], None)
            if overflow > 0:
                del self.state.platform_log[:overflow]
            self._save(delay=60)


def _http_date(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        parsed = parsedate_to_datetime(value)
    except TypeError, ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=dt_util.UTC)


type GtfsCommuteConfigEntry = ConfigEntry[GtfsCommuteCoordinator]
