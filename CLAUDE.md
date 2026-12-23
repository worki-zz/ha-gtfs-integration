# GTFS Commute: notes for Claude

Home Assistant custom integration (HACS), domain `gtfs_commute`. Shows the trains
of the user's routes (origin station → destination station, every line) with
realtime delays, platforms and cancellations. Generic GTFS / GTFS-RT core with
provider presets; the first preset is MÁV. Everything in the repo is in English;
the UI is in English and Hungarian.

Process follows `worki-zz/ha-notification-center`: discuss a phase first, then
build; release every phase as soon as it can be tested.

## Backend map (`custom_components/gtfs_commute/`)

| File | What it holds |
| --- | --- |
| `__init__.py` | Setup and unload (moves 0.8.18 person subentries and route person lists into the options); nightly static check, 30 s departure tick, reload on route changes; removal of the stored files |
| `const.py` | Constants and defaults |
| `providers.py` | Provider presets (addresses, key header, request spacing, ZIP limit) |
| `client.py` | `FeedClient`: every request of one key goes through a `Pacer` (kept in `hass.data`, so it survives reloads) |
| `static.py` | Pure: extracts the configured routes' trips from the GTFS ZIP into a small `Timetable` dict (no database), with each route's track (`shapes.txt` cut origin → destination) |
| `realtime.py` | Pure: parses trip updates; `estimate_call` gives the delay at one stop (exact or propagated) |
| `departures.py` | Pure: `TimetableIndex.departures` matches timetable and realtime per trip and service day; `train_calls` gives every stop of a train |
| `history.py` | Pure: 24 h realtime history of departures, platform statistics (usual platform), a route's average delay |
| `coordinator.py` | `GtfsCommuteCoordinator`: realtime refresh (keeps the last good feed), fast mode (stored `fast_until`), static check and download, stored state, platform log |
| `sensor.py` | Next departure per route (subentry); feed status sensors |
| `travel.py` | Pure: a person's travel state machine (`step` on a position, `expire` as time passes) |
| `tracker.py` | `TravelTracker`: follows the feed's `person` entities (paused by their person settings), builds each train's track and expected positions, keeps fast refresh on while anyone travels |
| `notify_plan.py` | Pure: what a person's live notification shows and when it sounds (`plan`), and its iOS / Android `payload` |
| `notifier.py` | `LiveNotifier`: finds the person's Companion apps, builds the situation from travel and departures, sends and clears; `follow_route` |
| `switch.py` | Fast refresh switch of a feed (`coordinator.async_start_fast` / `async_stop_fast`) |
| `services.py` (+ `services.yaml`) | Actions `fast_refresh`, `get_departures` (response only, time window), `get_train` (a train's stops) and `follow_route` (a route or one train) |
| `config_flow.py` | Feed (provider + key, reconfigure), its options (intervals, fast refresh length, tracked people, then a page per person: live notifications, route lists, pause sensors and zones), route subentries (stations, departures listed, radii) |
| `diagnostics.py` | Health, routes, departures, platform log |
| `frontend_setup.py` | Serves the card (`frontend/`, built, git-ignored) and loads it on every dashboard |
| `translations/en.json`, `hu.json` | UI strings (keep both in step) |

## Card (`frontend/src/`, TypeScript + Lit, built by esbuild)

| File | What it holds |
| --- | --- |
| `gtfs-commute-card.ts` | The card: full and compact view, fetches the day with `get_departures`, fast refresh while visible |
| `gtfs-commute-card-editor.ts` | Visual editor (`ha-form`) |
| `train.ts`, `train-dialog.ts` | Pure rows of a train's stops; the train details dialog (`get_train`, follow this train), appended to the page |
| `model.ts` | Pure: which rows are shown, "Updated ... ago", line colours |
| `routes.ts` | Pure: the card's routes and colours, the person's Travel sensor, which route it points to |
| `i18n.ts` | Card and editor texts, English and Hungarian |
| `define.ts`, `elements.ts` | Defining elements after HA's registry; loading `ha-form` |

Only the line badge uses the operator's colours; everything else uses HA theme
variables. `version.ts` and `package.json` follow the release version.

## Provider rules (MÁV)

- The key goes in the `X-API-Key` header. Requests with one key must be at
  least 10 s apart (we use 11 s); the `Pacer` enforces it for everything.
- Download the static ZIP only when `gtfsMavMenetrend.zip.last-modified`
  changed. More than 10 ZIP downloads an hour bans the key for 8 hours; we
  allow at most 3 an hour, counted across restarts.
- A refused request often comes back as an HTML page with status 200.
- The static `stop_times` always use the station's `_0` stop; the realtime
  feed names the platform stop (`_6` = platform 6, see `platform_code`).
  Match calls by `stop_sequence`, never by `stop_id`.

## Commands

```bash
cd frontend && npm ci && npm run lint && npm run typecheck && npm run build
uv pip install -r requirements_test.txt
ruff check . && ruff format --check . && mypy custom_components tests
pytest tests/test_departures.py -k <name>   # only the affected tests while fixing
python scripts/check_version.py
python scripts/make_fixtures.py <full zip> <TripUpdates.pb>   # rebuild fixtures
```

CI (`.github/workflows/ci.yml`) runs all of the above plus hassfest and HACS
validation on every PR.

## Conventions

- Versions `0.<phase>.<fix>`, same in `manifest.json` and `pyproject.toml`.
- Fixes and CRs go under `## Unreleased` in `CHANGELOG.md`; a release renames
  that section and bumps the versions; `release.yml` (workflow_dispatch with
  the version) builds the zip, tag and GitHub release.
- New deferred ideas go to `BACKLOG.md` under Low unless a priority is agreed.
- Never commit an API key. Test fixtures are public timetable data.

## Terminology

- **route**: origin station → destination station, all direct trains on any line.
- **departure**: one train of a route on one service day.
- **feed**: one provider with one key (a config entry); routes are its subentries.
- **delay** in minutes in attributes, seconds inside the code.
