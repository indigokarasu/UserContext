#!/usr/bin/env python3
"""Calendar pull for ocas-usercontext runs.

Computes yesterday/today/tomorrow windows from the host clock (NEVER hardcoded
dates), tries the operator's account then the backup account, queries the
primary + family calendars, dedupes by summary+start+location, and prints JSON:
{"yesterday": [...], "today": [...], "tomorrow": [...]}

Run with the Hermes venv python, e.g.:
  <hermes-venv>/bin/python <this file>

Usage:
  <hermes-venv>/bin/python _ucal_run.py [--events] [--help]

Options:
  -h, --help   Show this help message and exit 0 without touching Google.
  --events     Print structured events from yesterday to 7 days ahead, with end
               times, ids, and whose calendar each came from. This is what
               daily.py reads. Shape: {"timezone", "from", "to",
               "calendars": {"own": "ok"|"failed", "shared": ...},
               "events": [{"id", "title", "start", "end", "all_day",
               "location", "calendar", "answer"}]}, "to" being exclusive.

Invites the owner declined, cancelled events, and working-location markers are
left out: they are not things the owner is doing.

Exit codes:
  0  Pull completed, OR both OAuth tokens were dead and the run degraded
     honestly (the JSON carries "degraded": "oauth_stale"). Degrading is NOT a
     failure: this skill reports a thin snapshot rather than aborting, so the
     cron caller must read the JSON, not the exit code, to detect staleness.
     "degraded" is "oauth_stale" (no account worked), "not_configured" (no
     account or calendar ID set), "query_failed" (every calendar query failed), or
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

import argparse
import os
import json
from datetime import datetime, timedelta

from _ucenv import get as envget, profile_root, host_tz

# Make google_auth_mcp importable: the active profile's scripts win over the
# shared ones, so they go in last and end up first on the path.
for p in (os.path.expanduser('~/.hermes/scripts'), os.path.join(profile_root(), 'scripts')):
    if os.path.isdir(p) and p not in sys.path:
        sys.path.insert(0, p)

# Host timezone, resolved at runtime; OCAS_TZ overrides (see _ucenv.host_tz).
TZ = host_tz()

from google_auth_mcp import get_service

CALENDARS = [
    envget('OCAS_OPERATOR_EMAIL'),  # operator primary
    envget('OCAS_FAMILY_CALENDAR_ID'),  # family calendar
]

# Accounts to sign in with, in order. The second is optional: any account the
# owner's calendars are shared with, for when the first one's token is dead.
ACCOUNTS = [a for a in (envget('OCAS_OPERATOR_EMAIL'),
                        envget('OCAS_BACKUP_EMAIL')) if a]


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


def owner_answer(ev):
    """The owner's reply to an invite, or None when there is none to read.
    The backup account may be the one asking, so match the address too."""
    own = envget('OCAS_OPERATOR_EMAIL').lower()
    for person in ev.get('attendees', []):
        if person.get('email', '').lower() == own:
            return person.get('responseStatus')
    for person in ev.get('attendees', []):
        if person.get('self'):
            return person.get('responseStatus')
    return None


def is_plan(ev):
    """False for things on the calendar that the owner is not doing."""
    return (ev.get('status') != 'cancelled'
            and ev.get('eventType') != 'workingLocation'
            and owner_answer(ev) != 'declined')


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
        for ev in filter(is_plan, result.get('items', [])):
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


def structured(calendar, today, back=1, ahead=7):
    """Events in one window, one query per calendar, for daily.py."""
    first, end = today - timedelta(days=back), today + timedelta(days=ahead + 1)
    out = {"timezone": str(TZ), "from": str(first), "to": str(end),
           "calendars": {}, "events": []}
    lo, hi = (datetime.combine(d, datetime.min.time(), tzinfo=TZ).isoformat()
              for d in (first, end))
    seen = set()
    for name, cal_id in zip(('own', 'shared'), CALENDARS):
        if not cal_id:
            continue
        if calendar is None:
            out["calendars"][name] = "failed"
            continue
        try:
            items, page = [], None
            while True:
                kw = {'pageToken': page} if page else {}
                got = calendar.events().list(
                    calendarId=cal_id, timeMin=lo, timeMax=hi,
                    singleEvents=True, orderBy='startTime',
                    showDeleted=False, **kw).execute()
                items += got.get('items', [])
                page = got.get('nextPageToken')
                if not page:
                    break
        except Exception as e:
            print(f"Error querying {name} calendar: {e}", file=sys.stderr)
            out["calendars"][name] = "failed"
            continue
        out["calendars"][name] = "ok"
        for ev in filter(is_plan, items):
            start, stop = ev.get('start', {}), ev.get('end', {})
            begins = start.get('dateTime') or start.get('date')
            if not begins:
                continue
            key = (ev.get('summary'), begins, ev.get('location'))
            if key in seen:
                continue
            seen.add(key)
            out["events"].append({
                "id": ev.get('id') or '|'.join(map(str, key)),
                "title": ev.get('summary', '(no title)'),
                "start": begins,
                "end": stop.get('dateTime') or stop.get('date') or begins,
                "all_day": 'date' in start,
                "location": ev.get('location', ''),
                "calendar": name,
                "answer": owner_answer(ev),
            })
    return out


def main():
    ap = argparse.ArgumentParser(description="Calendar pull")
    ap.add_argument('--events', action='store_true')
    args = ap.parse_args()
    today = datetime.now(TZ).date()
    calendar = get_calendar_service()
    if args.events:
        print(json.dumps(structured(calendar, today)))
        return
    if calendar is None:
        print(json.dumps({
            "yesterday": ["No available calendar data"],
            "today": ["No available calendar data"],
            "tomorrow": ["No available calendar data"],
            "degraded": "oauth_stale" if ACCOUNTS else "not_configured"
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
