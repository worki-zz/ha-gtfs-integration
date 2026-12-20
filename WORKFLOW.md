# How we work

The working rules and methods of this project: how a change goes from an idea
to a release. `CLAUDE.md` holds the code map, the provider rules and the
commands; this file holds the process. When a new rule is agreed, it goes here.

## People and languages

- Kristóf owns the project and decides; Claude designs, builds, tests and
  opens the pull requests.
- Conversation is in Hungarian. Everything in the repository (code, comments,
  docs, commit messages, CHANGELOG, BACKLOG) is in English.
- The UI is in English and Hungarian: `translations/en.json` and `hu.json`,
  and the card's `i18n.ts`, always change together.
- Designs, mock-ups and example texts are written in English, because
  Kristóf uses Home Assistant in English.
- Kristóf edits Home Assistant files in the file editor, not in a terminal:
  give setup steps in that form.
- Personal use only: no submission to the HACS default list.

## From idea to code

1. **Discuss first.** A phase, a feature or a behaviour change is talked
   through before any code. Claude proposes, Kristóf answers; open questions
   are listed explicitly, not decided silently.
2. **Design before building UI.** Anything visible (card, dialog,
   notification) is first drawn on a design canvas (an artifact) with its
   states. It is redrawn round by round with Kristóf's feedback until he
   approves it ("Tervnek jó", "Amúgy jó így").
3. **Reviews are decided together.** When a logic or text review lists
   findings, each finding is decided with Kristóf before anything is fixed.
4. **One logic, one rule.** The same question (is the train live, is the
   platform changed, is it departed) has one rule in one place, used by the
   card, the notification and the sensors alike.
5. **Ideas that are not for now** go to `BACKLOG.md`, under Low unless a
   priority is agreed, with the area, the author and the date.

## Pull requests

- Work happens on a branch; every change reaches `main` through a pull
  request, squash merged.
- One pull request per coherent change; its description lists the
  behaviour changes in plain words.
- Every pull request adds its user-visible changes under `## Unreleased` in
  `CHANGELOG.md`, written for the user (what changes on the card, in the
  notification), not for the code.
- CI must be green: card lint, typecheck and build; ruff, ruff format, mypy,
  pytest; version check; hassfest; HACS validation.
- **Standing approval:** Claude may merge its own pull requests once CI is
  green, without asking ("mehet a merge mindig", 2026-12-16).
- While fixing, run only the affected tests; the full suite runs in CI.

## Releases

- **A release is made only when Kristóf asks for it** (2026-12-17). Merged
  changes wait under `## Unreleased` until then; small fixes ship with the
  next release, not with their own.
- Versions are `0.<phase>.<fix>`. The same version is in `manifest.json`,
  `pyproject.toml`, `frontend/package.json` and `frontend/src/version.ts`;
  `python scripts/check_version.py` checks them.
- A release renames `## Unreleased` to `## <version>` and bumps the
  versions (in a pull request), then `release.yml` is started with the
  version. It builds `gtfs_commute.zip`, the tag and the GitHub release, with
  the CHANGELOG section as notes. Check the section exists before starting
  it: without it the workflow fails.
- Every phase is released as soon as it can be tested on the real system.

## Code

- Logic lives in pure modules (`static.py`, `realtime.py`, `departures.py`,
  `history.py`, `travel.py`, `notify_plan.py`, the card's `model.ts`,
  `routes.ts`, `train.ts`) with unit tests; the Home Assistant glue around
  them stays thin.
- Tests use fixtures cut from public timetable data
  (`scripts/make_fixtures.py`). Never commit an API key.
- Card sources are formatted with `prettier --print-width 110`. There is no
  prettier config in the repository, so never run prettier with its
  defaults.
- Keep `CLAUDE.md` (code map) and `README.md` (user docs) in step with the
  code in the same pull request.

## UI rules

- Use Home Assistant's own components (`ha-button`, `ha-form`,
  `ha-entity-picker`, dialogs) with no custom CSS wherever one exists.
- Use HA theme variables for every colour. Only the line badge uses the
  operator's colours.
- Brand: `mdi:train` in white on `#8bc34a`, in `custom_components/
  gtfs_commute/brand/`.
- Notifications show the actual time and the delay, never the scheduled
  time.
- Notifications are silent unless something worth a sound happened (delay
  change over the threshold, platform change, cancellation at the station).

## Provider data

- Follow the provider rules in `CLAUDE.md` (request spacing, ZIP download
  limit, platform from the realtime stop id). Breaking them can get the key
  banned for hours.
- MÁV's realtime feed is still in test operation: quirks are expected. Log
  enough (diagnostics, platform log) to understand them before changing the
  logic for one odd case.

## Testing on the real system

- Kristóf tests each release on his own Home Assistant and phones (iOS and
  Android) and reports back; the feedback becomes the next pull request.
- Checks that need a real phone are listed and kept open until he has done
  them.
