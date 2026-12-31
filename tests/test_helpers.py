#!/usr/bin/env python3
"""Tests for the calendar and email helpers, with a fake Google module.

No network and no account: each run gets a throwaway profile whose
scripts/ directory holds a stub google_auth_mcp.
"""

import json
import os
import re
import subprocess
import sys
import tempfile
import time
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

SCRIPTS = Path(__file__).resolve().parent.parent / "scripts"
TZ = ZoneInfo("America/New_York")

STUB = '''
import json, os
CFG = json.loads(os.environ["STUB_CFG"])

class Call:
    def __init__(self, fn): self.fn = fn
    def execute(self): return self.fn()

class Calendar:
    def calendarList(self): return self
    def events(self): return self
    def list(self, calendarId=None, **kw):
        if calendarId is None: return Call(lambda: {})
        def run():
            if calendarId in CFG["fail"]: raise RuntimeError("403")
            return {"items": CFG["events"].get(calendarId, [])}
        return Call(run)

class Gmail:
    def users(self): return self
    def messages(self): return self
    def list(self, q=None, **kw):
        with open(CFG["query_file"], "w") as fh: fh.write(q)
        return Call(lambda: {"messages": [{"id": i} for i in CFG["mail"]]})
    def get(self, id=None, **kw):
        return Call(lambda: {"internalDate": str(CFG["mail"][id]),
            "labelIds": CFG["labels"].get(id, []), "snippet": "preview",
            "payload": {"headers": [{"name": "Subject", "value": id}]}})

def get_service(*a, **kw): return Calendar()
def get_gmail_service(**kw): return Gmail()
'''


class HelperCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        (self.home / "scripts").mkdir()
        (self.home / "scripts" / "google_auth_mcp.py").write_text(STUB)
        self.query_file = self.home / "query"

    def run_script(self, name, *args, operator="own", family="fam", **cfg):
        full = {"fail": [], "events": {}, "mail": {}, "labels": {},
                "query_file": str(self.query_file), **cfg}
        # HOME too: the calendar helper also looks in ~/.hermes/scripts, and a
        # real google_auth_mcp there would replace the stub.
        env = {**os.environ, "HOME": str(self.home),
               "HERMES_HOME": str(self.home),
               "OCAS_OPERATOR_EMAIL": operator,
               "OCAS_FAMILY_CALENDAR_ID": family,
               "OCAS_TZ": str(TZ), "STUB_CFG": json.dumps(full)}
        out = subprocess.run([sys.executable, str(SCRIPTS / name), *args],
                             env=env, capture_output=True, text=True)
        self.assertEqual(out.returncode, 0, out.stderr)
        return json.loads(out.stdout)


class CalendarHelper(HelperCase):
    def day(self, offset):
        return datetime.now(TZ).date() + timedelta(days=offset)

    def at(self, offset, hour):
        d = self.day(offset)
        return datetime(d.year, d.month, d.day, hour, tzinfo=TZ).isoformat()

    def all_day(self, first, end):
        return {"summary": "Trip", "start": {"date": str(self.day(first))},
                "end": {"date": str(self.day(end))}}

    def timed(self, d1, h1, d2, h2):
        return {"summary": "Trip", "start": {"dateTime": self.at(d1, h1)},
                "end": {"dateTime": self.at(d2, h2)}}

    def test_every_query_failing_is_not_an_empty_day(self):
        out = self.run_script("_ucal_run.py", fail=["own", "fam"])
        self.assertEqual(out["degraded"], "query_failed")
        for day in ("yesterday", "today", "tomorrow"):
            self.assertEqual(out[day], ["No available calendar data"])

    def test_one_calendar_failing_is_partial(self):
        out = self.run_script("_ucal_run.py", fail=["fam"],
                              events={"own": [self.all_day(0, 1)]})
        self.assertEqual(out["degraded"], "partial")
        self.assertEqual(out["today"], ["Trip, all day"])
        self.assertEqual(out["tomorrow"], ["No available calendar data"])

    def test_empty_days_when_every_calendar_answers(self):
        out = self.run_script("_ucal_run.py")
        self.assertNotIn("degraded", out)
        self.assertEqual(out["today"], ["No scheduled events"])

    def test_unset_family_calendar_is_not_a_failure(self):
        out = self.run_script("_ucal_run.py", family="", fail=[""])
        self.assertNotIn("degraded", out)

    def test_no_calendar_configured(self):
        out = self.run_script("_ucal_run.py", operator="", family="")
        self.assertEqual(out["degraded"], "not_configured")

    def test_all_day_trip_on_each_day_and_end_is_exclusive(self):
        out = self.run_script("_ucal_run.py",
                              events={"own": [self.all_day(-5, 1)]})
        self.assertEqual(out["yesterday"], ["Trip, all day"])
        self.assertEqual(out["today"], ["Trip, all day"])
        self.assertEqual(out["tomorrow"], ["No scheduled events"])

    def test_long_timed_event_continues(self):
        out = self.run_script("_ucal_run.py",
                              events={"own": [self.timed(-1, 9, 1, 17)]})
        self.assertEqual(out["yesterday"], ["Trip, 09:00"])
        self.assertEqual(out["today"], ["Trip, continues"])
        self.assertEqual(out["tomorrow"], ["Trip, continues"])

    def test_crossing_midnight_stays_on_its_start_day(self):
        out = self.run_script("_ucal_run.py",
                              events={"own": [self.timed(-1, 21, 0, 1)]})
        self.assertEqual(out["yesterday"], ["Trip, 21:00"])
        self.assertEqual(out["today"], ["No scheduled events"])


    def test_things_the_owner_is_not_doing_are_left_out(self):
        def invite(name, **kw):
            return {**self.timed(0, 9, 0, 10), "summary": name, **kw}
        me = {"email": "own", "responseStatus": "declined"}
        out = self.run_script("_ucal_run.py", events={"own": [
            invite("Declined", attendees=[me]),
            invite("Office", eventType="workingLocation"),
            invite("Kept", attendees=[{**me, "responseStatus": "accepted"}])]})
        self.assertEqual(out["today"], ["Kept, 09:00"])

    def test_structured_events_name_the_calendar_and_its_state(self):
        out = self.run_script("_ucal_run.py", "--events", fail=["fam"],
                              events={"own": [{**self.timed(3, 9, 3, 10), "id": "x"}]})
        self.assertEqual(out["calendars"], {"own": "ok", "shared": "failed"})
        self.assertEqual(out["from"], str(self.day(-1)))
        self.assertEqual(out["to"], str(self.day(8)))
        self.assertEqual((out["events"][0]["id"], out["events"][0]["calendar"]),
                         ("x", "own"))


class Start(HelperCase):
    """daily.py start and run through the real helpers."""

    def test_start_then_run(self):
        now = datetime.now(TZ)
        begin = now.replace(hour=9, minute=0, second=0, microsecond=0)
        out = self.run_script(
            "daily.py", "start", fail=["fam"],
            events={"own": [{"id": "a", "summary": "Client review",
                             "start": {"dateTime": begin.isoformat()},
                             "end": {"dateTime": (begin + timedelta(hours=1)).isoformat()}}]},
            mail={"Update": int((time.time() - 3600) * 1000),
                  "Sale": int((time.time() - 3600) * 1000)},
            labels={"Update": ["UNREAD"], "Sale": ["CATEGORY_PROMOTIONS"]})
        self.assertIn("09:00-10:00 Client review", " ".join(out["events"]))
        self.assertEqual([(m["subject"], m["unread"]) for m in out["mail"]],
                         [("Update", True)])
        self.assertIn("shared calendar failed", " ".join(out["notes"]))
        found = self.home / "in.json"
        found.write_text("{}")
        env = {**os.environ, "HERMES_HOME": str(self.home), "OCAS_TZ": str(TZ)}
        subprocess.run([sys.executable, str(SCRIPTS / "daily.py"), "run",
                        "--input", str(found)], env=env, check=True,
                       capture_output=True)
        text = next(self.home.rglob("daily-context.md")).read_text()
        self.assertIn("- 09:00-10:00 Client review", text)
        self.assertIn("shared calendar could not be read", text)

    def test_start_without_google(self):
        (self.home / "scripts" / "google_auth_mcp.py").unlink()
        out = self.run_script("daily.py", "start")
        self.assertTrue(any(n.startswith("calendar:") for n in out["notes"]))
        self.assertTrue(any(n.startswith("email:") for n in out["notes"]))
        self.assertIsNone(out["mail"])


class EmailHelper(HelperCase):
    def test_local_time_unread_and_preview(self):
        ms = int(time.time() * 1000) - 60_000
        rows = self.run_script("_uemail_run.py", "--snippets", mail={"a": ms},
                               labels={"a": ["UNREAD"]})["messages"]
        want = datetime.fromtimestamp(ms / 1000, TZ).strftime("%Y-%m-%d %H:%M")
        self.assertEqual((rows[0]["local"], rows[0]["unread"], rows[0]["snippet"]),
                         (want, True, "preview"))

    def test_window_is_the_requested_hours(self):
        self.run_script("_uemail_run.py", "--hours", "48")
        since = int(re.fullmatch(r"after:(\d+)",
                                 self.query_file.read_text()).group(1))
        self.assertAlmostEqual(since, time.time() - 48 * 3600, delta=60)

    def test_older_mail_is_dropped(self):
        now_ms = int(time.time() * 1000)
        out = self.run_script("_uemail_run.py", mail={
            "new": now_ms - 3600_000, "old": now_ms - 72 * 3600_000})
        self.assertEqual([m["subject"] for m in out["messages"]], ["new"])


if __name__ == "__main__":
    unittest.main()
