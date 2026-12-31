"""python3 -m unittest discover tests. Invented people and days only."""
import json, os, signal, subprocess, sys, tempfile, time, unittest
from datetime import datetime
from multiprocessing import Process
from pathlib import Path
from zoneinfo import ZoneInfo
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import shared
from shared import Refused, Store, as_text

TZ = ZoneInfo("America/Chicago")
NOW = datetime(2026, 3, 2, 12, 0, tzinfo=TZ)


def make(folder):
    for w in ("ann", "bob"):
        (Path(folder) / "log" / w).mkdir(parents=True)
    (Path(folder) / "config.json").write_text(json.dumps(
        {"schema": 1, "timezone": "America/Chicago", "writers": {"ann": "Ann", "bob": "Bob"}}))


def plan(title, start="2026-03-03T18:00", end="2026-03-03T19:00", **kw):
    return {"kind": "plan", "title": title, "start": start, "end": end, **kw}


def pound(folder, me, n):
    shared.PER_DAY = 10**6
    s = Store(folder)
    for i in range(n):
        s.add(me, {"kind": "news", "title": f"item {me} p{os.getpid()} n{i}"})


class Shared(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.TemporaryDirectory(); self.addCleanup(self.d.cleanup)
        make(self.d.name); self.s = Store(self.d.name, NOW)

    def lines(self, who):
        return b"".join(p.read_bytes() for p in (Path(self.d.name) / "log" / who).iterdir())

    def test_many_writers_at_once_lose_nothing(self):
        shared.PER_DAY = 100000
        ps = [Process(target=pound, args=(self.d.name, w, 100)) for w in ("ann", "bob") * 4]
        [p.start() for p in ps]; [p.join() for p in ps]
        s = Store(self.d.name); es = s.entries()
        self.assertEqual((len(es), s.unreadable), (800, 0))
        self.assertEqual(len({e["id"] for e in es}), 800)
        self.assertEqual(len({e["title"] for e in es}), 800)
        shared.PER_DAY = 300

    def test_a_crash_mid_line_costs_only_that_line(self):
        self.s.add("ann", plan("Book club"))
        path = next((Path(self.d.name) / "log" / "ann").iterdir())
        with open(path, "ab") as f: f.write(b'{"v":1,"id":"a123","by":"ann","ki')
        self.s.add("ann", plan("Choir practice"))
        self.assertEqual([e["title"] for e in self.s.entries()], ["Book club", "Choir practice"])
        self.assertEqual(self.s.unreadable, 1)
        self.assertIn("damaged", as_text(self.s.view()))

    def test_killed_writers_leave_a_working_log(self):
        for _ in range(15):
            p = Process(target=pound, args=(self.d.name, "ann", 5000)); p.start()
            time.sleep(0.05); os.kill(p.pid, signal.SIGKILL); p.join()
        s = Store(self.d.name); shared.PER_DAY = 10**6
        before = len(s.entries()); s.add("ann", plan("After the crash", "2026-03-03", "2026-03-04") | {
            "start": s.now().date().isoformat(), "end": s.now().date().isoformat()})
        self.assertEqual(len(s.entries()), before + 1); self.assertLessEqual(s.unreadable, 15)
        shared.PER_DAY = 300

    def test_bad_writes_are_refused_and_write_nothing(self):
        for e in ({}, {"kind": "tone", "title": "x"}, plan("Lunch", end="2026-03-03T17:00"),
                  plan("Lunch", start="tomorrow"), plan("Lunch", mood="sad"), plan("x" * 81),
                  {"kind": "plan", "title": "Lunch"}, plan("Lunch", start="2026-03-03T18:00 CST"), plan("Lunch", start="2029-01-01T10:00", end="2029-01-01T11:00"),
                  {"kind": "place", "city": "Denver", "from": "2026-03-05", "until": "2026-03-03"},
                  plan("Lunch", source="psychic"), {"kind": "correct", "of": "nope", "says": "no"},
                  plan(["Lunch"]), {"kind": "news", "title": "see https://example.com"},
                  {"kind": "news", "title": "Owes $300"}, plan("PT"),
                  plan("Lunch", where="12 Elm Street"), plan("Lunch", where="4b Old Mill Rd, Springfield")):
            with self.assertRaises(Refused, msg=e): self.s.add("ann", e)
        with self.assertRaises(Refused): self.s.add("eve", plan("Lunch"))
        with self.assertRaises(Refused): self.s.add("ann", plan("Good one"), plan("Dr. Lee"))
        self.assertEqual(self.s.entries(), [])

    def test_health_and_mood_stay_out(self):
        for t in ("Dentist", "Appointment with Lee", "MRI scan", "Blood draw", "Pick up refill",
                  "Therapy", "Visit with Sam Roe", "Flu shot", "Feeling low", "Sad about the move", "Sick day"):
            with self.assertRaises(Refused, msg=t): self.s.add("bob", {"kind": "news", "title": t})
        for t in ("Dinner with Sam", "Flight to Denver", "Concert moved", "Plumber visit 2026-03-04 10:00"):
            self.s.add("bob", {"kind": "news", "title": t})

    def test_one_side_cannot_speak_for_the_other(self):
        a, = self.s.add("ann", plan("Book club"))
        with self.assertRaises(Refused): self.s.add("bob", {"kind": "withdraw", "of": a["id"]})
        fake = json.dumps({**a, "id": "affffffffffff", "title": "Forged"})
        (Path(self.d.name) / "log" / "bob" / "2026-03.jsonl").write_text(fake + "\n")
        self.assertEqual([e["title"] for e in self.s.entries()], ["Book club"])
        os.symlink("/etc/passwd", Path(self.d.name) / "log" / "bob" / "2026-02.jsonl")
        self.assertNotIn("root", json.dumps(self.s.view())); self.assertEqual(self.s.unreadable, 2)

    def test_agreement_is_one_line(self):
        self.s.add("ann", plan("Dinner with Sam")); self.s.add("bob", plan("Sam dinner", where="Corner Cafe"))
        v = self.s.view()
        self.assertEqual(len(v["plans"]), 1); self.assertEqual(set(v["plans"][0]["said_by"]), {"Ann", "Bob"})
        self.assertEqual((v["plans"][0]["where"], v["differ"]), ("Corner Cafe", []))

    def test_disagreements_show_both_sides(self):
        self.s.add("ann", plan("Dinner with Sam")); self.s.add("bob", plan("Dinner with Sam", "2026-03-03T19:30", "2026-03-03T21:00"))
        self.s.add("ann", {"kind": "place", "city": "Chicago"}); self.s.add("bob", {"kind": "place", "city": "Denver"})
        v = self.s.view(); self.assertEqual((len(v["plans"]), len(v["differ"]), len(v["places"])), (2, 2, 2))
        t = as_text(v); [self.assertIn(x, t) for x in ("18:00", "19:30", "Chicago", "Denver", "They differ")]

    def test_look_alikes_on_one_day_are_not_a_disagreement(self):
        self.s.add("ann", plan("Feed Rex breakfast", "2026-03-03T07:00", "2026-03-03T08:00"), plan("Feed Rex dinner"))
        self.s.add("bob", plan("Feed Rex dinner")); self.assertEqual(self.s.view()["differ"], [])
        self.s.add("bob", plan("Choir", "2026-03-04T07:00", "2026-03-04T08:00")); self.assertEqual(self.s.view()["differ"], [])

    def test_correct_keeps_the_original(self):
        a, = self.s.add("ann", plan("Book club")); self.s.add("bob", {"kind": "correct", "of": a["id"], "says": "starts 18:30"})
        p, = self.s.view()["plans"]; self.assertEqual((p["title"], p["corrections"][0]["by"]), ("Book club", "Bob"))
        self.assertEqual(p["start"][11:16], "18:00")

    def test_same_key_replaces_only_your_own(self):
        self.s.add("ann", plan("Book club", key="k")); self.s.add("bob", plan("Chess night", key="k"))
        self.s.add("ann", plan("Book club", "2026-03-03T20:00", "2026-03-03T21:00", key="k"))
        self.assertEqual([p["title"] for p in self.s.view()["plans"]], ["Chess night", "Book club"])
        self.assertEqual(len(self.s.entries()), 3)

    def test_calendar_sync(self):
        a = {k: v for k, v in plan("Book club", key="1").items() if k != "kind"}
        d = {k: v for k, v in plan("Dentist", key="2").items() if k != "kind"}
        self.assertEqual([len(self.s.sync_plans("ann", [a, d], until="2026-03-10")[0]), self.s.sync_plans("ann", [a, d], until="2026-03-10")], [1, ([], 1)])
        self.assertNotIn("Dentist", self.lines("ann").decode())
        self.s.sync_plans("ann", [{**a, "title": "Dr. visit"}], until="2026-03-10"); self.assertEqual(self.s.view()["plans"], [])
        self.s.sync_plans("ann", [a], until="2026-03-10"); self.s.sync_plans("ann", [], until="2026-03-10")
        self.assertEqual(self.s.view()["plans"][0]["state"], "off")

    def test_old_readers_live_with_new_kinds_and_fields(self):
        a, = self.s.add("ann", plan("Book club"))
        with open(next((Path(self.d.name) / "log" / "ann").iterdir()), "a") as f:
            f.write(json.dumps({**a, "id": "a00000000000001", "kind": "weather", "sky": "blue"}) + "\n")
            f.write(json.dumps({**a, "id": "a00000000000002", "title": "Chess night", "colour": "red"}) + "\n")
        v = self.s.view(); self.assertEqual({p["title"] for p in v["plans"]}, {"Book club", "Chess night"})
        self.assertEqual((v["newer_kinds"], v["unreadable_lines"]), (1, 0)); self.assertNotIn("colour", json.dumps(v))

    def test_daily_limit(self):
        shared.PER_DAY = 5
        try:
            for i in range(5): self.s.add("ann", {"kind": "news", "title": f"note {i}"})
            with self.assertRaises(Refused): self.s.add("ann", {"kind": "news", "title": "one more"})
            self.s.add("bob", {"kind": "news", "title": "still fine"})
        finally: shared.PER_DAY = 300

    def test_command_line(self):
        me = [sys.executable, shared.__file__, "--store", self.d.name, "--as", "ann"]
        self.assertEqual(subprocess.run([*me, "add", '{"kind":"news","title":"Concert moved"}']).returncode, 0)
        self.assertIn("Concert moved", subprocess.run([*me, "read"], capture_output=True, text=True).stdout)
        self.assertEqual(subprocess.run([*me, "add", "{"], capture_output=True).returncode, 2)

    def test_a_plan_may_have_no_known_end(self):
        self.s.add("ann", {"kind": "plan", "title": "Tea with Sam", "start": "2026-03-03T10:30"},
                   {"kind": "plan", "title": "Street fair", "start": "2026-03-04"})
        text = as_text(self.s.view())
        self.assertIn("2026-03-03 10:30 Tea with Sam", text)
        self.assertIn("2026-03-04 Street fair", text)

    def test_news_too_old_to_show_is_refused(self):
        with self.assertRaises(Refused):
            self.s.add("ann", {"kind": "news", "title": "Concert moved", "when": "2026-02-25"})
        self.s.add("ann", {"kind": "news", "title": "Concert moved", "when": "2026-03-01"})
        self.s._now = datetime(2026, 3, 20, 12, 0, tzinfo=TZ)
        self.assertEqual((self.s.view()["news"], self.s.unreadable), ([], 0))


if __name__ == "__main__":
    unittest.main()
