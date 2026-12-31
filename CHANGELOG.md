# Changelog

## [Unreleased]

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

## [3.2.0] — current

- Compressed `## Daily Context` block in USER.md: mood, location, week theme, yesterday/today/tomorrow bullets
- Mood inferred from interaction tone and outcome weight — never from the calendar
- Signal categories SCHEDULE / INTERACTION / OUTCOME / STANDING discovered at runtime; absent categories degrade, never abort
- Hard size cap with proportional margin; cron-mode measurement blocked from `execute_code` (use `write_file` + `terminal`)
- Gotchas and error-handling table covering 19 failure modes, plus per-script exit codes
- Validation checklist (size gates, format gates, content gates, safety gates) run before every finish

Earlier: `v0.1.0` — initial release.
