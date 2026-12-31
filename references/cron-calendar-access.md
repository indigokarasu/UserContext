# Cron-Mode Calendar Access (Google Workspace)

Bundled helpers: `scripts/_ucal_run.py` (calendar pull with auto host-TZ
window, account fallback, and cross-calendar dedup) and `scripts/_uemail_run.py`
(recent Gmail outcome scan). `daily.py start` runs both. Run both with the Hermes venv python (see
Interpreter gotcha). They implement the inline pattern below; prefer them over
hand-typed code so the fallback logic is not re-derived each run.

When `ocas-usercontext` runs as a cron job and the SCHEDULE source is Google
Calendar, OAuth tokens can expire between runs (cron has no user present to
re-authenticate). This reference documents the fallback pattern for reliable
calendar reads in cron mode.

## The Problem

The primary account (`<user-google-email>`) may return `400 Bad Request`
or `invalid_grant` on token refresh. Cron cannot prompt for re-auth, so the run
would produce `No available calendar data` for all three days.

## The Fallback

The agent's own account (`<agent-email>`) has been granted calendar
sharing permissions on the operator's calendars. It can serve as a complete fallback:
when the primary account's token is dead, the agent account can still read both
the primary and family calendars.

## Fallback Order

1. Try `<user-google-email>` — works when token is valid.
2. On `400`/`invalid_grant`, try `<agent-email>` — works when the
   agent token is valid AND has calendar sharing permissions.
3. If both fail, log `degraded: oauth_stale` and report honestly.

## Working Calendar IDs

| Calendar | ID |
|----------|-----|
| Operator (primary) | `<user-google-email>` |
| Family | `<family-calendar-id>` (see `OCAS_FAMILY_CALENDAR_ID` in the profile .env) |

## Cron-Compatible Python Pattern

`execute_code` is blocked in cron mode. Use `write_file` + `terminal` instead:

```python
import sys
sys.path.insert(0, '~/.hermes/scripts')
from google_auth_mcp import get_service

calendars_to_query = ['<user-google-email>']
accounts_to_try = ['<user-google-email>', '<agent-email>']

calendar = None
working_account = None

for account in accounts_to_try:
    try:
        cal = get_service('calendar', 'v3',
            ['https://www.googleapis.com/auth/calendar.readonly'],
            account=account)
        cal.calendarList().list(maxResults=1).execute()
        calendar = cal
        working_account = account
        break
    except Exception as e:
        continue

if calendar is None:
    # Both accounts dead — degrade honestly
    print("DEGRADED: Both OAuth tokens invalid")
else:
    for cal_id in calendars_to_query:
        result = calendar.events().list(
            calendarId=cal_id,
            timeMin=time_min,  # RFC3339 with correct DST offset
            timeMax=time_max,
            singleEvents=True,
            orderBy='startTime',
            showDeleted=False
        ).execute()
        events = result.get('items', [])
        # ... process events ...
```

## Interpreter gotcha (cron runtime)

The calendar and Gmail helpers import `google_auth_mcp`, which in turn imports
`requests`. The **default `python3` on the author's box does NOT have `requests`
installed**, so running a helper with plain `python3 script.py` fails with:

    ModuleNotFoundError: No module named 'requests'

Run helper scripts with the Hermes virtualenv interpreter instead:

    <hermes-venv>/bin/python $HERMES_HOME/skills/ocas-usercontext/scripts/_ucal_run.py
    # alternative: <hermes-venv>/bin/python

The same applies to the Gmail helper (`scripts/_uemail_run.py` in this skill, run
with the same venv python). This is a recurring
cron-mode trap: `execute_code` is blocked AND the system `python3` lacks the
deps, so the only working path is `write_file` + run via the venv `python`.
Invoke the inline patterns above with this interpreter, not the system one.

## Timezone Handling

Always convert event start times to local timezone before displaying. The
Calendar API returns times in the event's own timezone (often UTC with `Z`
suffix). Naive parsing shows UTC as if local.

```python
from datetime import datetime
from _ucenv import host_tz  # run from this skill's scripts/ dir (or add it to sys.path); OCAS_TZ overrides
TZ = host_tz()  # host zone resolved at runtime, never a hardcoded zone

raw = ev['start']['dateTime']
if raw.endswith('Z'):
    dt = datetime.fromisoformat(raw.replace('Z', '+00:00'))
else:
    dt = datetime.fromisoformat(raw)
local_dt = dt.astimezone(TZ)
time_str = local_dt.strftime('%H:%M')
```

All-day events have `start.date` (no `dateTime`) — detect with
`'date' in ev['start']` and label as "all day".

## Deduplication

The same event may appear on multiple calendars (e.g., a doctor's appointment
showing on both the primary and a shared calendar). Deduplicate by matching
`summary` + `start.dateTime` + `location`. Keep one copy.

## DST Offset

Use the correct offset for the **target date**, not today's date. A fixed
`timezone(timedelta(hours=N))` is wrong for half the year wherever DST applies;
use the IANA zone from `host_tz()` (or `OCAS_TZ`) so each date gets its own
offset.

## See Also

- `ocas-sands/references/direct_calendar_access.md` — full Sands calendar
  reference (multi-account fallback, Composio fallback, cron patterns).
- `ocas-sands/references/credential-files.md` — OAuth credential storage layout.
