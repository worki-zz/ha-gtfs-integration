"""GTFS Commute: the trains of your routes, with realtime delays and platforms."""

from __future__ import annotations

from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from homeassistant.const import Platform
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.event import (
    async_track_time_change,
    async_track_time_interval,
)
from homeassistant.helpers.storage import Store
from homeassistant.helpers.typing import ConfigType

from .client import FeedClient, Pacer
from .const import (
    CONF_API_KEY,
    CONF_NOTIFY_PATH,
    CONF_NOTIFY_PERSONS,
    CONF_PAUSE_ENTITIES,
    CONF_PAUSE_ZONES,
    CONF_PERSON,
    CONF_PERSON_SETTINGS,
    CONF_PERSONS,
    CONF_PROVIDER,
    DATA_FOLDER,
    DOMAIN,
    SKIP_KEYS,
    STATIC_CHECK_TIME,
    STORAGE_VERSION,
    SUBENTRY_PERSON,
    SUBENTRY_ROUTE,
)
from .coordinator import GtfsCommuteConfigEntry, GtfsCommuteCoordinator
from .frontend_setup import async_register_card
from .notifier import LiveNotifier
from .providers import PROVIDERS
from .services import async_setup_services
from .tracker import TravelTracker

PLATFORMS = [Platform.SENSOR, Platform.SWITCH]
CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)

# The departures are recomputed this often, so a departed train leaves the
# list without waiting for the next realtime refresh.
TICK = timedelta(seconds=30)


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Register the actions and the dashboard card."""
    async_setup_services(hass)
    await async_register_card(hass)
    return True


def _move_person_settings(hass: HomeAssistant, entry: GtfsCommuteConfigEntry) -> None:
    """Move the people's settings of 0.8.18 into the feed's options.

    Person subentries (pause sensors and zones) and the people a route left
    out of its lists become each person's settings; the old data is removed.
    """
    persons = list(entry.options.get(CONF_PERSONS, []))
    old = [
        subentry
        for subentry in entry.subentries.values()
        if subentry.subentry_type == SUBENTRY_PERSON
    ]
    routes = [
        subentry
        for subentry in entry.subentries.values()
        if subentry.subentry_type == SUBENTRY_ROUTE
        and any(key in subentry.data for key in SKIP_KEYS)
    ]
    if not old and not routes:
        return
    settings: dict[str, dict[str, list[str]]] = {
        person: {key: list(value) for key, value in values.items()}
        for person, values in entry.options.get(CONF_PERSON_SETTINGS, {}).items()
    }
    for subentry in old:
        person = subentry.data.get(CONF_PERSON)
        if person:
            mine = settings.setdefault(person, {})
            for key in (CONF_PAUSE_ENTITIES, CONF_PAUSE_ZONES):
                mine.setdefault(key, list(subentry.data.get(key, [])))
    for subentry in routes:
        for key in SKIP_KEYS:
            for person in subentry.data.get(key, ()):
                if person in persons:
                    left_out = settings.setdefault(person, {}).setdefault(key, [])
                    if subentry.subentry_id not in left_out:
                        left_out.append(subentry.subentry_id)
        hass.config_entries.async_update_subentry(
            entry,
            subentry,
            data={k: v for k, v in subentry.data.items() if k not in SKIP_KEYS},
        )
    hass.config_entries.async_update_entry(
        entry, options={**entry.options, CONF_PERSON_SETTINGS: settings}
    )
    for subentry in old:
        hass.config_entries.async_remove_subentry(entry, subentry.subentry_id)


async def async_setup_entry(hass: HomeAssistant, entry: GtfsCommuteConfigEntry) -> bool:
    """Set up a feed."""
    provider = PROVIDERS[entry.data[CONF_PROVIDER]]
    api_key: str = entry.data[CONF_API_KEY]
    pacers: dict[str, Pacer] = hass.data.setdefault(DOMAIN, {})
    pacer = pacers.setdefault(f"{provider.key}:{api_key}", Pacer())
    client = FeedClient(async_get_clientsession(hass), provider, api_key, pacer)
    _move_person_settings(hass, entry)
    coordinator = GtfsCommuteCoordinator(hass, entry, client)
    await coordinator.async_load()
    entry.runtime_data = coordinator
    persons = list(entry.options.get(CONF_PERSONS, []))
    tracker = TravelTracker(hass, coordinator, persons)
    coordinator.tracker = tracker
    notifier = LiveNotifier(
        hass,
        coordinator,
        list(entry.options.get(CONF_NOTIFY_PERSONS, persons)),
        entry.options.get(CONF_NOTIFY_PATH),
    )
    coordinator.notifier = notifier

    await coordinator.async_config_entry_first_refresh()
    await coordinator.async_restore_fast()
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    entry.async_on_unload(tracker.async_start())
    entry.async_on_unload(notifier.async_start())

    entry.async_create_background_task(
        hass, coordinator.async_ensure_timetable(), f"{entry.entry_id} timetable"
    )

    @callback
    def _nightly(_now: datetime) -> None:
        entry.async_create_background_task(
            hass, coordinator.async_check_static(), f"{entry.entry_id} static check"
        )

    @callback
    def _tick(_now: datetime) -> None:
        coordinator.async_refresh_departures()
        tracker.async_tick()

    hour, minute, second = STATIC_CHECK_TIME
    entry.async_on_unload(
        async_track_time_change(hass, _nightly, hour=hour, minute=minute, second=second)
    )
    entry.async_on_unload(async_track_time_interval(hass, _tick, TICK))
    entry.async_on_unload(entry.add_update_listener(_async_reload))
    return True


async def _async_reload(hass: HomeAssistant, entry: GtfsCommuteConfigEntry) -> None:
    """Reload after a route was added, changed or removed."""
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(
    hass: HomeAssistant, entry: GtfsCommuteConfigEntry
) -> bool:
    """Unload a feed."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)


async def async_remove_entry(
    hass: HomeAssistant, entry: GtfsCommuteConfigEntry
) -> None:
    """Remove the stored timetable and ZIP of a deleted feed."""
    store: Store[dict[str, Any]] = Store(
        hass, STORAGE_VERSION, f"{DOMAIN}.{entry.entry_id}"
    )
    await store.async_remove()
    history: Store[dict[str, Any]] = Store(
        hass, STORAGE_VERSION, f"{DOMAIN}.{entry.entry_id}.history"
    )
    await history.async_remove()
    zip_path = Path(hass.config.path(DATA_FOLDER, f"{entry.entry_id}.zip"))
    await hass.async_add_executor_job(zip_path.unlink, True)
