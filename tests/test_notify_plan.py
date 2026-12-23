"""Tests of the live notification planner (pure)."""

from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timedelta
import json
from zoneinfo import ZoneInfo

from custom_components.gtfs_commute.notify_plan import (
    AMBER,
    CLEAR,
    GREEN,
    GREY,
    ICON_CANCELLED,
    ICON_CHANGED,
    ICON_ON_TRAIN,
    MAX_TAG,
    RED,
    STATION,
    TRAIN,
    WAY,
    WHITE,
    Clear,
    Memory,
    Notification,
    RideView,
    Situation,
    TrainView,
    payload,
    plan,
    tag_for,
)

TZ = ZoneInfo("Europe/Budapest")
NOW = datetime(2026, 12, 16, 14, 20, tzinfo=TZ)
ROUTE = "01JFROUTE0000000000000000A"

S12 = TrainView(
    key="trip1|20261216",
    line="S12",
    headsign="Budapest-Déli",
    departure=datetime(2026, 12, 16, 14, 32, tzinfo=TZ),
    delay=0,
    platform=None,
    platform_changed=False,
    cancelled=False,
)


def _way(**changes: object) -> Situation:
    base = Situation(
        person="kristof",
        route=ROUTE,
        phase=WAY,
        origin="Biatorbágy",
        destination="Budapest-Kelenföld",
        live=True,
        now=NOW,
        train=S12,
        next_departure=datetime(2026, 12, 16, 14, 47, tzinfo=TZ),
    )
    return replace(base, **changes)  # type: ignore[arg-type]


def _late(minutes: int, **changes: object) -> TrainView:
    return replace(
        S12,
        delay=minutes,
        departure=S12.departure + timedelta(minutes=minutes),
        **changes,  # type: ignore[arg-type]
    )


def _one(items: list[Notification | Clear]) -> Notification:
    assert len(items) == 1
    item = items[0]
    assert isinstance(item, Notification)
    return item


def _text(item: Notification) -> str:
    return str(payload(item, android=False)["message"])


def test_on_the_way_on_time_is_silent() -> None:
    memory = Memory()
    item = _one(plan(_way(), memory))
    assert item.title == "S12 to Budapest-Déli"
    assert item.critical_text == "14:32"
    assert _text(item) == "14:32 at Biatorbágy\nNext: 14:47"
    assert item.color == GREEN
    assert not item.sound
    assert item.relevance == 0.5
    # Nothing changed: nothing is sent.
    assert plan(_way(), memory) == []


def test_delay_change_of_threshold_sounds() -> None:
    memory = Memory()
    plan(_way(), memory)
    # On time -> +7: a change of at least the threshold sounds.
    item = _one(plan(_way(train=_late(7)), memory))
    assert item.sound
    assert item.critical_text == "14:39"
    assert _text(item) == "14:39 at Biatorbágy · +7 min\nNext: 14:47"
    assert item.color == RED
    # +8: below the threshold, updated silently.
    item = _one(plan(_way(train=_late(8)), memory))
    assert not item.sound
    # +9 is 2 more than the last sounded (+7): sounds.
    item = _one(plan(_way(train=_late(9)), memory))
    assert item.sound
    # Threshold option.
    item = _one(plan(_way(train=_late(11), delay_threshold=5), memory))
    assert not item.sound


def test_first_delay_is_silent_and_back_to_on_time_sounds() -> None:
    memory = Memory()
    # The first value seen is the silent baseline.
    assert not _one(plan(_way(train=_late(7)), memory)).sound
    # Back to on time (-7) sounds, a +1 change does not.
    assert _one(plan(_way(), memory)).sound
    assert not _one(plan(_way(train=_late(1)), memory)).sound
    # Late again by 2 compared with on time: sounds.
    assert _one(plan(_way(train=_late(2)), memory)).sound


def test_no_live_data() -> None:
    item = _one(plan(_way(live=False), Memory()))
    assert _text(item) == "14:32 at Biatorbágy · No live data\nNext: 14:47"
    assert item.color == WHITE
    assert item.relevance == 0.3


def test_arriving_at_station_shows_platform_with_sound() -> None:
    memory = Memory()
    plan(_way(train=_late(7, platform="3")), memory)
    item = _one(plan(_way(phase=STATION, train=_late(7, platform="3")), memory))
    assert item.sound
    # At the station the short status is the time and the platform.
    assert item.critical_text == "14:39 │ 3"
    assert _text(item) == "14:39 at Biatorbágy (Pl 3) · +7 min\nNext: 14:47"
    assert item.relevance == 0.8
    # A minute later: the same, silently.
    later = NOW + timedelta(minutes=1, seconds=1)
    items = plan(_way(phase=STATION, train=_late(7, platform="3"), now=later), memory)
    assert not any(isinstance(i, Notification) and i.sound for i in items)


def test_arriving_without_platform_is_silent() -> None:
    memory = Memory()
    plan(_way(), memory)
    item = _one(plan(_way(phase=STATION), memory))
    assert not item.sound
    assert item.critical_text == "14:32"
    assert _text(item) == "14:32 at Biatorbágy\nNext: 14:47"
    # The platform announced later: silent, added to the short status.
    item = _one(plan(_way(phase=STATION, train=replace(S12, platform="3")), memory))
    assert not item.sound
    assert item.critical_text == "14:32 │ 3"
    late = _one(plan(_way(phase=STATION, train=_late(7)), Memory(phase=STATION)))
    assert _text(late) == "14:39 at Biatorbágy · +7 min\nNext: 14:47"


def test_platform_change_at_station() -> None:
    memory = Memory()
    plan(_way(phase=STATION, train=replace(S12, platform="3")), memory)
    changed = replace(S12, platform="5", platform_changed=True)
    item = _one(plan(_way(phase=STATION, train=changed), memory))
    assert item.sound
    assert item.critical_text == "14:32 │ 5"
    assert item.icon == ICON_CHANGED
    assert item.color == AMBER
    assert item.relevance == 1.0
    assert _text(item) == "14:32 at Biatorbágy (Pl 5)\nPlatform changed: 5\nNext: 14:47"
    android = payload(item, android=True)["message"]
    assert '<font color="#FFC107">Pl 5</font>' in android
    # 3 minutes later: the time and the train icon again.
    later = NOW + timedelta(minutes=3, seconds=1)
    item = _one(plan(_way(phase=STATION, train=changed, now=later), memory))
    assert item.critical_text == "14:32 │ 5"
    assert item.color == GREEN
    assert not item.sound


def test_cancelled_at_station_sounds() -> None:
    memory = Memory()
    plan(_way(phase=STATION), memory)
    item = _one(plan(_way(phase=STATION, train=replace(S12, cancelled=True)), memory))
    assert item.sound
    assert item.icon == ICON_CANCELLED
    assert item.critical_text == "Cancelled"
    assert _text(item) == "Cancelled · 14:32 at Biatorbágy\nNext: 14:47"
    with_platform = replace(S12, cancelled=True, platform="4")
    item = _one(plan(_way(phase=STATION, train=with_platform), memory))
    android = payload(item, android=True)["message"]
    assert android.startswith('<b><font color="#F44336">Cancelled</font></b> · 14:32')
    assert _text(item).startswith("Cancelled · 14:32 at Biatorbágy (Pl 4)")


def test_next_train_same_line_updates_in_place_silently() -> None:
    memory = Memory()
    first = _one(plan(_way(train=_late(7)), memory))
    following = replace(S12, key="trip2|20261216", delay=0)
    item = _one(plan(_way(train=following), memory))
    assert item.tag == first.tag
    assert not item.sound


def test_other_line_clears_and_starts_new_item() -> None:
    memory = Memory()
    first = _one(plan(_way(), memory))
    items = plan(_way(train=replace(S12, key="trip3|20261216", line="G43")), memory)
    assert items[0] == Clear(first.tag)
    assert isinstance(items[1], Notification)
    assert items[1].title == "G43 to Budapest-Déli"


def test_idle_clears() -> None:
    memory = Memory()
    first = _one(plan(_way(), memory))
    assert plan(None, memory) == [Clear(first.tag)]
    assert memory.tag is None
    assert plan(None, memory) == []


def _ride(**changes: object) -> Situation:
    ride = RideView(
        key="trip1|20261216",
        line="S12",
        arrival=datetime(2026, 12, 16, 14, 58, tzinfo=TZ),
        delay=0,
        next_stop="Törökbálint",
        progress=8,
        progress_max=26,
    )
    return _way(phase=TRAIN, train=None, ride=replace(ride, **changes))  # type: ignore[arg-type]


def test_boarding_clears_station_item_and_starts_ride() -> None:
    memory = Memory()
    station = _one(plan(_way(phase=STATION), memory))
    items = plan(_ride(), memory)
    assert items[0] == Clear(station.tag)
    ride = items[1]
    assert isinstance(ride, Notification)
    assert ride.title == "S12 to Budapest-Kelenföld"
    assert ride.critical_text == "14:58"
    assert ride.icon == ICON_ON_TRAIN
    assert _text(ride) == "14:58 at Budapest-Kelenföld\nNext stop: Törökbálint"
    assert ride.progress == (8, 26)
    assert ride.relevance == 0.6


def test_ride_delay_change_sounds() -> None:
    memory = Memory()
    plan(_ride(delay=1), memory)
    item = _one(plan(_ride(delay=3, next_stop="Budaörs"), memory))
    # On the train a small change and the next stop are silent ...
    assert not item.sound
    assert not _one(plan(_ride(delay=2, next_stop="Budaörs"), memory)).sound
    # ... a delay grown by 10 minutes sounds.
    assert _one(plan(_ride(delay=12, next_stop="Budaörs"), memory)).sound
    assert not _one(plan(_ride(delay=13, next_stop="Budaörs"), memory)).sound
    item = _one(plan(_ride(delay=3, next_stop="Budaörs"), memory))
    assert not item.sound
    assert _text(item) == "14:58 at Budapest-Kelenföld · +3 min\nNext stop: Budaörs"
    assert payload(item, android=True)["message"].startswith(
        '<b><font color="#F44336">14:58</font></b> at Budapest-Kelenföld · '
    )
    assert item.color == RED


def test_tag_is_valid() -> None:
    tag = tag_for("kristof", ROUTE, "S12")
    assert tag.startswith("gtfs_commute_kristof_")
    long = tag_for("a" * 40, ROUTE, "36259162|20261216")
    assert len(long) <= MAX_TAG
    assert all(c.isalnum() or c in "_-" for c in long)


def test_payload_per_os() -> None:
    item = _one(plan(_way(train=_late(12)), Memory()))
    ios = payload(item, android=False, url="/lovelace/trains")
    assert ios["title"] == "S12 to Budapest-Déli"
    assert ios["message"] == "14:44 at Biatorbágy · +12 min\nNext: 14:47"
    assert ios["data"] == {
        "tag": item.tag,
        "live_update": True,
        "critical_text": "14:44",
        "notification_icon": "mdi:train",
        "notification_icon_color": RED,
        "silent": True,
        "relevance_score": 0.7,
        "url": "/lovelace/trains",
    }
    android = payload(item, android=True, url="/lovelace/trains")
    assert android["message"] == (
        '<b><font color="#F44336">14:44</font></b> at Biatorbágy · '
        '<b><font color="#F44336">+12 min</font></b>'
        "<br>Next: 14:47"
    )
    assert android["data"]["color"] == RED
    assert android["data"]["alert_once"] is True
    assert android["data"]["group"] == item.tag
    assert android["data"]["actions"] == [
        {"action": f"GTFS_COMMUTE_STOP_{item.tag}", "title": "Stop following"}
    ]
    assert "actions" not in ios["data"]
    assert android["data"]["clickAction"] == "/lovelace/trains"
    assert "progress" not in android["data"]
    # Without a status line the time gets its own line.
    on_time = _one(plan(_way(), Memory()))
    assert payload(on_time, android=True)["message"] == (
        '<b><font color="#4CAF50">14:32</font></b> at Biatorbágy<br>Next: 14:47'
    )
    assert payload(Clear("x"), android=True) == {
        "message": CLEAR,
        "data": {"tag": "x"},
    }


def test_ride_progress_style_on_android() -> None:
    item = _one(plan(_ride(stops=(0, 6, 6, 13, 26, 30)), Memory()))
    data = payload(item, android=True)["data"]
    assert data["progress"] == 8
    assert data["progress_max"] == 26
    # A segment per section between the stops in between, in the status colour.
    assert json.loads(data["progress_segments"]) == [
        {"length": 6, "color": GREEN},
        {"length": 7, "color": GREEN},
        {"length": 13, "color": GREEN},
    ]
    assert "progress_points" not in data
    assert "progress_tracker_icon" not in data
    ios = payload(item, android=False)["data"]
    assert "progress_segments" not in ios
    assert (ios["progress"], ios["progress_max"]) == (8, 26)
    assert ios["progress_bar_color"] == GREEN
    # Without live data: no colour.
    stale = _one(plan(replace(_ride(stops=(10,)), live=False), Memory()))
    segments = json.loads(payload(stale, android=True)["data"]["progress_segments"])
    assert segments == [{"length": 10}, {"length": 16}]
    assert "progress_bar_color" not in payload(stale, android=False)["data"]


def test_platform_after_the_place_on_the_way() -> None:
    train = replace(S12, platform="7", platform_changed=True)
    # On the way: the change in the text (amber, a line of its own), silently.
    memory = Memory()
    plan(_way(train=replace(S12, platform="6")), memory)
    item = _one(plan(_way(train=train), memory))
    assert not item.sound
    assert item.icon != ICON_CHANGED
    assert item.critical_text == "14:32 │ 7"
    assert _text(item) == "14:32 at Biatorbágy (Pl 7)\nPlatform changed: 7\nNext: 14:47"
    assert payload(item, android=True)["message"] == (
        '<b><font color="#4CAF50">14:32</font></b> at Biatorbágy '
        '(<b><font color="#FFC107">Pl 7</font></b>)<br>'
        '<b><font color="#FFC107">Platform changed: 7</font></b><br>Next: 14:47'
    )
    # Arriving later: the platform as on arrival, the change is not told again.
    item = _one(plan(_way(phase=STATION, train=train), memory))
    assert item.sound
    assert item.critical_text == "14:32 │ 7"
    assert item.icon != ICON_CHANGED
    # At the station: amber, and a line of its own.
    item = _one(plan(_way(phase=STATION, train=train), Memory(phase=STATION)))
    assert _text(item) == "14:32 at Biatorbágy (Pl 7)\nPlatform changed: 7\nNext: 14:47"
    android = payload(item, android=True)["message"]
    assert android.startswith(
        '<b><font color="#4CAF50">14:32</font></b> at Biatorbágy '
        '(<b><font color="#FFC107">Pl 7</font></b>)<br>'
        '<b><font color="#FFC107">Platform changed: 7</font></b><br>Next: 14:47'
    )


def test_waiting_delay_drop_sounds() -> None:
    memory = Memory()
    plan(_way(train=_late(8)), memory)
    item = _one(plan(_way(train=_late(3)), memory))
    assert item.sound


def test_train_without_live_data_is_not_green() -> None:
    # The feed is fresh, but says nothing about this train yet (not started,
    # no delay): no "on time" colours, no "No live data" either.
    train = replace(S12, live=False)
    item = _one(plan(_way(train=train), Memory()))
    assert item.color == WHITE
    assert item.time_color is None
    assert _text(item) == "14:32 at Biatorbágy\nNext: 14:47"
    ride = _one(plan(_ride(live=False), Memory()))
    assert ride.color == WHITE
    assert ride.time_color is None


def test_usual_platform_then_a_change_warns() -> None:
    # The usual platform is shown before the feed gives one ...
    memory = Memory()
    item = _one(plan(_way(phase=STATION, train=replace(S12, platform="7")), memory))
    assert _text(item).startswith("14:32 at Biatorbágy (Pl 7)")
    # ... and a different one from the feed is a change: told once.
    changed = replace(S12, platform="6", platform_changed=True)
    item = _one(plan(_way(phase=STATION, train=changed), memory))
    assert item.sound
    assert item.icon == ICON_CHANGED
    later = NOW + timedelta(seconds=30)
    items = plan(_way(phase=STATION, train=changed, now=later), memory)
    assert not any(isinstance(i, Notification) and i.sound for i in items)


def test_changed_platform_known_on_a_new_train_is_not_a_change_event() -> None:
    memory = Memory(phase=STATION)
    changed = replace(S12, platform="6", platform_changed=True)
    plan(_way(phase=STATION, train=replace(S12, key="trip0|20261216")), memory)
    item = _one(plan(_way(phase=STATION, train=changed), memory))
    assert not item.sound
    assert item.icon != ICON_CHANGED
    assert "Platform changed: 6" in _text(item)


def test_departed_train_is_grey_and_silent() -> None:
    memory = Memory()
    plan(_way(phase=STATION, train=replace(S12, platform="10")), memory)
    gone = replace(S12, platform="10", departed=True)
    item = _one(plan(_way(phase=STATION, train=gone), memory))
    assert not item.sound
    assert item.color == GREY
    assert item.time_color == GREY
    assert _text(item) == "14:32 at Biatorbágy (Pl 10) · Departed\nNext: 14:47"
