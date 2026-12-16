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

### Train details page and follow button
*Area: Card.* A details page of one train: its timetable from the boarding station (5 stops by default), with the follow button (`gtfs_commute.follow_route`, since 0.6) only there. Design first. *(Kristóf, 2026-12-16)*

### Average delay of the route
*Area: Data / Card.* In the card header, not per train: the median delay of the route's trains (every line, this direction) over about the last hour: the actual departure delay at the origin of trains that left in the last 60 minutes, plus the predicted delay of trains leaving in the next 30 minutes that already have realtime data. Shown only with at least 2 trains and fresh data, for example "Avg. +4 min (5 trains)". Needs the 24 hour realtime history. *(Kristóf, 2026-12-16)*

### Location-dependent card
*Area: Card.* The card shows the route that fits where the user is (for example at home: the morning route; at work: the way back). Planned for 0.5, per person (the logged-in user). *(Kristóf, 2026-12-16)*

### Platform statistics
*Area: Data / Card.* The platform a train usually leaves from, shown as timetable data while the provider has not given one: the plain platform number in the normal text colour (no "usually", no ratio), only when at least 90% of its departures used that platform. Same train = same station and train number (`trip_short_name`, stable across days and timetable versions; fallback: line and scheduled time at the station). Kept as a counter per station and train for the last 30 days (platform and minutes before departure it was announced), instead of the 300-entry log. *(Kristóf, 2026-12-16)*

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
