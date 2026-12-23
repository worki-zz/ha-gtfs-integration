# Changelog

## Unreleased

- Person settings moved into the feed's **Configure**: after the first page, each tracked person has a page with **Live notifications**, **Show as nearest**, **Station notification**, **Ride notification** (lists of routes, all ticked by default, a new route too), **Pause follow when sensor is on** and **Pause follow in zones**. The route setup and the first options page no longer list people. Existing settings move over on update; the separate **Person** entries are removed.

## 0.8.18

- On a train also needs to be where the train is: from its expected times (with live delays) along its track, within 1.5 km; without live data the train may be late, so only being ahead of it counts. Boarding needs two positions in a row that match, and a ride ends after two in a row that do not. A car next to the tracks (road 1, M1, Budaörsi út, Alkotás út) no longer counts as a train, or soon stops counting.
- Person settings (new **Person** entry of the feed): **Pause follow when sensor is on** (any number of entities, for example a car presence sensor) and **Pause follow in zones** (for example Home). Meanwhile no station or train is recognised; a follow started by hand still works.
- Turning the follow off (bell, or the new **Stop following** button on the Android notification) keeps it off for that route until you board a train, are at another route's station, or are away from it for 30 minutes; it no longer comes back at home or after a GPS jump.
- Fix: after leaving a station without a train, the travel state stayed *at the station* until the phone sent a new position (at home that can take hours), so the station notification and the card stayed on. The 5 minutes now end on time.

## 0.8.17

- Route options per person: **Show as nearest** (was *Preferred for*), **Station notification** and **Ride notification**, everyone ticked by default. A route with only the ride ticked (for example Kelenföld → Déli) gives a live notification only on the train.
- Leaving a station checks the trains of every route from it, so the route whose track you are on counts; staying on the same train after your arrival station starts the next route's ride.
- Two routes from the same station no longer stop the travel state (they could not be ordered by distance).
- On a train: a train that left up to 15 minutes later than expected (realtime did not show the delay) is still recognised when you leave with it; it used to look only 3 minutes around the time you left, and the next train was shown instead.

## 0.8.16

- On a train follows the train's real track (the feed's `shapes.txt`, kept for each route from its origin to its destination; else the line through the stops). Leaving the station counts as taking a train only 300 m along its track and within 500 m of it, so setting off the other way (Kelenföld towards Déli) is no longer a train. For 5 minutes after leaving the station every position is checked (meanwhile still at the station), so one bad position no longer loses the train.
- On a train ends when you are more than 500 m off the train's track (got off, or another way), not only at the arrival.
- The timetable is extracted again from the stored ZIP once after the update (no download).
- Arrival: on a train lasts until the expected arrival even inside the arrival station's radius, then ends there (also without a new position). From then on no waiting notification starts at that station for 15 minutes, so the ride and the way back no longer show together.
- A live notification left on the phone by a restart or reload is cleared.
- Android: every live notification gets its own group. Android 16 bundles ungrouped notifications of an app, and then clearing one often left it on the phone, so the ride and the waiting notification could show at the same time.

## 0.8.15

- The notification's short status shows the platform on the way to the station too (*21:33 │ 10*), not only at the station.
- A train counts as departed once its minute is over (it may leave until then), on the card and in the notification. During the missed-train buffer the notification shows it grey and silent: *21:33 at Budapest-Kelenföld (Pl 10) · Departed*.

## 0.8.14

- At the station the notification's short status is *18:50 │ 10* (the time, a bar and the platform): *18:50 · Pl 10* did not fit the Android status bar chip, which then showed nothing.
- Card header: the route's average delay is shown only from 5 minutes (was from 1).
- Card: turning off the station follow (bell) keeps the card on that route (as if chosen by hand, with the button back to the default view) instead of jumping to the nearest station; moving on still changes it.

## 0.8.13

- Following a train that leaves more than an hour later no longer stops right away; every part (notifications, Travel sensor, actions) now looks a train up the same way, 12 hours around now.
- A followed train that is cancelled stays a *Cancelled* waiting notification until it would have left (plus the missed-train buffer), then following ends; before, it turned into a ride.
- A follow by hand wins over boarding another train; boarding the followed train, or any train of the followed route, still ends it and shows the ride.
- On a train, the Travel sensor follows the train's latest expected arrival; before, a delay that grew after boarding could end the ride (and its notification) on the way.
- Live data is the same everywhere: the feed is fresh and it says something about the train (started, delayed or cancelled). The notification shows a train without such data without green / red, and the train details no longer say *On time* while the feed is stale.
- Platform changes come from one rule (changed since first given, or not the usual platform) on the card and in the notification; the notification shows the usual platform until the feed gives one, and a different one is told as a change. On the way a changed platform is marked in the text, silently.
- A followed train keeps fast refresh on from its departure to its arrival, not from the moment it is followed.
- Notification delay text is *+7 min* (was *+7 min delay*).
- At the station the notification's short status (Dynamic Island, Android status bar) is the time and the platform, e.g. *18:50 · Pl 10* (was *Pl N* for a minute on arrival and 3 minutes after a change, otherwise the time); on the way only the time.
- A cancelled train's first line starts with the status: *Cancelled · 08:15 at Biatorbágy (Pl 7)*.
- After the arrival everything waits 15 minutes: the Travel sensor stays *on_train* (was 10), a followed train is followed (was 10), departed trains stay on the card (was 10); the notification still ends two minutes after the arrival. A ride uses the last known expected times also while the feed is stale (was: the timetable).
- Train details say *No live data* while the feed is stale (was *On time* / *Schedule*).
- Texts: *Tracked people* (was *Followed people*), card option *Show the nearest station* (was *Follow location*, no help text), *Follow station or train* action, *On this train to …*, one *Following* text; HU *Preferált nekik*.
- Texts: Earlier trains reach back 24 hours (the help said 12); the `follow_route` trip help no longer says the route follows the train; the fast refresh dot no longer says "tap to stop"; Follow location and On-board highlight help name followed trains too.
- The automatic (location based) notification counts as following: the card's bell is filled near or at the station, the train details show *Following* on board, and turning it off there clears it until your situation changes (leaving the station, boarding, getting off). The Travel sensor's `following` / `following_route` include it.

## 0.8.12

- Card: while you follow a station (bell) or a train, the card opens that route, even near another station (on board your train's route still wins). The Travel sensor's `following` attribute also names the route's origin and destination.
- Station follow (the bell): the notification is the same as waiting at the station (platform, its change, sounds), wherever you are.
- Live notifications while waiting: the platform follows the station on the first line, also on the way ("11:02 at Budapest-Kelenföld (Pl 7)"); at the station a changed platform is amber on Android and a line of its own, "Platform changed: 7" (bold amber on Android), comes before "Next" (not on the way). Sounds unchanged.
- Live notifications on the train are silent (next stop, delay changes), unless the delay changes by 10 minutes or more.
- Delay sounds count only the size of the change: at least the threshold (2 min by default while waiting, 10 min on the train), up or down, also from or back to on time. A smaller change (e.g. +1 min) is silent; the first value seen of a train is silent.
- Card header: the station follow bell is the same HA button on and off (plain / filled), so it keeps its size.

## 0.8.11

- Live notifications end two minutes after the train's expected arrival (before: when the phone reached the destination or 10 minutes later), also for a followed train, whose following then stops. For 15 minutes after getting off, no waiting notification starts at that station (the way back), unless the route is followed with the bell.
- Live Activities on iOS: the ride sends its progress (time since departure / whole ride) and, with live data, a green / red `progress_bar_color`; newer Companion apps show it as a bar under the message, the time stays in the island.
- Live notifications on the train: no "Next stop" once the next stop is where you get off (it is already on the first line).
- Live notifications on Android 16: the ride's progress bar uses the progress style of newer Companion apps: a plain bar broken at each stop in between, the travelled part green / red with live data. No icons. Older apps ignore it and show the plain bar.
- Live notifications: the first line is "11:35 at Biatorbágy" while waiting too (like on the train), with the delay / platform on the same line ("11:35 at Biatorbágy · +2 min delay"); on Android the time is green on time, red late; "Next stop:" with a colon.

## 0.8.10

- Train details while following: an icon-only bell button (like the card header's) stops following; next to it "Following" and, below, where (waiting at / until).
- Card option `train_color` (default `blue`, also in the visual editor): colour of the train and its travelled line in train details.
- Train details: every stop after the boarding stop shows the train's arrival time and arrival delay there (stops up to and including boarding show the departure).
- Card: a departed train has no "Departed" note under it; it is shown in grey only.

## 0.8.9

- Diagnostics: the platform log keeps the feed's stop id of each platform.
- A platform from the feed is shown only if the feed's stop belongs to the same station as the timetable's call (a mismatch showed e.g. platform 11 at Biatorbágy). The stored timetable is rebuilt once from the local ZIP (format 3).
- Bell buttons while following (card header, train details) are HA's own neutral filled `ha-button`, with no custom CSS. In train details it reads "Following"; tap it to stop.
- A train counts as live (green time) only once it has started, or has a delay, a skipped stop or a cancellation. MÁV lists the day's later trains with zero delays, which made every train look live.

## 0.8.8

- Trips that run coupled as one train (MÁV lists e.g. an S12 and an "Sz" 4829 leaving and arriving at the same minutes) are shown once: the one with live data, else the one with a line name.
- A line without a number ("Sz") shows the train number in thin type in its badge (card, train details) and in the notification title.
- Train details: without live data the top right says *Schedule*.
- The bell while following is `mdi:bell-badge`.
- Bell button on (card header and train details): a secondary filled background.
- Train details: the rail is blue only down to the train, not to the next stop.
- Live notifications: "+25 min delay" instead of "Delay: +25 min", and "Next: 23:55" with a colon.
- Train details: the stop where you get off shows the train's arrival there (not its departure), so it matches the live notification; the header delay on board is the arrival delay too.
- Train details: while following, the bell is an icon button that stops following (no separate Stop button); the bell is not red, neither here nor on the card header.
- Live notification on the train: the first line is "22:38 at Biatorbágy" (only the time bold on Android), on iOS too.

## 0.8.7

- Route setup: **Preferred for** (followed people, all by default). For a person left out, the route is never the `nearest` one while they are idle (the card picks the next nearest route instead); at its station or approaching it, it is still picked.
- Card: a bell button at the top right of the header follows the route as a station (live notifications of its next trains); filled red while on, tap again to stop. The refresh button / live dot stays to its left. The Travel sensor has a `following_route` attribute.
- Card: trains that left in the last 10 minutes count towards the number of trains shown.
- Train details: **Follow this train** and **Stop** are Home Assistant buttons, the close button an HA icon button; the bell is red while following.
- Follow this train: until the train leaves your origin station you wait for it (as at the station), wherever you are; once it left, the live notification shows it as if you were on it (arrival where you get off, next stop, progress). Following a route without a train is unchanged.

## 0.8.6

- Card: with `follow_location`, when the person is not travelling, the card shows the route whose origin station is the nearest to them (instead of the first route). The Travel sensor has a `nearest` attribute.

## 0.8.5

- Card: trains that left in the last 10 minutes are listed by default (grey).
- Train details: when the train is already past the stops shown, its icon stands in place of the *more stops* chevron and the rail is blue up to it.

## 0.8.4

- Train details: *Hide earlier stops* has a downward chevron (it folds the stops above back).

## 0.8.3

- Train details: when the train is still at hidden stops, its icon stands in place of the toggle's chevron (not on the rail below it), and the toggle keeps its normal height.
- Train details: stops sit closer together (just room for the train icon between them).

## 0.8.2

- Train details: the stop before boarding is always shown, and a single earlier or later stop is shown instead of a toggle.
- Train details: with more than 5 stops between boarding and alighting, runs of 3 or more stops are folded; boarding, alighting and the train's last and next stop always stay visible.

## 0.8.1

- Card: the train you follow is highlighted in the list too (*Following*), like the train you are on; the Travel sensor has a `following` attribute.
- Train details: when the train is at one of the hidden earlier stops, it is shown between *N earlier stops* and the first stop shown.
- Train details: the *Hide earlier stops* and *Fewer stops* toggles show only the chevron, without a rail.

## 0.8.0

Train details.

### Added

- **Train details**: tap a train on the card for all its stops, from where you board (5 stops by default; earlier, later and in-between stops open with a tap), with expected times, platforms, skipped stops, and where the train is now. The header shows the delay where you board (on the train: where you get off).
- **Follow this train** in the details: live notifications of that train first, then of the route if you stay behind; *Stop* ends it.
- Actions: `gtfs_commute.get_train` (every stop of a train), `follow_route` with `trip_id` and `service_date` (follows until the train arrives).

### Changed

- Card header: *Average +N min* in plain text under the title, as part of the route menu button, which now has a hover background. The route menu shows only the titles.
- Card: during fast refresh the top right shows a quiet pulsing green dot instead of the spinning sync icon.
- The average delay weighs the latest trains most (a train that left counts half as much every 15 minutes).
- Choosing the route the location already shows is not a manual choice.
- **Later** and **Earlier** reach 24 hours ahead and back, then the button goes.
- Live notifications: the title names where the train goes (*S12 to Budapest-Déli*); on Android the message starts with the time in bold; nothing about the platform until it is known.

## 0.7.1

### Changed

- A platform from the provider that differs from the train's usual platform counts as changed (`platform_changed`; amber on the card, *Platform changed* in live notifications).

## 0.7.0

History and statistics.

### Added

- **24 hour realtime history**: a departed train keeps its last delay, platform and cancellation for a day, also over a restart (stored apart from the timetable).
- **Usual platform**: per station and train number, the platform of each day of the last 30 days; one used on at least 90% of the days (3 days at least) is the train's `usual_platform`. The card shows it in plain colours until the provider assigns one.
- **Average delay of a route**: `average_delay` on the route sensor, the median delay of the route's trains in the last hour and the next 30 minutes (at least 2 trains). The card header shows it from 1 minute (*Avg. delay +4 min*).

## 0.6.0

Live train notifications.

### Added

- **Live notifications** sent by the integration to the Companion app: a Live Activity on iOS, a Live Update on Android. On the way and at the station: the train, its expected time, delay, platform and the next train; on the train: the arrival time, delay and next stop (Android with a progress bar). Sounds only for what matters: a delay change, a platform change, a cancellation at the station, and the platform on arrival.
- Feed options: **Live notifications for** (everyone followed by default) and **Notification opens** (dashboard path).
- Route options: **Delay change that sounds** (2 min) and **Missed train after** (2 min).
- Action `gtfs_commute.follow_route`: live notifications of a route for a while, wherever the person is.
- Diagnostics: live notification state (no positions or device names).

## 0.5.2

### Fixed

- Card: the **+N** delay of a departed train is grey too.

## 0.5.1

### Changed

- Card: a tap on the icon switches to the next route; a tap on the title opens the route list (with a dropdown arrow). No more holding the header.

## 0.5.0

Location-dependent card.

### Added

- **Several routes on one card** (`routes:`), each with its own avatar colour and title. Tap the title for the next route, hold it for the list.
- **Follows the person's travel**: the card shows the route of the logged-in user's (or the chosen person's) Travel sensor; a route chosen by hand stays until the travel state changes, reset or a reload.
- **On board**: the train the person is on is highlighted (card option `highlight_color`, primary by default) with *On board · <arrival station> at <time>*.
- Card editor: sortable route list with colour and title, built from Home Assistant's own components.
- Icon and logo (in the integration's `brand` folder, light and dark): the `mdi:train` icon in white on a light green (`#8bc34a`, Home Assistant's light-green) rounded square, with the name beside it in the logo.

### Changed

- Card footer: **Later** on the left, reset in the middle (when the view differs from the default), **Earlier** on the right; earlier trains were a tap on the title before.

## 0.4.0

Travel state.

### Added

- **Travel** sensor per followed person: `idle`, `approaching`, `at_station` or `on_train`, with the route, the distance and the train taken. People are chosen in the feed's options.
- Station radius (500 m) and approaching radius (3 km) per route.
- Fast refresh stays on while anyone is travelling.
- The timetable keeps the location of the stations (extracted again from the stored ZIP after the update; no download).

## 0.3.2

Card polish.

### Changed

- Card: a late train shows a bold red **+N** and the struck timetable time under the expected time, instead of a *Delayed N min* note.
- Card: bolder time and destination; lighter lines between the rows; the line badges line up in every row.
- Card: during fast refresh the top right shows only a spinning green sync icon (not a button); the refresh button is back when fast refresh ends.
- Card: no background behind the header tap area; a departed train's note is just *Departed*; the *More* button is now *Later*.

## 0.3.1

Card fixes.

### Fixed

- **Card editor** stayed empty (a field without a label stopped the form).

### Changed

- Card text and element sizes follow the tile card (14 px text, 24 px line badge and platform box, 36 px icon).
- Header: shows *Not updated for N min* only when the realtime data is not live; nothing under the title while it is.
- The icon and title form one tap area with a ripple; the refresh, reset and More buttons are Home Assistant buttons.
- Even spacing between time, line badge and destination; more room beside the line number.
- A train shown while the card is open stays (grey) after it leaves, instead of disappearing; at most one such train.

## 0.3.0

The dashboard card.

### Added

- **GTFS Commute card** (`custom:gtfs-commute-card`), loaded on every dashboard without adding a resource, with a visual editor. One route per card. Each train is one line: time, line badge in the operator's colours, destination, and the platform in a square box. Everything else uses the Home Assistant theme.
  - Time: green when realtime data says on time, red when late (with the scheduled time struck through below), black without realtime data, struck red when cancelled, grey once the train left. A cancelled train shows a red *Cancelled* box in place of the platform.
  - Platform: green from realtime data, yellow when it changed; empty until it is known.
  - Notes under the destination: *Delayed N min* (from 10 minutes), *Platform changed*, and *Departed N min ago*.
  - Header: title (the route device's name unless set), *N sec/min ago* (when the realtime data last arrived); when the realtime data is older than the feed's normal refresh interval (plus a minute), red *Not updated for N min*, and the trains are shown without realtime colours (black times and platforms), and a refresh button that starts or stops fast refresh (green spinning icon while it is on, red ! when the data is stale).
  - Tapping the icon or the title shows earlier trains, a further window with each tap (60 minutes by default, up to 12 hours). **More** shows more trains with each tap; the grey reset button next to it goes back to the default list.
  - Fast refresh while the card is on screen (on by default): it asks for 30 minutes and extends that every 5 minutes.
  - Options: trains shown (5), hide trains leaving within N minutes, earlier trains window, refresh button, compact view (next train only: the train's destination, the following train's time and the route's destination).
- Route sensor attributes for the card: `realtime_status`, `realtime_updated`, `fast_refresh_until`, `normal_interval`; per departure `text_color`, `platform_changed`, `service_date`.
- **Action `gtfs_commute.fast_refresh`**: `entity_id` (a route instead of a feed), `duration: 0` turns fast refresh off, `extend` only makes a running fast refresh longer.

## 0.2.0

Setup in the UI and fast refresh.

### Added

- **Fast refresh** switch per feed: downloads realtime data at once, then every 15 seconds, and turns itself off after 60 minutes. Turning it on while it is on starts the time again (also from an automation). It continues after a restart or reload. Attribute `until` says when it ends.
- **Refresh options** of a feed (Configure): normal refresh (default 5 minutes), fast refresh (default 15 seconds, at least 15) and how long fast refresh lasts (default 60 minutes).
- **Departures listed** per route (1 to 10, default 5) when adding or changing a route.
- **Action `gtfs_commute.fast_refresh`**: as turning on the switch, optionally for one feed and with its own duration in minutes.
- **Action `gtfs_commute.get_departures`**: returns the departures of a route in a time window, for example the trains of the last 30 minutes and of the next 24 hours, with realtime data. For automations and the card of 0.3.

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
