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
| `platform_changed` | The platform differs from the one first given |
| `cancelled`, `realtime` | |
| `trip_id`, `service_date` | Identify the train |

The sensor also has `realtime_status`, `realtime_updated`,
`fast_refresh_until` and `normal_interval` of its feed, for the card.

Per feed: **Fast refresh** switch, a **Travel** sensor per followed person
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
| `on_train` | Left the station heading for the arrival station when one of the route's trains left; until it arrives (expected arrival + 10 minutes) |

Attributes: `route`, `origin`, `destination`, `distance` (metres to the
departure station; on a train to the arrival station), `since`, and `train`
(the departure, as in the route sensor) while on a train. Both radii are set
per route (**Reconfigure** on the route). Approaching ends after 20 minutes
without getting closer. While anyone is not `idle`, fast refresh is kept on.

`on_train` is an estimate from positions and train times; a car leaving the
station towards the arrival station as a train leaves looks the same.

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
count: 5                  # trains shown
hide_within: 0            # hide trains leaving within this many minutes
past_minutes: 60          # earlier trains per tap on Earlier
fast_while_visible: true  # keep fast refresh on while the card is on screen
refresh_button: true      # top right: start or stop fast refresh
compact: false            # only the next train
```

Colours come from the Home Assistant theme, except the line badge, which uses
the line's colours from the timetable. In the footer **Later** shows more
trains with each tap, **Earlier** the trains that left, and the reset button
in the middle goes back to the default view.

With several routes, tap the icon for the next route, or the title for the list.
With `follow_location` the card shows the route of the person's **Travel**
sensor (approaching, at the station or on a train) and the first route
otherwise; a route chosen by hand stays until the travel state changes, the
reset button or a reload. On a train, its row is highlighted with
*On board · <arrival station> at <time>*. A card with `entity:` (before 0.5)
still works as a single route.

## Actions

- `gtfs_commute.fast_refresh`: as the switch; optional `config_entry_id` or
  `entity_id` (a route's sensor), `duration` (minutes; `0` turns it off) and
  `extend` (only lengthen a running fast refresh).
- `gtfs_commute.get_departures`: the departures of a route in a time window.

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
