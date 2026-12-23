"""Constants of GTFS Commute."""

from __future__ import annotations

from datetime import timedelta
from typing import Final

DOMAIN: Final = "gtfs_commute"
NAME: Final = "GTFS Commute"

# Config entry data
CONF_PROVIDER: Final = "provider"
CONF_API_KEY: Final = "api_key"

# Route subentry data
SUBENTRY_ROUTE: Final = "route"
# Old person subentries (0.8.18); moved into the options on setup.
SUBENTRY_PERSON: Final = "person"
CONF_PERSON_SETTINGS: Final = "person_settings"
CONF_PERSON: Final = "person"
CONF_PAUSE_ENTITIES: Final = "pause_entities"
CONF_PAUSE_ZONES: Final = "pause_zones"
CONF_ORIGIN: Final = "origin"
CONF_DESTINATION: Final = "destination"

# Proximity of a route (metres): at its departure station, and heading there.
CONF_STATION_RADIUS: Final = "station_radius"
CONF_APPROACH_RADIUS: Final = "approach_radius"
DEFAULT_STATION_RADIUS: Final = 500
DEFAULT_APPROACH_RADIUS: Final = 3000
# Followed people who prefer the route (form field, all by default). The
# others are stored in skip_nearest: for them the route is never "the nearest"
# while they are idle (it is still picked at its station or approaching it).
CONF_SKIP_NEAREST: Final = "skip_nearest"
CONF_SKIP_STATION: Final = "skip_station"
CONF_SKIP_RIDE: Final = "skip_ride"
CONF_LIVE_NOTIFICATIONS: Final = "live_notifications"
# A person's route lists (positive, as shown), stored as the routes left out,
# so a new route is on for everyone.
ROUTE_FIELDS: Final = (
    ("nearest_routes", CONF_SKIP_NEAREST),
    ("station_routes", CONF_SKIP_STATION),
    ("ride_routes", CONF_SKIP_RIDE),
)
SKIP_KEYS: Final = (CONF_SKIP_NEAREST, CONF_SKIP_STATION, CONF_SKIP_RIDE)

# Live notifications of a route (minutes): a delay change at least this large
# sounds; a train counts as missed this long after it left.
CONF_DELAY_THRESHOLD: Final = "delay_threshold"
CONF_MISSED_BUFFER: Final = "missed_buffer"
DEFAULT_DELAY_THRESHOLD: Final = 2
DEFAULT_MISSED_BUFFER: Final = 2

# Departures listed in a route sensor's attribute.
CONF_DEPARTURES: Final = "departures"
DEFAULT_DEPARTURES: Final = 5
MAX_DEPARTURES: Final = 10
# How far ahead the timetable is searched for departures.
LOOKAHEAD: Final = timedelta(hours=24)

# Feed options
CONF_NORMAL_INTERVAL: Final = "normal_interval"  # minutes
CONF_FAST_INTERVAL: Final = "fast_interval"  # seconds
CONF_FAST_DURATION: Final = "fast_duration"  # minutes
DEFAULT_NORMAL_INTERVAL: Final = 5
DEFAULT_FAST_INTERVAL: Final = 15
DEFAULT_FAST_DURATION: Final = 60
# People whose travel state is followed (person entities).
CONF_PERSONS: Final = "persons"
# People who get live notifications (all followed people if not set), and
# the dashboard path a tap on them opens.
CONF_NOTIFY_PERSONS: Final = "notify_persons"
CONF_NOTIFY_PATH: Final = "notify_path"
# While someone is travelling, fast refresh is kept on at least this long.
TRAVEL_FAST_HOLD: Final = timedelta(minutes=10)
# Shortest fast interval: leaves room for the static check between two
# realtime requests under MÁV's 10 s limit.
MIN_FAST_INTERVAL: Final = 15

# Actions
SERVICE_FAST_REFRESH: Final = "fast_refresh"
SERVICE_GET_DEPARTURES: Final = "get_departures"
SERVICE_FOLLOW_ROUTE: Final = "follow_route"
SERVICE_GET_TRAIN: Final = "get_train"
ATTR_TRIP_ID: Final = "trip_id"
ATTR_SERVICE_DATE: Final = "service_date"
ATTR_DURATION: Final = "duration"
ATTR_PERSON: Final = "person"
DEFAULT_FOLLOW_DURATION: Final = 60
ATTR_EXTEND: Final = "extend"
ATTR_BEFORE: Final = "before"
ATTR_AFTER: Final = "after"
ATTR_CONFIG_ENTRY_ID: Final = "config_entry_id"
# Realtime data older than this is reported as stale.
RT_STALE_AFTER: Final = timedelta(minutes=15)

# Nightly check of the static timetable (local time).
STATIC_CHECK_TIME: Final = (3, 10, 15)

# Storage
STORAGE_VERSION: Final = 1
# Folder under the Home Assistant config folder for the downloaded ZIP files.
DATA_FOLDER: Final = DOMAIN

# Platform log entries kept for the diagnostics download.
PLATFORM_LOG_SIZE: Final = 300

# Dashboard card module, served from the integration's frontend folder.
CARD_URL_BASE: Final = f"/{DOMAIN}_frontend"
CARD_FILENAME: Final = "gtfs-commute-card.js"
