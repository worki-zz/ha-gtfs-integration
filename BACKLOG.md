# Backlog

Ideas and features deferred to a later phase or to after 1.0. A new item goes
to Low unless a priority is agreed for it.

## Planned phases

| Phase | Content |
| --- | --- |
| 0.1 | Data layer: timetable and realtime, request spacing, route sensors, feed status, minimal setup |
| 0.2 | Setup in the UI: station picker, intervals, number of departures, fast mode switch with timer |
| 0.3 | Route card (Lit) and its editor; fast refresh while the card is visible |
| 0.4 | Travel state per person (approaching, at the station, on a train); fast refresh while travelling |
| 0.5 | Location-dependent card (`person: auto`: the logged-in user's route or train) |
| 0.6 | Following trains, notifications sent by the integration (Live Activities / Live Updates) |
| 1.0 | Release and README |

## Medium priority

### Service alerts
*Area: Data.* Read `Alerts.pb` and attach the alerts (track closures, replacement buses) to the routes they affect. *(Kristóf, 2026-12-16)*

## Low priority

### Follow button on the card

A button on the card that calls `gtfs_commute.follow_route` for the route on
screen (the action exists since 0.6).

### Average delay of a line
*Area: Data.* Collect the realtime delays per line and time of day, and show an estimate for a train that has no realtime data yet. Not trivial: needs a sound statistic. *(Kristóf, 2026-12-16)*

### Location-dependent card
*Area: Card.* The card shows the route that fits where the user is (for example at home: the morning route; at work: the way back). Planned for 0.5, per person (the logged-in user). *(Kristóf, 2026-12-16)*

### Platform statistics
*Area: Data.* Which platform a train usually leaves from, from the platform log, shown while the provider has not assigned one yet. `platform_code` in `stops.txt` only maps a stop id to its number; the history has to come from the realtime feed. *(Kristóf, 2026-12-16)*

### Timetable of the train I am on
*Area: Data / Card.* While travelling, the remaining stops of the current train with realtime times. The timetable already keeps the full stop list of every route trip, so no data change is needed. *(Kristóf, 2026-12-16)*

### Leave-by time
*Area: Data.* Walking time to the station as a route option; a sensor says when to leave for the next train that can still be caught, delays included. *(2026-12-16)*

### Routes with a change
*Area: Data.* For example Budapest-Déli → Budapest-Kelenföld → Biatorbágy. *(2026-12-16)*

### Keep realtime data of departed trains for 24 hours
*Area: Data.* Store the last realtime state (delay, platform, cancellation) of each route departure for 24 hours, so departed trains keep their realtime colours and notes after a restart and when loaded with an earlier time window. Today only the latest feed is kept, in memory. *(Kristóf, 2026-12-16)*

### More providers
*Area: Providers.* Volán (same key format, `/volan/`), BKK, or any GTFS / GTFS-RT feed by URL. *(Kristóf, 2026-12-16)*
