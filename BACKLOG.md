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

### Location-dependent card
*Area: Card.* The card shows the route that fits where the user is (for example at home: the morning route; at work: the way back). Planned for 0.5, per person (the logged-in user). *(Kristóf, 2026-12-16)*

### Timetable of the train I am on
*Area: Data / Card.* While travelling, the remaining stops of the current train with realtime times. The timetable already keeps the full stop list of every route trip, so no data change is needed. *(Kristóf, 2026-12-16)*

### Leave-by time
*Area: Data.* Walking time to the station as a route option; a sensor says when to leave for the next train that can still be caught, delays included. *(2026-12-16)*

### Routes with a change
*Area: Data.* For example Budapest-Déli → Budapest-Kelenföld → Biatorbágy. *(2026-12-16)*

### More providers
*Area: Providers.* Volán (same key format, `/volan/`), BKK, or any GTFS / GTFS-RT feed by URL. *(Kristóf, 2026-12-16)*
