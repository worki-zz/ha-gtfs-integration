# GTFS Commute

The trains of **your routes** in Home Assistant: every direct train from one
station to another, whatever its line, with realtime delays, platforms and
cancellations. No picking between lines and directions.

Built on GTFS and GTFS-RT. The first provider preset is **MÁV** (MÁV, GYSEV,
HÉV in Hungary).

> Status: 0.3: data, setup in the UI, fast refresh and the dashboard card.
> Proximity follows; see [BACKLOG.md](BACKLOG.md).

## Installation

1. HACS → ⋮ → Custom repositories → add this repository as *Integration*.
2. Download **GTFS Commute** and restart Home Assistant.
3. Settings → Devices & services → Add integration → **GTFS Commute**.

## Setup

1. Choose the provider and enter your API key. For MÁV, request a key at the
   MÁV-Csoport open data portal; it is sent in the `X-API-Key` header.
2. On the integration's page, use **Add route** for each route: the departure
   and the arrival station, as written in the timetable (for example
   `Budapest-Kelenföld`).

The first timetable download and extraction runs in the background and can take
a minute.

## Entities

Per route, **Next departure** (timestamp): the expected departure of the next
train that runs. Its `departures` attribute lists the next trains (5 by
default, set per route):

| Key | Meaning |
| --- | --- |
| `scheduled_departure`, `expected_departure` | At the departure station |
| `scheduled_arrival`, `expected_arrival` | At the arrival station |
| `delay`, `arrival_delay` | Minutes; `null` without realtime data |
| `train`, `line`, `color`, `text_color`, `headsign` | For example `4425 személyvonat`, `S12`, `00A0E3`, `FFFFFF`, `Budapest-Déli` |
| `platform` | When the provider has assigned it |
| `platform_changed` | The platform differs from the one first given, or from the usual one |
| `usual_platform` | The platform this train (same number, same station) left from on at least 90% of the last 30 days, with at least 3 days known |
| `cancelled`, `realtime` | |
| `trip_id`, `service_date` | Identify the train |

The sensor also has `realtime_status`, `realtime_updated`,
`fast_refresh_until` and `normal_interval` of its feed, for the card, and
`average_delay`: the median delay (minutes) of the route's trains, every
line, that left in the last hour or leave in the next 30 minutes with
realtime data (`null` with fewer than 2 such trains; `average_delay_trains`
says how many).

A train keeps its last realtime state (delay, platform, cancellation) for 24
hours after it left, also over a restart, so departed trains still show it.

Per feed: **Fast refresh** switch, a **Travel** sensor per tracked person
(see below), and (diagnostic) **Realtime status**,
**Realtime updated**, **Timetable published**.

## Fast refresh

Normally realtime data is downloaded every 5 minutes. The **Fast refresh**
switch downloads at once, then every 15 seconds, and turns off after 60 minutes.
Turning it on again while it is on starts the 60 minutes again, so an automation
can keep it on (for example while you are near the station). The intervals and
the length are set with the feed's **Configure** button.

## Travel state

On the feed's **Configure** page, choose the people to follow (`person`
entities with a location, for example from the Companion app). Each gets a
**Travel** sensor:

| State | When |
| --- | --- |
| `idle` | None of the below |
| `approaching` | Getting closer to a route's departure station, within its approaching radius (3 km by default) |
| `at_station` | Within a route's station radius (500 m by default) of its departure station |
| `on_train` | Within 5 minutes of leaving the station, two positions in a row at least 300 m along the track of one of the route's trains that left then (expected from 15 minutes before) and within 1.5 km of where its expected times put it (without live data: not ahead of it), within 500 m of the track; until it arrives (in the arrival station's radius from the expected arrival; at the latest expected arrival + 15 minutes) or is more than 500 m off its track, or two positions in a row do not fit where the train is. The track is the feed's shape (`shapes.txt`), else the line through the stops |

Attributes: `route`, `origin`, `destination`, `distance` (metres to the
departure station; on a train to the arrival station), `since`, and `train`
(the departure, as in the route sensor) while on a train. Both radii are set
per route (**Reconfigure** on the route). Approaching ends after 20 minutes
without getting closer. While anyone is not `idle`, fast refresh is kept on.

`on_train` is an estimate from positions and train times; a car leaving the
station towards the arrival station as a train leaves looks the same.

The sensor's `nearest` attribute names the route (`origin`, `destination`)
whose origin station is the nearest to the person's last position.
The sensor's `following` attribute names the train the person follows
(`trip_id`, `service_date`); the card highlights that train like the one they
are on.

## Live notifications

People with **Live notifications** on in their settings (on by default) get a Live Activity (iOS) or a Live Update (Android 16+) on their
Companion app while they travel. Their phones are found from the person's
device trackers; nothing else to set up.

| Phase | Title | Short status | Message |
| --- | --- | --- | --- |
| Approaching | *S12 to Budapest-Déli* (the train's terminus) | departure time and platform, e.g. *14:44 │ 3* | *14:44 at Biatorbágy (Pl 3) · +12 min* / *Next: 14:47* |
| At the station | same | same, e.g. *14:39 │ 5* | *14:39 at Biatorbágy (Pl 5) · +7 min* / *Platform changed: 5* / *Next: 14:47* |
| On the train | *S12 to Budapest-Kelenföld* | arrival time | *22:38 at Budapest-Kelenföld · +3 min* / *Next stop: Budaörs* (progress bar, green / red with live data; on Android broken at each stop; needs a recent Companion app) |

Only the expected times are shown, never the scheduled ones (except with
*No live data*, when the realtime data is older than the normal interval plus
a minute). The icon is green on time, red late, amber after a platform change;
a train the feed says nothing about yet (not started, no delay) is shown
without colours. Without a platform from the feed the train's usual platform
is shown; a different one from the feed counts as a change. A changed
platform is marked in the text on the way too, silently.
A sound plays when the delay changes by at least the route's **Delay change
that sounds** (2 minutes by default, 10 minutes on the train; up or down, also back to on time; the first value seen is silent), on a
platform change at the station, a cancellation at the station, and on arriving at the
station once the platform is known. The next train of the same line updates
the item in place; a train is given up **Missed train after** minutes (2 by
default) after it left. Boarding replaces the item with the train's; it is
removed when you get off at the arrival station (not before the expected arrival), two minutes after the expected arrival, or on leaving the area; for 15 minutes after getting off no waiting notification starts at that station. A notification left on the phone by a restart is cleared. A tap opens the feed's
**Notification opens** dashboard path.

Turning the follow off (the bell on the card, or **Stop following** on the
Android notification; iOS Live Activities take no buttons) keeps it off for
that route until you board a train, are at another route's station, or are
away from it for 30 minutes.

### Person settings

The feed's **Configure** button shows, after the first page, one page per
tracked person:

| Setting | What it does |
| --- | --- |
| **Live notifications** | Live notifications on the Companion app (on by default) |
| **Show as nearest** | Routes the card's default view picks when their station is the nearest |
| **Station notification** | Routes notified while approaching and at the station |
| **Ride notification** | Routes notified from boarding to arrival |
| **Pause follow when sensor is on** | Any number of entities, for example a car presence sensor |
| **Pause follow in zones** | For example Home |

Every route is ticked by default, a new route too. While a pause is on, the
Travel sensor stays `idle`; a follow started by hand still works. A route
with only the ride ticked, for example Budapest-Kelenföld →
Budapest-Déli, is followed only on the train; at a station with several routes the station notification comes
from one that has it. Leaving a station checks every route from it: the
train whose track you are on counts, also the same train going on after
your arrival station.

The first line is the time, where it applies and the status (delay,
platform) on one line. On Android the time is bold and green on time / red
late, because the short status only shows in the status bar.

To get them away from the station, tap the bell at the top right of the card
(the route's next trains, as at the station; filled while on) or call
`gtfs_commute.follow_route`, or tap **Follow this train** in a
train's details on the card: until it leaves your origin station you wait
for that train (as at the station), wherever you are; once it left, it is
shown as if you were on it (its arrival where you get off, next stop,
progress).

The automatic notifications count as following too: near or at the station
the card's bell is filled, on board the train's details show *Following*.
Turning it off there (or `follow_route` with `duration: 0`) clears that
notification until your situation changes (you leave the station, board or
get off).

## Card

The **GTFS Commute** card is in the dashboard's card picker; nothing to add
by hand. Add one or more routes (their Next departure sensors); the rest is
optional.

```yaml
type: custom:gtfs-commute-card
routes:                   # the first one is the default
  - entity: sensor.biatorbagy_budapest_kelenfold_next_departure
    title: Biatorbágy     # default: the route device's name
    color: purple         # avatar colour; any HA colour name or CSS colour
  - entity: sensor.budapest_deli_biatorbagy_next_departure
follow_location: true     # show the route the person travels on
person: person.kristof    # default: the logged-in user's person
highlight_color: primary  # background of the train the person is on
train_color: blue        # the train and its travelled line in train details
count: 5                  # trains shown
hide_within: 0            # hide trains leaving within this many minutes
past_minutes: 60          # earlier trains per tap on Earlier
fast_while_visible: true  # keep fast refresh on while the card is on screen
refresh_button: true      # top right: start or stop fast refresh
compact: false            # only the next train
```

The header shows the route's average delay (*Average +6 min*) when it is
at least 5 minutes; the latest trains weigh most. Before the provider assigns a platform, the train's usual
platform is shown in plain colours (green: from realtime data, amber:
changed).

Colours come from the Home Assistant theme, except the line badge, which uses
the line's colours from the timetable. In the footer **Later** shows more
trains with each tap, **Earlier** the trains that left, and the reset button
in the middle goes back to the default view.

Tap a train for its details: its stops from the one before where you board to
where you get off (a single earlier or later stop is shown too; with more than
5 stops in between, runs of 3 or more are folded, keeping the train's last and
next stop; more with a tap), expected times, platforms and where the train is now, and
**Follow this train**. **Later** and **Earlier** reach 24 hours ahead and back.

With several routes, tap the icon for the next route, or the title for the list.
With `follow_location` the card shows the route of the person's **Travel**
sensor (approaching, at the station or on a train), otherwise the route whose
origin station is the nearest to the person (the first route without a
position). While the person follows a station (the bell) or a train, the
card shows that route instead, wherever the person is (on a train, the
train's route still wins); a route chosen by hand stays until the travel state changes, the
reset button or a reload. On a train, its row is highlighted with
*On board · <arrival station> at <time>*. A card with `entity:` (before 0.5)
still works as a single route.

## Actions

- `gtfs_commute.fast_refresh`: as the switch; optional `config_entry_id` or
  `entity_id` (a route's sensor), `duration` (minutes; `0` turns it off) and
  `extend` (only lengthen a running fast refresh).
- `gtfs_commute.get_departures`: the departures of a route in a time window.
- `gtfs_commute.follow_route`: live notifications of a route's next trains for
  `duration` minutes (60 by default; `0` stops, also the automatic one of the
  moment), to `person` or the user who
  calls it, wherever they are. With `trip_id` and `service_date` (of a
  departure) that train, as if on board, until it arrives. Also keeps fast refresh on.
- `gtfs_commute.get_train`: every stop of one train (`entity_id`, `trip_id`,
  `service_date`), with realtime times and platforms, where the route boards
  and alights, and whether the person follows it.

```yaml
action: gtfs_commute.get_departures
data:
  entity_id: sensor.biatorbagy_budapest_kelenfold_next_departure
  before: 30    # also the trains of the last 30 minutes
  after: 1440   # and of the next 24 hours
response_variable: result
```

## How it treats the provider

- One realtime download serves every route, every 5 minutes (15 seconds in
  fast refresh).
- Requests with one key are at least 11 seconds apart (MÁV allows 10).
- The timetable ZIP is downloaded only when the provider's last-modified date
  changed, checked at 03:10, and never more than 3 times an hour.
