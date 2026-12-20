"""Static GTFS: extract the trips of the configured routes from a feed ZIP.

Pure Python without Home Assistant imports; runs in an executor thread.
The result is a small JSON-serialisable ``Timetable`` dict instead of a
database: only the trips that serve a configured origin and then, later on
the same trip, its destination.
"""

from __future__ import annotations

from collections.abc import Iterable, Iterator
import csv
from datetime import date, timedelta
import io
from typing import Any, TypedDict
import zipfile

from .travel import distance

TIMETABLE_FORMAT = 4
# Points of a stored track are at least this far apart (metres).
TRACK_STEP = 100.0


class StaticFeedError(Exception):
    """The ZIP is not a usable GTFS feed."""


class TripInfo(TypedDict):
    """One trip of the timetable."""

    service_id: str
    line: str
    color: str | None
    text_color: str | None
    train: str
    headsign: str
    # [stop_sequence, station name, arrival seconds, departure seconds, station id]
    stops: list[list[Any]]
    shape: str | None  # its track in the route's ``tracks``


class RouteTrips(TypedDict):
    """Trips of one route: [trip_id, origin index, destination index]."""

    origin: str
    destination: str
    origin_found: bool
    destination_found: bool
    trips: list[list[Any]]
    # shape id -> [[latitude, longitude], ...] from origin to destination.
    tracks: dict[str, list[list[float]]]


class Timetable(TypedDict):
    """What the integration keeps of a static feed."""

    format: int
    feed_version: str | None
    feed_end_date: str | None
    timezone: str
    stations: list[str]
    # Station name -> [latitude, longitude], for the stations of the trips.
    locations: dict[str, list[float]]
    platforms: dict[str, str]
    services: dict[str, list[str]]
    trips: dict[str, TripInfo]
    routes: dict[str, RouteTrips]


def route_key(origin: str, destination: str) -> str:
    """Return the key of a route in ``Timetable.routes``."""
    return f"{normalize_name(origin)}|{normalize_name(destination)}"


def normalize_name(name: str) -> str:
    """Return a station name for comparisons."""
    return " ".join(name.split()).casefold()


def parse_time(value: str) -> int | None:
    """Return seconds after the service day's noon minus 12 hours."""
    if not value:
        return None
    hours, minutes, seconds = value.strip().split(":")
    return int(hours) * 3600 + int(minutes) * 60 + int(seconds)


def _rows(archive: zipfile.ZipFile, name: str) -> Iterator[dict[str, str]]:
    try:
        raw = archive.open(name)
    except KeyError:
        return
    with raw, io.TextIOWrapper(raw, encoding="utf-8-sig", newline="") as text:
        yield from csv.DictReader(text)


def _require(archive: zipfile.ZipFile, names: Iterable[str]) -> None:
    present = set(archive.namelist())
    missing = [name for name in names if name not in present]
    if missing:
        raise StaticFeedError(f"Missing from the feed: {', '.join(missing)}")


def _service_dates(
    archive: zipfile.ZipFile, service_ids: set[str]
) -> dict[str, list[str]]:
    """Expand calendar.txt and calendar_dates.txt for the given services."""
    weekdays = (
        "monday",
        "tuesday",
        "wednesday",
        "thursday",
        "friday",
        "saturday",
        "sunday",
    )
    dates: dict[str, set[str]] = {service_id: set() for service_id in service_ids}
    for row in _rows(archive, "calendar.txt"):
        service_id = row["service_id"]
        if service_id not in dates:
            continue
        runs = [row.get(day) == "1" for day in weekdays]
        if not any(runs):
            continue
        day = _parse_date(row["start_date"])
        end = _parse_date(row["end_date"])
        while day <= end:
            if runs[day.weekday()]:
                dates[service_id].add(day.strftime("%Y%m%d"))
            day += timedelta(days=1)
    for row in _rows(archive, "calendar_dates.txt"):
        service_id = row["service_id"]
        if service_id not in dates:
            continue
        if row["exception_type"] == "1":
            dates[service_id].add(row["date"])
        elif row["exception_type"] == "2":
            dates[service_id].discard(row["date"])
    return {service_id: sorted(days) for service_id, days in dates.items()}


def _parse_date(value: str) -> date:
    return date(int(value[:4]), int(value[4:6]), int(value[6:8]))


def extract_timetable(data: bytes, routes: Iterable[tuple[str, str]]) -> Timetable:
    """Extract the trips of ``routes`` (origin, destination station names)."""
    try:
        archive = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile as err:
        raise StaticFeedError("Not a ZIP file") from err
    with archive:
        _require(
            archive,
            ("agency.txt", "stops.txt", "routes.txt", "trips.txt", "stop_times.txt"),
        )
        return _extract(archive, list(routes))


def _extract(archive: zipfile.ZipFile, routes: list[tuple[str, str]]) -> Timetable:
    timezone = next(
        (row["agency_timezone"] for row in _rows(archive, "agency.txt")), "UTC"
    )
    feed_info = next(iter(_rows(archive, "feed_info.txt")), {})

    # Stations: a stop belongs to its parent station, or is a station itself.
    station_of: dict[str, str] = {}
    station_name: dict[str, str] = {}
    platform_code: dict[str, str] = {}
    location: dict[str, list[float]] = {}
    for row in _rows(archive, "stops.txt"):
        stop_id = row["stop_id"]
        station = row.get("parent_station") or stop_id
        station_of[stop_id] = station
        if not row.get("parent_station"):
            station_name[station] = row["stop_name"]
        if row.get("platform_code"):
            platform_code[stop_id] = row["platform_code"]
        point = _point(row)
        if point is not None and (station == stop_id or station not in location):
            # The station's own row wins over its platforms.
            location[station] = point
    for stop_id, station in station_of.items():
        if station not in station_name:
            # Parent station missing from stops.txt: use the stop's own name.
            station_name[station] = station_name.get(stop_id, stop_id)

    ids_by_name: dict[str, set[str]] = {}
    for station, name in station_name.items():
        ids_by_name.setdefault(normalize_name(name), set()).add(station)

    wanted: dict[str, tuple[set[str], set[str]]] = {}
    for origin, destination in routes:
        wanted[route_key(origin, destination)] = (
            ids_by_name.get(normalize_name(origin), set()),
            ids_by_name.get(normalize_name(destination), set()),
        )
    origin_stations = set().union(*(o for o, _ in wanted.values()))

    # Pass 1: trips that call at any origin station.
    candidate_trips: set[str] = set()
    for row in _rows(archive, "stop_times.txt"):
        if station_of.get(row["stop_id"], row["stop_id"]) in origin_stations:
            candidate_trips.add(row["trip_id"])

    # Pass 2: the calls of those trips.
    calls: dict[str, list[tuple[int, str, int | None, int | None]]] = {}
    for row in _rows(archive, "stop_times.txt"):
        trip_id = row["trip_id"]
        if trip_id not in candidate_trips:
            continue
        station = station_of.get(row["stop_id"], row["stop_id"])
        arrival = parse_time(row.get("arrival_time", ""))
        departure = parse_time(row.get("departure_time", ""))
        calls.setdefault(trip_id, []).append(
            (
                int(row["stop_sequence"]),
                station,
                arrival if arrival is not None else departure,
                departure if departure is not None else arrival,
            )
        )

    route_trips: dict[str, list[list[Any]]] = {key: [] for key in wanted}
    used_trips: set[str] = set()
    used_stations: set[str] = set()
    for trip_id, trip_calls in calls.items():
        trip_calls.sort()
        for key, (origins, destinations) in wanted.items():
            match = _match(trip_calls, origins, destinations)
            if match is not None:
                route_trips[key].append([trip_id, *match])
                used_trips.add(trip_id)
                used_stations.add(trip_calls[match[0]][1])
                used_stations.add(trip_calls[match[1]][1])

    route_info: dict[str, dict[str, str]] = {}
    trip_rows: dict[str, dict[str, str]] = {}
    for row in _rows(archive, "trips.txt"):
        if row["trip_id"] in used_trips:
            trip_rows[row["trip_id"]] = row
    needed_routes = {row["route_id"] for row in trip_rows.values()}
    for row in _rows(archive, "routes.txt"):
        if row["route_id"] in needed_routes:
            route_info[row["route_id"]] = row

    trips: dict[str, TripInfo] = {}
    for trip_id in used_trips:
        if trip_id not in trip_rows:
            continue
        row = trip_rows[trip_id]
        info = route_info.get(row["route_id"], {})
        trip_calls = calls[trip_id]
        trips[trip_id] = {
            "service_id": row["service_id"],
            "line": info.get("route_short_name") or info.get("route_long_name", ""),
            "color": info.get("route_color") or None,
            "text_color": info.get("route_text_color") or None,
            "train": row.get("trip_short_name", ""),
            "headsign": row.get("trip_headsign")
            or station_name.get(trip_calls[-1][1], ""),
            "stops": [
                [seq, station_name.get(station, station), arrival, departure, station]
                for seq, station, arrival, departure in trip_calls
            ],
            "shape": row.get("shape_id") or None,
        }
    for found in route_trips.values():
        found[:] = [t for t in found if t[0] in trips]
        found.sort(key=lambda t: trips[t[0]]["stops"][t[1]][3] or 0)

    locations: dict[str, list[float]] = {}
    for trip_id in trips:
        for _seq, station, _arrival, _departure in calls[trip_id]:
            name = station_name.get(station, station)
            if station in location and name not in locations:
                locations[name] = location[station]

    services = _service_dates(archive, {t["service_id"] for t in trips.values()})

    # Tracks: each route's part of its trips' shapes, origin to destination.
    shapes = _shapes(archive, {t["shape"] for t in trips.values() if t["shape"]})
    tracks: dict[str, dict[str, list[list[float]]]] = {key: {} for key in wanted}
    for key, found in route_trips.items():
        for trip_id, origin_index, destination_index in found:
            trip = trips[trip_id]
            shape = trip["shape"]
            if shape is None or shape not in shapes or shape in tracks[key]:
                continue
            start = location.get(trip["stops"][origin_index][4])
            end = location.get(trip["stops"][destination_index][4])
            if start and end:
                track = _cut(shapes[shape], start, end)
                if track:
                    tracks[key][shape] = track

    platforms = {
        stop_id: code
        for stop_id, code in platform_code.items()
        if station_of.get(stop_id) in used_stations
    }

    return {
        "format": TIMETABLE_FORMAT,
        "feed_version": feed_info.get("feed_version") or None,
        "feed_end_date": feed_info.get("feed_end_date") or None,
        "timezone": timezone,
        "stations": sorted(set(station_name.values())),
        "locations": locations,
        "platforms": platforms,
        "services": services,
        "trips": trips,
        "routes": {
            key: {
                "origin": origin,
                "destination": destination,
                "origin_found": bool(wanted[key][0]),
                "destination_found": bool(wanted[key][1]),
                "trips": route_trips[key],
                "tracks": tracks[key],
            }
            for (origin, destination), key in (
                ((o, d), route_key(o, d)) for o, d in routes
            )
        },
    }


def _shapes(
    archive: zipfile.ZipFile, wanted: set[str]
) -> dict[str, list[tuple[float, float]]]:
    """Return the points of the wanted shapes (shapes.txt), in order."""
    points: dict[str, list[tuple[int, float, float]]] = {}
    for row in _rows(archive, "shapes.txt"):
        shape = row["shape_id"]
        if shape not in wanted:
            continue
        try:
            point = (
                int(row["shape_pt_sequence"]),
                float(row["shape_pt_lat"]),
                float(row["shape_pt_lon"]),
            )
        except KeyError, ValueError:
            continue
        points.setdefault(shape, []).append(point)
    return {
        shape: [(lat, lon) for _seq, lat, lon in sorted(found)]
        for shape, found in points.items()
    }


def _cut(
    points: list[tuple[float, float]], origin: list[float], destination: list[float]
) -> list[list[float]]:
    """Return the part of a shape from the origin to the destination.

    Thinned to points ``TRACK_STEP`` apart; empty if it does not run there.
    """
    if len(points) < 2:
        return []
    start = (origin[0], origin[1])
    end = (destination[0], destination[1])
    first = min(range(len(points)), key=lambda i: distance(points[i], start))
    last = min(range(first, len(points)), key=lambda i: distance(points[i], end))
    if last <= first:
        return []
    track = [points[first]]
    for point in points[first + 1 : last]:
        if distance(track[-1], point) >= TRACK_STEP:
            track.append(point)
    track.append(points[last])
    return [[round(lat, 5), round(lon, 5)] for lat, lon in track]


def _point(row: dict[str, str]) -> list[float] | None:
    """Return [latitude, longitude] of a stops.txt row, if it has one."""
    try:
        latitude = float(row.get("stop_lat") or "")
        longitude = float(row.get("stop_lon") or "")
    except ValueError:
        return None
    if latitude == 0 and longitude == 0:
        return None
    return [latitude, longitude]


def _match(
    trip_calls: list[tuple[int, str, int | None, int | None]],
    origins: set[str],
    destinations: set[str],
) -> tuple[int, int] | None:
    """Return the indexes of the origin call and a later destination call."""
    for index, call in enumerate(trip_calls):
        if call[1] in origins:
            for later in range(index + 1, len(trip_calls)):
                if trip_calls[later][1] in destinations:
                    return index, later
            return None
    return None
