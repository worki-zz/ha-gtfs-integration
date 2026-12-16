# GTFS Commute

The trains of **your routes** in Home Assistant: every direct train from one
station to another, whatever its line, with realtime delays, platforms and
cancellations. No picking between lines and directions.

Built on GTFS and GTFS-RT. The first provider preset is **MÁV** (MÁV, GYSEV,
HÉV in Hungary).

> Status: 0.2: data, setup in the UI and fast refresh. The card and proximity
> follow; see [BACKLOG.md](BACKLOG.md).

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
| `train`, `line`, `color`, `headsign` | For example `4425 személyvonat`, `S12`, `00A0E3`, `Budapest-Déli` |
| `platform` | When the provider has assigned it |
| `cancelled`, `realtime` | |

Per feed: **Fast refresh** switch, and (diagnostic) **Realtime status**,
**Realtime updated**, **Timetable published**.

## Fast refresh

Normally realtime data is downloaded every 5 minutes. The **Fast refresh**
switch downloads at once, then every 15 seconds, and turns off after 60 minutes.
Turning it on again while it is on starts the 60 minutes again, so an automation
can keep it on (for example while you are near the station). The intervals and
the length are set with the feed's **Configure** button.

## Actions

- `gtfs_commute.fast_refresh`: as the switch; optional `config_entry_id` and
  `duration` (minutes).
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
