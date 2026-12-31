#!/usr/bin/env python3
"""3-day calendar pull for ocas-usercontext cron runs.

Computes yesterday/today/tomorrow windows from the host clock (NEVER hardcoded
dates), tries the operator's account then the agent fallback account, queries the
primary + family calendars, dedupes by summary+start+location, and prints JSON:
{"yesterday": [...], "today": [...], "tomorrow": [...]}

Run with the Hermes venv python, e.g.:
  <hermes-venv>/bin/python <this file>

Usage:
  <hermes-venv>/bin/python _ucal_run.py [--help]

Options:
  -h, --help   Show this help message and exit 0 without touching Google.

Exit codes:
  0  Pull completed, OR both OAuth tokens were dead and the run degraded
     honestly (the JSON carries "degraded": "oauth_stale"). Degrading is NOT a
     failure: this skill reports a thin snapshot rather than aborting, so the
     cron caller must read the JSON, not the exit code, to detect staleness.
     "degraded" is "oauth_stale" (no account worked), "not_configured" (no
     calendar ID set), "query_failed" (every calendar query failed), or
     "partial" (some failed; the events listed are real but may be incomplete).
  2  Usage error.

I/O:
  stdout  one JSON object: {"yesterday": [...], "today": [...], "tomorrow": [...]}
          each entry "Summary, HH:MM, Location" (location omitted when absent);
          an empty day is ["No scheduled events"], but only when every
          calendar answered; otherwise it is ["No available calendar data"]
          plus the "degraded" key. An event that covers several days is listed
          on each of them ("continues" after the first, for timed events).
  stderr  which account authenticated, and per-calendar query errors.
"""
import sys

# D9: help guard FIRST, before every import and side effect. Without this,
# `--help` performed a real authenticated 6-query calendar pull. `__doc__ or ""`
# because `python -OO` strips the module docstring.
if "--help" in sys.argv or "-h" in sys.argv:
    print((__doc__ or "<no docstring>").strip())
    sys.exit(0)

import os
import json
from datetime import datetime, timedelta

from _ucenv import get as envget, profile_root, host_tz

# Make google_auth_mcp importable (active profile's scripts, then shared).
for p in (os.path.join(profile_root(), 'scripts'), os.path.expanduser('~/.hermes/scripts')):
    if os.path.isdir(p) and p not in sys.path:
        sys.path.insert(0, p)

# Host timezone, resolved at runtime; OCAS_TZ overrides (see _ucenv.host_tz).
TZ = host_tz()

from google_auth_mcp import get_service

CALENDARS = [
    envget('OCAS_OPERATOR_EMAIL'),  # operator primary
    envget('OCAS_FAMILY_CALENDAR_ID'),  # family calendar
]

ACCOUNTS = [
    envget('OCAS_OPERATOR_EMAIL'),
    'mx.indigo.karasu@gmail.com',  # agent fallback (public address)
]


def get_calendar_service():
    """Try each account until one works (cron has no user to re-auth)."""
    for account in ACCOUNTS:
        try:
            cal = get_service('calendar', 'v3',
                ['https://www.googleapis.com/auth/calendar.readonly'],
                account=account)
            cal.calendarList().list(maxResults=1).execute()
            print(f"Using account: {account}", file=sys.stderr)
            return cal
        except Exception as e:
            print(f"Account {account} failed: {e}", file=sys.stderr)
    return None


def parse_event_time(ev):
    """Return (time_str, local_date) in host TZ, or (None, None)."""
    start = ev.get('start', {})
    if 'dateTime' in start:
        raw = start['dateTime']
        if raw.endswith('Z'):
            dt = datetime.fromisoformat(raw.replace('Z', '+00:00'))
        else:
            dt = datetime.fromisoformat(raw)
        local = dt.astimezone(TZ)
        return local.strftime('%H:%M'), local.date()
    elif 'date' in start:
        return 'all day', datetime.fromisoformat(start['date']).date()
    return None, None


def event_label_for_date(ev, target_date):
    """Return the time label if ev belongs on target_date, else None.

    All-day events belong to every day they cover (Google's end date is
    exclusive). Timed events belong to their start day, and also to the later
    days they cover when they last 24 hours or more, so a late dinner that
    crosses midnight stays on one day.
    """
    time_str, first_day = parse_event_time(ev)
    if time_str is None:
        return None
    if first_day == target_date:
        return time_str
    if target_date < first_day:
        return None
    start, end = ev.get('start', {}), ev.get('end', {})
    if 'date' in start:
        if 'date' in end and target_date < datetime.fromisoformat(end['date']).date():
            return time_str
        return None
    if 'dateTime' not in end:
        return None
    begins = datetime.fromisoformat(start['dateTime'].replace('Z', '+00:00'))
    ends = datetime.fromisoformat(end['dateTime'].replace('Z', '+00:00'))
    if ends - begins < timedelta(hours=24):
        return None
    last_day = (ends - timedelta(microseconds=1)).astimezone(TZ).date()
    return 'continues' if target_date <= last_day else None


def pull_events_for_date(calendar, target_date):
    """Return (events, answered, failed) for one local day."""
    time_min = datetime.combine(target_date, datetime.min.time(), tzinfo=TZ).isoformat()
    time_max = datetime.combine(target_date + timedelta(days=1), datetime.min.time(), tzinfo=TZ).isoformat()
    all_events = []
    seen = set()  # dedup: (summary, raw start, location) across calendars
    answered = failed = 0
    for cal_id in dict.fromkeys(c for c in CALENDARS if c):
        try:
            result = calendar.events().list(
                calendarId=cal_id,
                timeMin=time_min,
                timeMax=time_max,
                singleEvents=True,
                orderBy='startTime',
                showDeleted=False
            ).execute()
        except Exception as e:
            print(f"Error querying calendar {cal_id}: {e}", file=sys.stderr)
            failed += 1
            continue
        answered += 1
        for ev in result.get('items', []):
            time_str = event_label_for_date(ev, target_date)
            if time_str is None:
                continue
            summary = ev.get('summary', '(no title)')
            location = ev.get('location', '')
            start_dt = ev.get('start', {}).get('dateTime', ev.get('start', {}).get('date', ''))
            key = (summary, start_dt, location)
            if key in seen:
                continue
            seen.add(key)
            if location:
                all_events.append(f"{summary}, {time_str}, {location}")
            else:
                all_events.append(f"{summary}, {time_str}")
    return all_events, answered, failed


def main():
    today = datetime.now(TZ).date()
    calendar = get_calendar_service()
    if calendar is None:
        print(json.dumps({
            "yesterday": ["No available calendar data"],
            "today": ["No available calendar data"],
            "tomorrow": ["No available calendar data"],
            "degraded": "oauth_stale"
        }))
        return

    result = {}
    answered = failed = 0
    for day, offset in (('yesterday', -1), ('today', 0), ('tomorrow', 1)):
        events, ok, bad = pull_events_for_date(calendar, today + timedelta(days=offset))
        answered += ok
        failed += bad
        # "No scheduled events" is a claim. Make it only when every calendar
        # answered for that day.
        empty = "No scheduled events" if ok and not bad else "No available calendar data"
        result[day] = events or [empty]
    if failed:
        result['degraded'] = 'partial' if answered else 'query_failed'
    elif not answered:
        result['degraded'] = 'not_configured'
    print(json.dumps(result))


if __name__ == '__main__':
    main()
