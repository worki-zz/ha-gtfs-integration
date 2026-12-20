"""Cut the test fixtures out of a full MÁV feed.

Usage: python scripts/make_fixtures.py <gtfsMavMenetrend.zip> <TripUpdates.pb>

Keeps the trips that call at the stations below (and every stop, route and
service they use), and the realtime updates of those trips. The feeds are
public timetable data and hold no personal data.
"""

from __future__ import annotations

import csv
import io
from pathlib import Path
import sys
import zipfile

from google.transit import gtfs_realtime_pb2

STATIONS = {"Biatorbágy", "Budapest-Kelenföld", "Budapest-Déli"}
# Shape points are kept only around the stations (keeps the fixture small).
SHAPE_BOX = ((47.40, 18.75), (47.55, 19.10))
OUT = Path(__file__).resolve().parent.parent / "tests" / "fixtures"
KEEP_FILES = (
    "agency.txt",
    "feed_info.txt",
    "stops.txt",
    "routes.txt",
    "trips.txt",
    "stop_times.txt",
    "calendar.txt",
    "calendar_dates.txt",
    "shapes.txt",
)


def _read(
    archive: zipfile.ZipFile, name: str
) -> tuple[list[str], list[dict[str, str]]]:
    with archive.open(name) as raw:
        reader = csv.DictReader(io.TextIOWrapper(raw, encoding="utf-8-sig"))
        return list(reader.fieldnames or []), list(reader)


def _write(fields: list[str], rows: list[dict[str, str]]) -> str:
    buffer = io.StringIO()
    writer = csv.DictWriter(buffer, fieldnames=fields, lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    return buffer.getvalue()


def _in_box(row: dict[str, str]) -> bool:
    (south, west), (north, east) = SHAPE_BOX
    lat, lon = float(row["shape_pt_lat"]), float(row["shape_pt_lon"])
    return south <= lat <= north and west <= lon <= east


def main() -> None:
    """Write tests/fixtures/mav_static.zip and mav_trip_updates.pb."""
    archive = zipfile.ZipFile(sys.argv[1])
    tables = {name: _read(archive, name) for name in KEEP_FILES}
    stops = tables["stops.txt"][1]
    station_ids = {
        row["stop_id"]
        for row in stops
        if row["stop_name"] in STATIONS and not row["parent_station"]
    }
    station_stop_ids = {
        row["stop_id"]
        for row in stops
        if row["stop_id"] in station_ids or row["parent_station"] in station_ids
    }
    trip_ids = {
        row["trip_id"]
        for row in tables["stop_times.txt"][1]
        if row["stop_id"] in station_stop_ids
    }
    trips = [row for row in tables["trips.txt"][1] if row["trip_id"] in trip_ids]
    stop_times = [r for r in tables["stop_times.txt"][1] if r["trip_id"] in trip_ids]
    used_stops = {row["stop_id"] for row in stop_times} | station_stop_ids
    parents = {row["parent_station"] for row in stops if row["stop_id"] in used_stops}
    services = {row["service_id"] for row in trips}
    routes = {row["route_id"] for row in trips}
    shapes = {row["shape_id"] for row in trips}
    keep = {
        "agency.txt": tables["agency.txt"][1],
        "feed_info.txt": tables["feed_info.txt"][1],
        "stops.txt": [
            row
            for row in stops
            if row["stop_id"] in used_stops
            or row["stop_id"] in parents
            or row["parent_station"] in station_ids
        ],
        "routes.txt": [r for r in tables["routes.txt"][1] if r["route_id"] in routes],
        "trips.txt": trips,
        "stop_times.txt": stop_times,
        "calendar.txt": [
            r for r in tables["calendar.txt"][1] if r["service_id"] in services
        ],
        "calendar_dates.txt": [
            r for r in tables["calendar_dates.txt"][1] if r["service_id"] in services
        ],
        "shapes.txt": [
            r for r in tables["shapes.txt"][1] if r["shape_id"] in shapes and _in_box(r)
        ],
    }
    OUT.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(OUT / "mav_static.zip", "w", zipfile.ZIP_DEFLATED) as out:
        for name, rows in keep.items():
            out.writestr(name, _write(tables[name][0], rows))

    feed = gtfs_realtime_pb2.FeedMessage()
    feed.ParseFromString(Path(sys.argv[2]).read_bytes())
    kept = [e for e in feed.entity if e.trip_update.trip.trip_id in trip_ids]
    del feed.entity[:]
    feed.entity.extend(kept)
    (OUT / "mav_trip_updates.pb").write_bytes(feed.SerializeToString())
    print(f"{len(trips)} trips, {len(kept)} realtime updates")


if __name__ == "__main__":
    main()
