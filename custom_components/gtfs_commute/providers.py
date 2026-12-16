"""Feed providers: where the files are and the rules for downloading them.

The core is generic GTFS / GTFS-RT; a provider preset fills in the addresses,
the key header and the provider's download limits.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import timedelta


@dataclass(frozen=True, slots=True)
class Provider:
    """A GTFS / GTFS-RT provider preset."""

    key: str
    name: str
    static_url: str
    # File whose content changes when the static ZIP changes (an HTTP date).
    last_modified_url: str | None
    trip_updates_url: str
    api_key_header: str
    # Shortest time between two requests with the same key.
    min_request_interval: timedelta
    # Static ZIP downloads allowed in any rolling hour (kept below the
    # provider's own limit).
    max_static_downloads_per_hour: int


_MAV_BASE = "https://nap.mavcsoport.hu/mav/download.php?file="

MAV = Provider(
    key="mav",
    name="MÁV (MÁV, GYSEV, HÉV)",
    static_url=f"{_MAV_BASE}gtfsMavMenetrend.zip",
    last_modified_url=f"{_MAV_BASE}gtfsMavMenetrend.zip.last-modified",
    trip_updates_url=f"{_MAV_BASE}TripUpdates.pb",
    api_key_header="X-API-Key",
    # MÁV rejects requests closer than 10 seconds; keep a margin.
    min_request_interval=timedelta(seconds=11),
    # MÁV bans the key for 8 hours above 10 ZIP downloads an hour.
    max_static_downloads_per_hour=3,
)

PROVIDERS: dict[str, Provider] = {MAV.key: MAV}
