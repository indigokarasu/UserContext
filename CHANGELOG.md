# Changelog

## [3.7.3] (2026-12-31)

### Fixed
- With no `--target`, a run could add your schedule to a USER.md that says who you are and
  loads into every session. Now it writes `daily-context.md` beside the stored picture.
  A profile whose USER.md already has the block keeps it there. If you are setting up
  Hermes and want the block in USER.md, name that file with `--target`
- A target that is a link stays a link. It was replaced by a plain file
- A target that isn't text is refused with a reason
- One test failed on systems with a strict umask

### Added
- How to set it up on Muse, or on any assistant without the Hermes wiring
- A note when the block goes into a file that already holds other text

### Changed
- The second Google account for calendar reads comes from `OCAS_BACKUP_EMAIL`. It was a
  fixed address, so set the variable if you relied on one
- A new README header and social preview
- README: the section on several assistants is written for the reader, and names Claude
  and Muse

### Removed
- The example setup at the end of `references/install.md`

## [3.7.1] (2026-12-31)

### Added
- `examples/`: two invented days you can run without an account. The README shows their
  output, and a test fails when the two stop matching
- Every version tag now gets a release page made from this file. The old automation only
  ever made the first one

### Changed
- README rewritten around what your agent sees, how to install it, and what it stores
- A shared plan no longer needs an end time. Without one, a timed plan shows its start
  and an all-day plan is one day
- Shared news that is too old to show is refused with the reason. It used to be accepted
  and never appear

## [3.7.0] (2026-12-31)

One agent can now use this to decide when to leave the owner alone. The daily run
works as before, except on a day with a death or serious news in it.

### Added
- `scripts/world.py`, for an agent that gathers through the day. It writes one small
  private file that says how to meet the owner and whether to hold unprompted messages.
  `references/world.md` has the commands and the file format
- Holds for grief and serious news: 18 hours from when the agent first saw it, or from
  newer word of it. A kind message or good news elsewhere does not end one, and `clear`
  does. News the owner has not opened holds nothing until they open it
- Known places (`scripts/places.py`) that can ask for quiet. None are included.
  Coordinates go in on stdin, stay in one private file, and are never printed
- `world.py changed`, a cheap check for whether the calendar, mail, place, or
  conversation moved since the last gather

### Changed
- Kind messages no longer count against grief or serious news. Three friends writing
  after a death used to make the block less sure there had been one
- Grief and serious news come first when there is only room for three moods
- `gate --kind proactive` holds when the state file can't be read. It used to stop with
  an error, which an agent could take for a yes

## [3.6.0] (2026-12-31)

### Added
- `scripts/shared.py`: a store that several assistants read and write together. Each
  adds lines to its own log, so none can overwrite another. Where they disagree, both
  versions show
- `references/shared.md`: the layout, how to set it up, and what it refuses

## [3.5.0] (2026-12-31)

Claude can install this now. It is a plugin as well as a skill.

### Added
- `.claude-plugin/`, so Claude Code and claude.ai can install from this repo
- `references/claude.md`: where the picture lives when a session's disk does not last,
  and how to feed it from connectors instead of the Google helpers

### Changed
- News the owner may not have seen (`seen` is null) no longer counts toward a mood. The
  News line says so. On a mailbox that an assistant sorts, a read mark proves nothing
- With no Hermes profile, the block goes to `daily-context.md` beside the stored picture
  rather than into a new `~/.hermes`

## [3.4.0] (2026-12-31)

The daily steps now run code. Before this, an agent followed eight steps of prose,
rebuilt the picture from nothing each morning, and never called the engine.

### Added
- `scripts/daily.py`. `start` pulls the calendar and mail headers and prints what is
  known. `run` takes one JSON file of findings, writes the block, and checks it.
  `read` prints the picture for the current minute without a network, so a missed run
  no longer leaves yesterday under "Today". `forget` drops a finding that was wrong
- A week of memory. The block can say `still sad about X, day 2` or `now relieved
  about X, was anxious`
- News in its own line, with mail the owner has not opened marked as such. Unopened
  news no longer counts as a mood
- What moved or was cancelled since the last run, events up to 7 days ahead, end
  times, overlaps, and whose calendar an event is on
- A Gaps line for sources that failed. When a calendar fails, the last good copy stays
  and is dated
- `_ucal_run.py --events` and `_uemail_run.py --snippets`
- Tests run on every push (`.github/workflows/tests.yml`)
- `outcome` and `matter` fields for engine signals. Name what landed (`rejection`,
  `approval`) and the code picks the mood

### Changed
- `usercontext.py update` adds to earlier signals. `--replace` is the old behavior
- Signals halve in weight every 24 hours. It was 12, and a 07:00 run forgot everything
  from before about 18:30 the day before
- How the owner asked to be treated during a standing state (`cost_up_front`) now
  holds on quiet days too
- Playful guidance needs the strongest mood to be a good one
- The block ends with a mark, so notes added under it are kept
- SKILL.md is less than half its old length

### Fixed
- Declined invites and working-location markers were listed as plans
- A day with more than 3 events dropped the rest without a word. All of them show now,
  or their times do
- Email with a clear result, such as a rejection, was ignored unless marked affective
- Text such as `"false"` counted as true, negative ages counted as fresh, and an
  unreadable state file ended in a traceback
- The penalty for mixed signals depended on their order
- The profile's own `google_auth_mcp` now wins over the shared one, as its comment said

## [3.3.1] (2026-12-30)

### Fixed
- Calendar: when a query fails, the day now reads `No available calendar data`. It used to read `No scheduled events`. Trips and other events that run for several days show on every day they cover
- Email: the lookback window works. The script was dividing seconds by 1000, so it searched from January 1970 and returned the newest 30 messages of any age
- `serious_bad_news` and `correction_in_progress` were accepted and then ignored. Either one now turns off playful guidance and holds proactive outreach. Bad news expires after 18 hours, a correction after 1
- The week view forgot signals within about a day. It now has its own 72 hour half life, and it counts the schedule for the next 7 days

### Changed
- State slugs, `closes_when`, and `place_category` only accept values from fixed lists in `scripts/usercontext.py`. A free slug could spell out a diagnosis or a name, and slugs get printed into prompts. If you use a custom slug, add it to the list. Custom slugs saved by 3.3.0 print as `unlisted` until you close them

## [3.3.0]

### Added
- Functional code and gates (`scripts/usercontext.py`, tests in `tests/`): Week, Day, and Now structured state, deterministic mood and mindset forecast with caps, decay, and abstention, underlying states as dated records, code-enforced gates for staleness, source kind, ownership, vehicle key, timestamps, destination, and proactive outreach, derived-category inputs only with whole-batch refusal of unknown, content, coordinate, and health fields. Design in `references/code-and-gates.md`. Skill version 3.3.0
- Target-file override: when the cron job names a target file, write the whole `## Daily Context` block there instead of USER.md, and read the previous block from that file (2026-11-13)
- Waited runner `scripts/_urecord_run.py` for `chronicle_record.py` under chronicle.db lock contention: raises the store's 5s start-up busy bound to 120s, then runs the sanctioned script unchanged (2026-09-24)
- Day-mapping validation gate: UTC-stamped source timestamps converted to the host's local day before bullets are filed under a date (2026-09-25)
- Bundled cron helpers `scripts/_ucal_run.py` and `scripts/_uemail_run.py` with `--help` guards and operator → agent OAuth fallback (2026-09-22)

### Changed
- Identity, profile paths, and timezone resolved at runtime via `scripts/_ucenv.py` (no hardcoded operator identity; `OCAS_TZ` override) (2026-11-05)
- `pull_calendar.py` retired as a deprecated shim delegating to `_ucal_run.py` (2026-09-30)

### Fixed
- Removed owner-identifying example data from templates (2026-11-05)

## [3.2.0]

- Compressed `## Daily Context` block in USER.md: mood, location, week theme, yesterday/today/tomorrow bullets
- Mood inferred from interaction tone and outcome weight — never from the calendar
- Signal categories SCHEDULE / INTERACTION / OUTCOME / STANDING discovered at runtime; absent categories degrade, never abort
- Hard size cap with proportional margin; cron-mode measurement blocked from `execute_code` (use `write_file` + `terminal`)
- Gotchas and error-handling table covering 19 failure modes, plus per-script exit codes
- Validation checklist (size gates, format gates, content gates, safety gates) run before every finish

Earlier: `v0.1.0` — initial release.
