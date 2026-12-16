# Changelog

## Unreleased

### Changed

- **Add route**: once the timetable is loaded, the departure and arrival stations are picked from the timetable's station list, which filters as you type. Before that they are typed in, as before.

## 0.1.0

First release: the data layer.

### Added

- **Feed setup**: provider (MÁV preset) and API key in the UI; the key is checked with the provider's smallest file. The key can be changed later (Reconfigure).
- **Routes** as entries of the feed (*Add route*): departure and arrival station by name, checked against the timetable once it is loaded. Every direct train between the two stations is included, whatever its line.
- **Timetable**: the ZIP is downloaded only when there is none yet, or when the provider's last-modified date changed (checked every night at 03:10). At most 3 downloads an hour, remembered across restarts. Only the trips of the configured routes are kept (no database); a broken download keeps the previous timetable.
- **Realtime**: one shared download of trip updates every 5 minutes for all routes; requests with one key are always at least 11 seconds apart. A failed or invalid download keeps the last good data. Trains are matched per trip and stop sequence, so a platform assigned at Budapest-Kelenföld or Budapest-Déli no longer hides the delay.
- **Next departure** sensor per route: the expected time of the next train; attribute `departures` with the next 5 trains (scheduled and expected departure and arrival, delay in minutes, train, line, colour, headsign, platform, cancelled, realtime).
- **Feed status** sensors: Realtime status (ok, stale, error, waiting), Realtime updated, Timetable published.
- **Diagnostics** with a platform log: when each train first got realtime data at the route's departure station and when its platform was assigned.
