"""Live train notifications: what a person's phone shows, and when it sounds.

Pure Python without Home Assistant imports. ``plan`` takes what a person is
doing now (a ``Situation``) and what was sent before (their ``Memory``) and
returns the notifications to send or clear. ``payload`` turns one of them
into the data of a Companion app ``notify`` call for iOS (Live Activity) or
Android (Live Update).

One item (tag) per person and phase: before boarding it follows the line,
so the next train of the same line updates it in place; on the train it
follows the trip.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
import hashlib
import html
import itertools
import json
import re
from typing import Any

WAY = "way"
STATION = "station"
TRAIN = "train"

GREEN = "#4CAF50"
RED = "#F44336"
AMBER = "#FFC107"
WHITE = "#FFFFFF"

ICON_TRAIN = "mdi:train"
ICON_CHANGED = "mdi:swap-horizontal"
ICON_CANCELLED = "mdi:cancel"
ICON_ON_TRAIN = "mdi:seat-passenger"

# "Pl N" in the short status after arriving at the station ...
ARRIVAL_PLATFORM = timedelta(minutes=1)
# ... and after a platform change.
CHANGED_PLATFORM = timedelta(minutes=3)

CHANNEL = "Train updates"
TAG_PREFIX = "gtfs_commute"
MAX_TAG = 64
CLEAR = "clear_notification"

# Text styles of message parts (rendered in colour on Android).
DELAY = "delay"
PLATFORM = "platform"
CHANGED = "changed"
CANCELLED = "cancelled"

type Part = tuple[str, str | None]
type Line = tuple[Part, ...]


@dataclass(slots=True, frozen=True)
class TrainView:
    """The train a person waits for (before boarding)."""

    key: str
    line: str
    headsign: str  # where the train goes
    departure: datetime  # local; expected, or scheduled without live data
    delay: int  # minutes
    platform: str | None
    platform_changed: bool
    cancelled: bool


@dataclass(slots=True, frozen=True)
class RideView:
    """The train a person is on."""

    key: str
    line: str
    arrival: datetime  # local; at the person's destination
    delay: int  # minutes, at the destination
    next_stop: str | None
    progress: int  # minutes since the departure
    progress_max: int  # minutes from the departure to the arrival
    # Minutes from the departure to each stop in between (Android 16 shows a
    # point per stop on the progress bar).
    stops: tuple[int, ...] = ()


@dataclass(slots=True, frozen=True)
class Situation:
    """What a person is doing now, for the notification."""

    person: str  # slug of the person entity
    route: str  # route (subentry) id
    phase: str  # WAY, STATION or TRAIN
    origin: str
    destination: str
    live: bool  # realtime data is fresh
    now: datetime
    train: TrainView | None = None
    next_departure: datetime | None = None  # local, the train after ``train``
    ride: RideView | None = None
    delay_threshold: int = 2  # minutes; a larger delay change sounds


@dataclass(slots=True, frozen=True)
class Notification:
    """One notification to send (start or update)."""

    tag: str
    title: str
    lines: tuple[Line, ...]
    critical_text: str
    icon: str
    color: str
    relevance: float
    sound: bool
    progress: tuple[int, int] | None = None
    # Positions (minutes) of the stops in between on the progress bar.
    progress_stops: tuple[int, ...] = ()
    # The time, first in bold on Android (where the short status only shows
    # in the status bar), before the first line when that is a status line.
    time: str = ""
    status_line: bool = False
    # Where the time applies (" at Biatorbágy"): the time and this start the
    # first line on both systems, followed by the status line if there is one.
    time_place: str = ""
    # Colour of the time on Android (green on time, red late); None: plain.
    time_color: str | None = None
    # Platform after the place (" (Pl 7)"), amber on Android when changed.
    platform: str | None = None
    platform_changed: bool = False

    def content(self) -> tuple[Any, ...]:
        """Return what the person sees, to skip sending the same again."""
        return (
            self.tag,
            self.title,
            self.lines,
            self.critical_text,
            self.icon,
            self.color,
            self.relevance,
            self.progress,
            self.progress_stops,
            self.time,
            self.status_line,
            self.time_place,
            self.time_color,
            self.platform,
            self.platform_changed,
        )


@dataclass(slots=True, frozen=True)
class Clear:
    """Remove the item with this tag."""

    tag: str


@dataclass(slots=True)
class Memory:
    """What was sent to a person; ``plan`` updates it."""

    tag: str | None = None
    phase: str | None = None
    train: str | None = None
    content: tuple[Any, ...] | None = None
    delay: int | None = None  # minutes, the last delay that sounded
    platform: str | None = None
    cancelled: bool = False
    short: str | None = None  # "Pl N" instead of the time ...
    short_until: datetime | None = None  # ... until then
    changed_until: datetime | None = None  # platform change icon until then


def tag_for(person: str, route: str, item: str) -> str:
    """Return the notification tag of an item (letters, digits, _ and -)."""
    route_hash = hashlib.sha1(route.encode()).hexdigest()[:8]
    tag = re.sub(r"[^A-Za-z0-9_-]", "_", f"{TAG_PREFIX}_{person}_{route_hash}_{item}")
    if len(tag) > MAX_TAG:
        digest = hashlib.sha1(tag.encode()).hexdigest()[:24]
        tag = f"{TAG_PREFIX}_{digest}"
    return tag


def _hhmm(value: datetime) -> str:
    return value.strftime("%H:%M")


def plan(situation: Situation | None, memory: Memory) -> list[Notification | Clear]:
    """Return what to send for ``situation``; ``memory`` is updated."""
    out: list[Notification | Clear] = []
    tag = _tag(situation)
    if memory.tag is not None and memory.tag != tag:
        out.append(Clear(memory.tag))
        _reset(memory)
        memory.tag = None
    if situation is None or tag is None:
        _reset(memory)
        memory.phase = None
        return out
    if memory.tag is None:
        _reset(memory)
    memory.tag = tag
    if situation.phase == TRAIN:
        notification = _ride(situation, memory, tag)
    else:
        notification = _waiting(situation, memory, tag)
    memory.phase = situation.phase
    if notification.sound or notification.content() != memory.content:
        memory.content = notification.content()
        out.append(notification)
    return out


def _tag(situation: Situation | None) -> str | None:
    if situation is None:
        return None
    if situation.phase == TRAIN:
        if situation.ride is None:
            return None
        return tag_for(situation.person, situation.route, situation.ride.key)
    if situation.train is None:
        return None
    train = situation.train
    return tag_for(situation.person, situation.route, f"{train.line}_{train.headsign}")


def _reset(memory: Memory) -> None:
    memory.train = None
    memory.content = None
    memory.delay = None
    memory.platform = None
    memory.cancelled = False
    memory.short = None
    memory.short_until = None
    memory.changed_until = None


def _delay_sounds(memory: Memory, delay: int, threshold: int) -> bool:
    """Return whether a delay change is worth a sound; keep the baseline."""
    if memory.delay is None or memory.delay == 0:
        # The first delay is silent.
        memory.delay = delay
        return False
    if abs(delay - memory.delay) >= threshold:
        memory.delay = delay
        return True
    return False


# On the train only a delay growing by this many minutes sounds.
RIDE_DELAY_SOUND = 10


def _ride_delay_sounds(memory: Memory, delay: int) -> bool:
    """On the train: silent, unless the delay grew by RIDE_DELAY_SOUND."""
    if memory.delay is None or delay < memory.delay:
        memory.delay = delay
        return False
    if delay - memory.delay >= RIDE_DELAY_SOUND:
        memory.delay = delay
        return True
    return False


def _delay_part(delay: int) -> Line:
    return ((f"+{delay} min", DELAY), (" delay", None))


def _waiting(situation: Situation, memory: Memory, tag: str) -> Notification:
    """Before boarding: on the way to the station or at the station."""
    train = situation.train
    assert train is not None
    now = situation.now
    at_station = situation.phase == STATION
    sound = False

    if memory.train != train.key:
        # Another train of the same line: quietly follow it.
        memory.train = train.key
        memory.delay = None
        memory.platform = train.platform if situation.live else None
        memory.cancelled = train.cancelled
        memory.short = None
        memory.short_until = None
        memory.changed_until = None
        if situation.live:
            _delay_sounds(memory, train.delay, situation.delay_threshold)
        if at_station and memory.phase != STATION and train.platform:
            memory.short = f"Pl {train.platform}"
            memory.short_until = now + ARRIVAL_PLATFORM
            sound = True
    elif situation.live:
        if at_station and memory.phase != STATION and train.platform:
            # Arrived at the station with the platform known.
            memory.short = f"Pl {train.platform}"
            memory.short_until = now + ARRIVAL_PLATFORM
            sound = True
        if (
            train.platform
            and memory.platform
            and train.platform != memory.platform
            and at_station
        ):
            memory.short = f"Pl {train.platform}"
            memory.short_until = now + CHANGED_PLATFORM
            memory.changed_until = now + CHANGED_PLATFORM
            sound = True
        if train.platform:
            memory.platform = train.platform
        if train.cancelled and not memory.cancelled and at_station:
            sound = True
        memory.cancelled = train.cancelled
        if not train.cancelled and _delay_sounds(
            memory, train.delay, situation.delay_threshold
        ):
            sound = True

    title = f"{train.line} to {train.headsign}"
    next_line: Line = (
        ((f"Next: {_hhmm(situation.next_departure)}", None),)
        if situation.next_departure
        else ()
    )
    if not situation.live:
        return Notification(
            tag=tag,
            title=title,
            lines=_lines((("No live data", None),), next_line),
            critical_text=_hhmm(train.departure),
            icon=ICON_TRAIN,
            color=WHITE,
            relevance=0.3,
            sound=False,
            time=_hhmm(train.departure),
            status_line=True,
            time_place=f" at {situation.origin}",
        )
    if train.cancelled:
        return Notification(
            tag=tag,
            title=title,
            lines=_lines(
                (
                    ("Cancelled", CANCELLED),
                    (f" · {train.line} {_hhmm(train.departure)}", None),
                ),
                next_line,
            ),
            critical_text="Cancelled",
            icon=ICON_CANCELLED,
            color=RED,
            relevance=1.0,
            sound=sound,
        )

    late = train.delay >= 1
    delay = _delay_part(train.delay) if late else ()
    # The platform itself is on the first line after the place ("(Pl 7)").
    changed_platform = bool(at_station and train.platform and train.platform_changed)
    first: Line = delay
    # A changed platform also gets a line of its own, before "Next".
    changed_line: Line = (
        ((f"Platform changed: {train.platform}", CHANGED),) if changed_platform else ()
    )
    lines = _lines(first, changed_line, next_line)

    changed = memory.changed_until is not None and now < memory.changed_until
    showing_short = memory.short_until is not None and now < memory.short_until
    relevance = (1.0 if changed else 0.8) if at_station else (0.7 if late else 0.5)
    return Notification(
        tag=tag,
        title=title,
        lines=lines,
        critical_text=(
            memory.short if showing_short and memory.short else _hhmm(train.departure)
        ),
        icon=ICON_CHANGED if changed else ICON_TRAIN,
        color=AMBER if changed else (RED if late else GREEN),
        relevance=relevance,
        sound=sound,
        time=_hhmm(train.departure),
        status_line=bool(first),
        time_place=f" at {situation.origin}",
        time_color=RED if late else GREEN,
        platform=train.platform,
        platform_changed=changed_platform,
    )


def _lines(*lines: Line) -> tuple[Line, ...]:
    return tuple(line for line in lines if line)


def _ride(situation: Situation, memory: Memory, tag: str) -> Notification:
    """On the train."""
    ride = situation.ride
    assert ride is not None
    sound = False
    if memory.train != ride.key:
        memory.train = ride.key
        memory.delay = None
        if situation.live:
            _ride_delay_sounds(memory, ride.delay)
    elif situation.live and _ride_delay_sounds(memory, ride.delay):
        sound = True
    late = situation.live and ride.delay >= 1
    first: Line = (
        _delay_part(ride.delay)
        if late
        else (("No live data", None),)
        if not situation.live
        else ()
    )
    stop: Line = ((f"Next stop: {ride.next_stop}", None),) if ride.next_stop else ()
    color = WHITE if not situation.live else (RED if late else GREEN)
    return Notification(
        tag=tag,
        title=f"{ride.line} to {situation.destination}",
        lines=_lines(first, stop),
        critical_text=_hhmm(ride.arrival),
        icon=ICON_ON_TRAIN,
        color=color,
        relevance=0.7 if late else 0.6,
        sound=sound,
        progress=(
            max(0, min(ride.progress, ride.progress_max)),
            max(ride.progress_max, 1),
        ),
        time=_hhmm(ride.arrival),
        status_line=bool(first),
        progress_stops=tuple(
            sorted({minute for minute in ride.stops if 0 < minute < ride.progress_max})
        ),
        time_place=f" at {situation.destination}",
        time_color=None if not situation.live else (RED if late else GREEN),
    )


# --- payload ----------------------------------------------------------------


def _text(lines: tuple[Line, ...]) -> str:
    return "\n".join("".join(text for text, _style in line) for line in lines)


_HTML_STYLE = {
    DELAY: '<b><font color="{red}">{text}</font></b>',
    CANCELLED: '<b><font color="{red}">{text}</font></b>',
    CHANGED: '<b><font color="{amber}">{text}</font></b>',
    PLATFORM: "<b>{text}</b>",
}


def _html(item: Notification) -> str:
    def part(text: str, style: str | None) -> str:
        escaped = html.escape(text, quote=False)
        if style is None:
            return escaped
        return _HTML_STYLE[style].format(red=RED, amber=AMBER, text=escaped)

    lines = ["".join(part(t, s) for t, s in line) for line in item.lines]
    if item.time:
        time = html.escape(item.time)
        if item.time_color:
            time = f'<font color="{item.time_color}">{time}</font>'
        time = f"<b>{time}</b>" + html.escape(item.time_place, quote=False)
        if item.platform:
            platform = html.escape(f"Pl {item.platform}", quote=False)
            if item.platform_changed:
                platform = _HTML_STYLE[CHANGED].format(
                    red=RED, amber=AMBER, text=platform
                )
            time += f" ({platform})"
        if item.status_line and lines:
            lines[0] = f"{time} · {lines[0]}"
        else:
            lines.insert(0, time)
    return "<br>".join(lines)


def _progress_style(item: Notification) -> dict[str, Any]:
    """Android 16 progress style: a plain bar broken at each stop in between.

    One segment per section between stops; with live data in the status
    colour (green / red; the part still ahead is faded by Android), without
    it in the default colour. No icons. Ignored by Companion apps without
    progress style support, which then show the plain bar.
    """
    assert item.progress is not None
    total = item.progress[1]
    edges = [0, *item.progress_stops, total]
    segments: list[dict[str, Any]] = []
    for start, end in itertools.pairwise(edges):
        segment: dict[str, Any] = {"length": end - start}
        if item.time_color:
            segment["color"] = item.color
        segments.append(segment)
    return {"progress_segments": json.dumps(segments)}


def payload(
    item: Notification | Clear, android: bool, url: str | None = None
) -> dict[str, Any]:
    """Return the ``notify.mobile_app_*`` data of a notification."""
    if isinstance(item, Clear):
        return {"message": CLEAR, "data": {"tag": item.tag}}
    data: dict[str, Any] = {
        "tag": item.tag,
        "live_update": True,
        "critical_text": item.critical_text,
        "notification_icon": item.icon,
    }
    if android:
        data |= {
            "color": item.color,
            "alert_once": not item.sound,
            "channel": CHANNEL,
            "importance": "high",
            "sticky": True,
        }
        if item.progress is not None:
            data["progress"], data["progress_max"] = item.progress
            data |= _progress_style(item)
        if url:
            data["clickAction"] = url
        message = _html(item)
    else:
        data |= {
            "notification_icon_color": item.color,
            "silent": not item.sound,
            "relevance_score": item.relevance,
        }
        if item.progress is not None:
            # Newer Companion apps show the bar under the message; the time
            # (critical_text) keeps its place in the island.
            data["progress"], data["progress_max"] = item.progress
            if item.time_color:
                data["progress_bar_color"] = item.color
        if url:
            data["url"] = url
        message = _text(item.lines)
        if item.time_place:
            place = item.time + item.time_place
            if item.platform:
                place += f" (Pl {item.platform})"
            if item.status_line and message:
                message = f"{place} · {message}"
            else:
                message = f"{place}\n{message}" if message else place
    return {"title": item.title, "message": message or item.title, "data": data}
