#!/usr/bin/env python3
"""Recent Gmail outcome scan for ocas-usercontext cron runs.

Lists metadata for messages in the last 48h on the primary account. Run with the Hermes venv python.

Usage:
  <hermes-venv>/bin/python _uemail_run.py [--hours 48] [--max 30] [--snippets] [--help]

Options:
  -h, --help     Show this help message and exit 0 without touching Gmail.
  --hours N       Lookback window in hours (default 48). How far back OUTCOME
                  signal reaches; mood weight is the same whatever you set.
  --max N         Cap on messages listed (default 30).
  --snippets      Add Gmail's one-line preview. A subject like "Update on your
                  application" says nothing without it.

Exit codes:
  0  Scan completed, OR the run degraded honestly (JSON carries a "DEGRADED"
     key). Same rule as the calendar helper: degradation is this skill's normal
     no-signal path, not a failure, so read the JSON rather than the code.
  2  Usage error.

I/O:
  stdout  {"count": N, "messages": [{"from","subject","date","local",
          "unread"}, ...]}, newest first. "local" is the arrival time in the
          owner's timezone: use it to file mail under a day, never "date",
          which is often UTC. "bulk": true marks Gmail's Promotions and Social.
          Or {"DEGRADED": "<reason>"} when auth or the query failed.
  stderr  nothing on the happy path.

Privacy: this returns real sender addresses and subjects (and previews, if
asked) into the agent's context. It never fetches bodies. Do not paste any of it
into USER.md; cite mood evidence by channel only (see SKILL.md Gotchas).
"""
import sys

# D9: help guard FIRST, before every import and side effect. Without this,
# `--help` ran a live authenticated Gmail scan at module scope: 30 messages
# pulled and printed in ~8s, and again in ~15s for -h.
if "--help" in sys.argv or "-h" in sys.argv:
    print((__doc__ or "<no docstring>").strip())
    sys.exit(0)

import argparse
import os
import json
from datetime import datetime, timezone, timedelta


def main():
    ap = argparse.ArgumentParser(
        description="Recent Gmail outcome scan (OUTCOME signal) for "
                    "ocas-usercontext. Metadata only: no message bodies.")
    ap.add_argument("--hours", type=int, default=48,
                    help="lookback window in hours (default: 48)")
    ap.add_argument("--max", type=int, default=30,
                    help="max messages to list (default: 30)")
    ap.add_argument("--snippets", action="store_true",
                    help="add Gmail's one-line preview")
    args = ap.parse_args()

    # Defer the auth import so a missing dep is a degraded run, not a traceback.
    try:
        from _ucenv import get as envget, host_tz, profile_root
        sys.path.insert(0, os.path.join(profile_root(), 'scripts'))
        from google_auth_mcp import get_gmail_service
        svc = get_gmail_service(account=envget('OCAS_OPERATOR_EMAIL'))
    except Exception as e:
        print(json.dumps({"DEGRADED": str(e)}))
        return 0

    now = datetime.now(timezone.utc)
    since = int((now - timedelta(hours=args.hours)).timestamp())
    try:
        r = svc.users().messages().list(
            userId='me', q=f'after:{since}', maxResults=args.max).execute()
    except Exception as e:
        print(json.dumps({"DEGRADED": str(e)}))
        return 0

    msgs = r.get('messages', [])
    rows = []
    for m in msgs:
        try:
            msg = svc.users().messages().get(
                userId='me', id=m['id'], format='metadata',
                metadataHeaders=['From', 'Subject', 'Date']).execute()
        except Exception:
            continue
        # The search operator is a hint; internalDate (ms) is the record.
        if int(msg.get('internalDate', 0)) < since * 1000:
            continue
        hdrs = {h['name']: h['value']
                for h in msg.get('payload', {}).get('headers', [])}
        labels = msg.get('labelIds', [])
        arrived = datetime.fromtimestamp(int(msg['internalDate']) / 1000, host_tz())
        row = {"from": hdrs.get('From', ''),
               "subject": hdrs.get('Subject', ''),
               "date": hdrs.get('Date', ''),
               "local": arrived.strftime('%Y-%m-%d %H:%M'),
               "unread": 'UNREAD' in labels}
        if {'CATEGORY_PROMOTIONS', 'CATEGORY_SOCIAL'} & set(labels):
            row["bulk"] = True
        if args.snippets:
            row["snippet"] = msg.get('snippet', '')
        rows.append(row)

    print(json.dumps({"count": len(rows), "messages": rows}, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
