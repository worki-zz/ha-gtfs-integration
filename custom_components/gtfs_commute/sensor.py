"""Sensors: next departure of each route, and the status of the feed."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity
from homeassistant.config_entries import ConfigSubentry
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity
from homeassistant.util import dt as dt_util

from .const import CONF_DESTINATION, CONF_ORIGIN, DOMAIN, NAME, SUBENTRY_ROUTE
from .coordinator import GtfsCommuteConfigEntry, GtfsCommuteCoordinator
from .static import route_key
from .travel import STATES

RT_STATUSES = ["ok", "stale", "error", "waiting"]


async def async_setup_entry(
    hass: HomeAssistant,
    entry: GtfsCommuteConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add the sensors of a feed and of its routes."""
    coordinator = entry.runtime_data
    async_add_entities(
        [
            RealtimeStatusSensor(coordinator),
            RealtimeUpdatedSensor(coordinator),
            TimetableSensor(coordinator),
        ]
    )
    if coordinator.tracker is not None:
        async_add_entities(
            [
                TravelSensor(coordinator, person)
                for person in coordinator.tracker.persons
            ]
        )
    for subentry in entry.subentries.values():
        if subentry.subentry_type == SUBENTRY_ROUTE:
            async_add_entities(
                [NextDepartureSensor(coordinator, subentry)],
                config_subentry_id=subentry.subentry_id,
            )


class _Base(CoordinatorEntity[GtfsCommuteCoordinator], SensorEntity):
    _attr_has_entity_name = True

    @property
    def available(self) -> bool:
        # A failed realtime refresh keeps the last data; never unavailable.
        return True


class _FeedSensor(_Base):
    _attr_entity_category: EntityCategory | None = EntityCategory.DIAGNOSTIC

    def __init__(self, coordinator: GtfsCommuteCoordinator, key: str) -> None:
        super().__init__(coordinator)
        entry = coordinator.config_entry
        self._attr_translation_key = key
        self._attr_unique_id = f"{entry.entry_id}_{key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            name=entry.title,
            manufacturer=NAME,
            model=coordinator.client.provider.name,
            entry_type=DeviceEntryType.SERVICE,
        )


class RealtimeStatusSensor(_FeedSensor):
    """Whether the realtime feed works: ok, stale, error or waiting."""

    _attr_device_class = SensorDeviceClass.ENUM
    _attr_options = RT_STATUSES

    def __init__(self, coordinator: GtfsCommuteCoordinator) -> None:
        """Set up the sensor."""
        super().__init__(coordinator, "realtime_status")
        self._attr_entity_category = None

    @property
    def native_value(self) -> str:
        """Return the status."""
        return self.coordinator.health.rt_status(dt_util.utcnow())

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return the last error and attempt."""
        health = self.coordinator.health
        return {
            "last_error": health.rt_last_error,
            "failures_in_a_row": health.rt_failures,
            "last_attempt": _iso(health.rt_last_attempt),
            "feed_time": _iso(health.rt_feed_time),
        }


class RealtimeUpdatedSensor(_FeedSensor):
    """When realtime data last arrived."""

    _attr_device_class = SensorDeviceClass.TIMESTAMP

    def __init__(self, coordinator: GtfsCommuteCoordinator) -> None:
        """Set up the sensor."""
        super().__init__(coordinator, "realtime_updated")

    @property
    def native_value(self) -> datetime | None:
        """Return the time of the last successful refresh."""
        return self.coordinator.health.rt_last_success


class TimetableSensor(_FeedSensor):
    """When the provider published the timetable in use."""

    _attr_device_class = SensorDeviceClass.TIMESTAMP

    def __init__(self, coordinator: GtfsCommuteCoordinator) -> None:
        """Set up the sensor."""
        super().__init__(coordinator, "timetable")

    @property
    def native_value(self) -> datetime | None:
        """Return the publication time of the timetable."""
        return self.coordinator.timetable_published

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return the timetable's details and the last check."""
        coordinator = self.coordinator
        timetable: dict[str, Any] = dict(coordinator.state.timetable or {})
        return {
            "feed_version": timetable.get("feed_version"),
            "valid_until": timetable.get("feed_end_date"),
            "extracted": coordinator.state.last_update,
            "last_check": _iso(coordinator.health.static_last_check),
            "last_error": coordinator.health.static_last_error,
            "updating": coordinator.health.static_busy,
            "downloads_last_hour": coordinator.downloads_last_hour(dt_util.utcnow()),
        }


class NextDepartureSensor(_Base):
    """Next departure of a route, with the following ones as an attribute."""

    _attr_device_class = SensorDeviceClass.TIMESTAMP
    _attr_translation_key = "next_departure"
    _unrecorded_attributes = frozenset(
        {
            "departures",
            "realtime_status",
            "realtime_updated",
            "fast_refresh_until",
            "normal_interval",
            "average_delay_trains",
        }
    )

    def __init__(
        self, coordinator: GtfsCommuteCoordinator, subentry: ConfigSubentry
    ) -> None:
        """Set up the sensor of a route."""
        super().__init__(coordinator)
        entry = coordinator.config_entry
        self._subentry_id = subentry.subentry_id
        self._origin: str = subentry.data[CONF_ORIGIN]
        self._destination: str = subentry.data[CONF_DESTINATION]
        self._attr_unique_id = f"{entry.entry_id}_{subentry.subentry_id}_next_departure"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, subentry.subentry_id)},
            name=subentry.title,
            manufacturer=NAME,
            model=coordinator.client.provider.name,
            entry_type=DeviceEntryType.SERVICE,
        )

    @property
    def native_value(self) -> datetime | None:
        """Return the expected time of the next train that runs."""
        for departure in self.coordinator.departures.get(self._subentry_id, []):
            if not departure.cancelled:
                return departure.expected_departure
        return None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return the route and its next departures."""
        coordinator = self.coordinator
        health = coordinator.health
        attributes: dict[str, Any] = {
            "origin": self._origin,
            "destination": self._destination,
            "departures": [
                departure.as_attribute()
                for departure in coordinator.departures.get(self._subentry_id, [])
            ],
            # For the card: the state of the feed this route belongs to.
            "realtime_status": health.rt_status(dt_util.utcnow()),
            "realtime_updated": _iso(health.rt_last_success),
            "fast_refresh_until": _iso(coordinator.fast_until),
            "normal_interval": round(coordinator.normal_interval.total_seconds() / 60),
        }
        # Median delay of the route's trains around now (last hour, next 30 min).
        average = coordinator.averages.get(self._subentry_id)
        attributes["average_delay"] = average[0] if average else None
        attributes["average_delay_trains"] = average[1] if average else 0
        timetable = coordinator.state.timetable
        if timetable is not None:
            route = timetable["routes"].get(route_key(self._origin, self._destination))
            if route is None:
                attributes["problem"] = "timetable_pending"
            elif not route["origin_found"]:
                attributes["problem"] = "origin_not_found"
            elif not route["destination_found"]:
                attributes["problem"] = "destination_not_found"
            elif not route["trips"]:
                attributes["problem"] = "no_direct_trains"
        else:
            attributes["problem"] = "timetable_pending"
        return attributes


class TravelSensor(_FeedSensor):
    """Travel state of a person: idle, approaching, at_station or on_train."""

    _attr_device_class = SensorDeviceClass.ENUM
    _attr_options = STATES
    _unrecorded_attributes = frozenset(
        {"distance", "train", "following", "following_route", "nearest"}
    )

    def __init__(self, coordinator: GtfsCommuteCoordinator, person: str) -> None:
        """Set up the sensor of a person."""
        super().__init__(coordinator, "travel")
        self._attr_entity_category = None
        self._person = person
        self._attr_unique_id = f"{coordinator.config_entry.entry_id}_travel_{person}"
        state = coordinator.hass.states.get(person)
        name = state.name if state is not None else person.split(".", 1)[-1]
        self._attr_translation_placeholders = {"person": name}

    async def async_added_to_hass(self) -> None:
        """Follow the tracker as well as the coordinator."""
        await super().async_added_to_hass()
        tracker = self.coordinator.tracker
        if tracker is not None:
            self.async_on_remove(tracker.async_add_listener(self._tracker_update))

    @callback
    def _tracker_update(self) -> None:
        self.async_write_ha_state()

    @property
    def native_value(self) -> str:
        """Return the travel state."""
        tracker = self.coordinator.tracker
        return tracker.states[self._person].state if tracker else "idle"

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return the route, the distance and the train."""
        coordinator = self.coordinator
        tracker = coordinator.tracker
        if tracker is None:
            return {}
        travel = tracker.states[self._person]
        route = next(
            (r for r in coordinator.routes if r.subentry_id == travel.route), None
        )
        train: dict[str, Any] | None = None
        if travel.train is not None:
            trip_id, service_date = travel.train.key.split("|", 1)
            departure = next(
                (
                    d
                    for d in coordinator.departures_window(
                        travel.train.route, timedelta(hours=3), timedelta(hours=1)
                    )
                    if d.trip_id == trip_id and d.service_date == service_date
                ),
                None,
            )
            train = (
                departure.as_attribute()
                if departure is not None
                else {
                    "expected_departure": travel.train.departure.isoformat(),
                    "expected_arrival": travel.train.arrival.isoformat(),
                }
            )
        return {
            "person": self._person,
            "route": route.subentry_id if route else None,
            "origin": route.origin if route else None,
            "destination": route.destination if route else None,
            "distance": round(travel.distance) if travel.distance is not None else None,
            "since": _iso(travel.since),
            "train": train,
            "following": self._following(),
            "following_route": self._following_route(),
            "nearest": self._nearest(),
        }

    def _following_route(self) -> dict[str, str] | None:
        """Return the route the person follows without a train (station follow)."""
        notifier = self.coordinator.notifier
        follow = notifier.following(self._person) if notifier is not None else None
        if follow is None or follow[1] is not None:
            return None
        route = next(
            (r for r in self.coordinator.routes if r.subentry_id == follow[0]), None
        )
        if route is None:
            return None
        return {"origin": route.origin, "destination": route.destination}

    def _nearest(self) -> dict[str, str] | None:
        """Return the route whose origin station is the nearest to the person."""
        tracker = self.coordinator.tracker
        subentry = tracker.nearest(self._person) if tracker else None
        route = next(
            (r for r in self.coordinator.routes if r.subentry_id == subentry), None
        )
        if route is None:
            return None
        return {"origin": route.origin, "destination": route.destination}

    def _following(self) -> dict[str, str] | None:
        """Return the train the person follows (trip_id, service_date, route)."""
        notifier = self.coordinator.notifier
        follow = notifier.following(self._person) if notifier is not None else None
        if follow is None or follow[1] is None:
            return None
        trip_id, service_date = follow[1].split("|", 1)
        result = {"trip_id": trip_id, "service_date": service_date}
        route = next(
            (r for r in self.coordinator.routes if r.subentry_id == follow[0]), None
        )
        if route is not None:
            result["origin"] = route.origin
            result["destination"] = route.destination
        return result


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value else None
