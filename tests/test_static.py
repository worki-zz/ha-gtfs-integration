"""Extraction of the routes from the static feed."""

from __future__ import annotations

import io
import zipfile

import pytest

from custom_components.gtfs_commute.static import (
    StaticFeedError,
    extract_timetable,
    parse_time,
    route_key,
)
from custom_components.gtfs_commute.travel import distance

from .conftest import ROUTES, STATIC_ZIP


def test_routes_found() -> None:
    timetable = extract_timetable(STATIC_ZIP, ROUTES)
    assert timetable["timezone"] == "Europe/Budapest"
    assert "Biatorbágy" in timetable["stations"]
    for origin, destination in ROUTES:
        route = timetable["routes"][route_key(origin, destination)]
        assert route["origin_found"]
        assert route["destination_found"]
        assert len(route["trips"]) > 30


def test_station_locations() -> None:
    timetable = extract_timetable(STATIC_ZIP, ROUTES)
    locations = timetable["locations"]
    assert locations["Biatorbágy"] == [47.480278, 18.834444]
    assert locations["Budapest-Kelenföld"] == [47.464444, 19.02]
    # Every station of a kept trip, not only the route's ends.
    assert len(locations) > 3


def test_tracks_from_origin_to_destination() -> None:
    timetable = extract_timetable(STATIC_ZIP, ROUTES)
    locations = timetable["locations"]
    route = timetable["routes"][route_key("Budapest-Kelenföld", "Biatorbágy")]
    assert route["tracks"]
    for trip_id, _origin, _destination in route["trips"]:
        shape = timetable["trips"][trip_id]["shape"]
        assert shape in route["tracks"]
    for track in route["tracks"].values():
        kel, bia = locations["Budapest-Kelenföld"], locations["Biatorbágy"]
        first, last = track[0], track[-1]
        assert distance((first[0], first[1]), (kel[0], kel[1])) < 300
        assert distance((last[0], last[1]), (bia[0], bia[1])) < 300
        # Only this route's part: nothing towards Déli, east of Kelenföld.
        assert all(point[1] <= 19.025 for point in track)
        # Thinned, but follows the curves (more than the 3 stops between).
        assert 20 < len(track) < 300


def test_trip_details() -> None:
    timetable = extract_timetable(STATIC_ZIP, ROUTES[:1])
    trips = [
        timetable["trips"][t[0]]
        for t in timetable["routes"][route_key(*ROUTES[0])]["trips"]
    ]
    s12 = next(trip for trip in trips if trip["train"] == "4425 személyvonat")
    assert s12["line"] == "S12"
    assert s12["headsign"] == "Budapest-Déli"
    assert s12["color"] == "00A0E3"
    # Full stop list of the trip is kept (for the on-train view later).
    names = [stop[1] for stop in s12["stops"]]
    assert names.index("Biatorbágy") < names.index("Budapest-Kelenföld")
    assert names[-1] == "Budapest-Déli"


def test_direction_matters() -> None:
    timetable = extract_timetable(STATIC_ZIP, ROUTES)
    out = {t[0] for t in timetable["routes"][route_key(*ROUTES[0])]["trips"]}
    back = {t[0] for t in timetable["routes"][route_key(*ROUTES[2])]["trips"]}
    assert not out & back


def test_names_compared_loosely() -> None:
    timetable = extract_timetable(STATIC_ZIP, [("  biatorbágy ", "BUDAPEST-KELENFÖLD")])
    route = timetable["routes"][route_key("biatorbágy", "budapest-kelenföld")]
    assert route["trips"]


def test_unknown_station() -> None:
    timetable = extract_timetable(STATIC_ZIP, [("Kelenföld", "Biatorbágy")])
    route = timetable["routes"][route_key("Kelenföld", "Biatorbágy")]
    assert not route["origin_found"]
    assert route["destination_found"]
    assert route["trips"] == []


def test_platform_codes_of_used_stations() -> None:
    timetable = extract_timetable(STATIC_ZIP, ROUTES)
    assert timetable["platforms"]["005501024_6"] == "6"
    assert timetable["platforms"]["005501057_2"] == "2"


def test_service_days() -> None:
    timetable = extract_timetable(STATIC_ZIP, ROUTES)
    assert any("20261216" in days for days in timetable["services"].values())


def test_not_a_zip() -> None:
    with pytest.raises(StaticFeedError):
        extract_timetable(b"<html>denied</html>", ROUTES)


def test_missing_files() -> None:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("agency.txt", "agency_id\n")
    with pytest.raises(StaticFeedError, match=r"stops\.txt"):
        extract_timetable(buffer.getvalue(), ROUTES)


def test_parse_time() -> None:
    assert parse_time("25:10:00") == 25 * 3600 + 600
    assert parse_time("") is None
