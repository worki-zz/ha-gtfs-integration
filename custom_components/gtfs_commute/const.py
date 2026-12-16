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
CONF_ORIGIN: Final = "origin"
CONF_DESTINATION: Final = "destination"

# Departures listed per route (configurable from 0.2).
DEFAULT_DEPARTURES: Final = 5
# How far ahead the timetable is searched for departures.
LOOKAHEAD: Final = timedelta(hours=24)

# Realtime refresh (normal mode; fast mode comes in 0.2).
DEFAULT_RT_INTERVAL: Final = timedelta(minutes=5)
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
