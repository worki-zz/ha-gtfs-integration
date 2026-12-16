"""Sensors: next departure of each route, and the status of the feed."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity
from homeassistant.config_entries import ConfigSubentry
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity
from homeassistant.util import dt as dt_util

from .const import CONF_DESTINATION, CONF_ORIGIN, DOMAIN, NAME, SUBENTRY_ROUTE
from .coordinator import GtfsCommuteConfigEntry, GtfsCommuteCoordinator
from .static import route_key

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


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value else None
