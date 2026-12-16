"""Diagnostics download: feed health, routes and the platform log."""

from __future__ import annotations

from dataclasses import asdict
from typing import Any

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util

from .const import CONF_API_KEY
from .coordinator import GtfsCommuteConfigEntry


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: GtfsCommuteConfigEntry
) -> dict[str, Any]:
    """Return the diagnostics of a feed (without the key)."""
    coordinator = entry.runtime_data
    timetable: dict[str, Any] = dict(coordinator.state.timetable or {})
    health = asdict(coordinator.health)
    return {
        "entry": async_redact_data(dict(entry.data), {CONF_API_KEY}),
        "health": {
            key: value.isoformat() if hasattr(value, "isoformat") else value
            for key, value in health.items()
        },
        "realtime_status": coordinator.health.rt_status(dt_util.utcnow()),
        "static": {
            "last_modified": coordinator.state.last_modified,
            "extracted": coordinator.state.last_update,
            "downloads": coordinator.state.downloads,
            "feed_version": timetable.get("feed_version"),
            "feed_end_date": timetable.get("feed_end_date"),
            "trips": len(timetable.get("trips", {})),
            "routes": {
                key: {
                    "origin_found": route["origin_found"],
                    "destination_found": route["destination_found"],
                    "trips": len(route["trips"]),
                }
                for key, route in timetable.get("routes", {}).items()
            },
        },
        "departures": {
            subentry_id: [departure.as_attribute() for departure in departures]
            for subentry_id, departures in coordinator.departures.items()
        },
        "platform_log": coordinator.state.platform_log,
        "history": len(coordinator.history),
        "platform_stats": coordinator.platform_stats,
        "average_delay": coordinator.averages,
        # Travel states without positions.
        "travel": {
            person: {
                "state": travel.state,
                "route": travel.route,
                "since": travel.since.isoformat() if travel.since else None,
                "train": travel.train.key if travel.train else None,
            }
            for person, travel in (
                coordinator.tracker.states.items() if coordinator.tracker else []
            )
        },
        "locations": len(timetable.get("locations", {})),
        "live_notifications": (
            coordinator.notifier.diagnostics() if coordinator.notifier else None
        ),
    }
